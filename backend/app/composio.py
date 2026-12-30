"""Gmail through Composio. The user signs in with Google there, so we never hold a password.

Composio's proxy passes our request to the normal Gmail API:
https://docs.composio.dev/reference/api-reference/tools/postToolsExecuteProxy
"""

import base64
from collections.abc import Iterator
from datetime import timedelta
from email.message import EmailMessage

import httpx

from app.config import Settings
from app.mailbox import TIMEOUT, LoginFailed, Position, Refused

COMPOSIO = "https://backend.composio.dev/api/v3.1"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
# Marks our saved position as a Gmail history number, not an IMAP one.
HISTORY = 1
TOO_BIG = 10_000_000


class GmailError(RuntimeError):
    def __init__(self, status: int, where: str):
        super().__init__(f"Gmail answered {status} for {where}")
        self.status = status


class ComposioGmail:
    account: tuple[str, str] | None = None  # (key, account id), found once per run

    def __init__(self, s: Settings, transport: httpx.BaseTransport | None = None):
        self.s = s
        self.http = httpx.Client(timeout=TIMEOUT, headers={"x-api-key": s.composio_api_key},
                                 transport=transport)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    # --- talking to Composio ---

    def _account(self) -> str:
        if self.s.composio_account_id:
            return self.s.composio_account_id
        known = ComposioGmail.account
        if known and known[0] == self.s.composio_api_key:
            return known[1]
        answer = self.http.get(f"{COMPOSIO}/connected_accounts",
                               params={"toolkit_slugs": "gmail", "statuses": "ACTIVE"})
        self._check_key(answer)
        ids = [a["id"] for a in answer.json()["items"]]
        if not ids:
            raise LoginFailed("No Gmail account is connected in Composio")
        if len(ids) > 1:
            raise LoginFailed("Composio has several Gmail accounts. Set COMPOSIO_ACCOUNT_ID")
        ComposioGmail.account = (self.s.composio_api_key, ids[0])
        return ids[0]

    @staticmethod
    def _check_key(answer: httpx.Response) -> None:
        if answer.status_code in (401, 403):
            raise LoginFailed("Composio refused the key, or the key may not use proxy execute")
        answer.raise_for_status()

    def _gmail(self, method: str, path: str, query: dict | None = None, body: dict | None = None) -> dict:
        ask = {"endpoint": GMAIL + path, "method": method, "connected_account_id": self._account(),
               "parameters": [{"name": k, "value": str(v), "type": "query"} for k, v in (query or {}).items()]}
        if body is not None:
            ask["body"] = body
        if self.s.composio_user_id:
            ask["user_id"] = self.s.composio_user_id
        answer = self.http.post(f"{COMPOSIO}/tools/execute/proxy", json=ask)
        self._check_key(answer)
        result = answer.json()
        if result["status"] == 401:
            raise LoginFailed("Gmail access has ended. Connect the account again in Composio")
        if result["status"] >= 400:
            raise GmailError(result["status"], f"{method} {path.split('/')[1]}")
        return result.get("data") or {}

    # --- the four actions ---

    def start(self) -> Position:
        me = self._gmail("GET", "/profile")
        if me["emailAddress"].lower() != self.s.agent_email:
            raise LoginFailed("The Gmail account in Composio is not AGENT_EMAIL")
        return HISTORY, int(me["historyId"])

    def new_messages(self, after: Position) -> Iterator[tuple[Position, bytes | None]]:
        if after[0] != HISTORY:
            yield from self._recent()
            return
        page, last = {}, after[1]
        while True:
            try:
                data = self._gmail("GET", "/history", {
                    "startHistoryId": after[1], "historyTypes": "messageAdded", "labelId": "INBOX", **page})
            except GmailError as error:
                if error.status == 404:  # Gmail forgets old history after about a week
                    yield from self._recent()
                    return
                raise
            for record in data.get("history", []):
                last = max(last, int(record["id"]))
                for added in record.get("messagesAdded", []):
                    if "INBOX" in added["message"].get("labelIds", ["INBOX"]):
                        yield (HISTORY, last), self._raw(added["message"]["id"])
            if not data.get("nextPageToken"):
                # Move on even when nothing came, so the position never gets too old.
                yield (HISTORY, max(last, int(data.get("historyId", last)))), None
                return
            page = {"pageToken": data["nextPageToken"]}

    def _recent(self) -> Iterator[tuple[Position, bytes | None]]:
        """Read the last 30 days again. Replies we already have are skipped later."""
        now, ids, page = self.start(), [], {}
        while True:
            data = self._gmail("GET", "/messages", {"q": "in:inbox newer_than:30d", "maxResults": 100, **page})
            ids += [m["id"] for m in data.get("messages", [])]
            if not data.get("nextPageToken"):
                break
            page = {"pageToken": data["nextPageToken"]}
        # The position moves only at the end, so a crash halfway starts this again.
        for message in reversed(ids):
            yield (0, 0), self._raw(message)
        yield now, None

    def _raw(self, message: str) -> bytes | None:
        try:
            small = self._gmail("GET", f"/messages/{message}", {"format": "metadata"})
            if small.get("sizeEstimate", 0) > TOO_BIG:
                # Keep the headers. With no text, it goes to a person.
                msg = EmailMessage()
                for h in small["payload"]["headers"]:
                    if h["name"].lower() in {"from", "subject", "message-id", "in-reply-to", "references"}:
                        msg[h["name"]] = h["value"].replace("\r", " ").replace("\n", " ")
                return msg.as_bytes()
            data = self._gmail("GET", f"/messages/{message}", {"format": "raw"})
        except GmailError as error:
            if error.status == 404:  # deleted a moment ago
                return None
            raise
        return base64.urlsafe_b64decode(data["raw"] + "=" * (-len(data["raw"]) % 4))

    def _real_id(self, message: str) -> str | None:
        data = self._gmail("GET", f"/messages/{message}", {"format": "metadata", "metadataHeaders": "Message-ID"})
        return next((h["value"].strip() for h in data.get("payload", {}).get("headers", [])
                     if h["name"].lower() == "message-id"), None)

    def find_sent(self, email: dict) -> str | None:
        # By our ID first. Gmail may have changed it, so also by address, subject and time.
        since = int((email["created_at"] - timedelta(minutes=1)).timestamp())
        for q in (f"in:sent rfc822msgid:{email['message_id'].strip('<>')}",
                  f'in:sent to:{email["to_email"]} subject:"{email["subject"]}" after:{since}'):
            found = self._gmail("GET", "/messages", {"q": q, "maxResults": 1}).get("messages")
            if found:
                return self._real_id(found[0]["id"]) or email["message_id"]
        return None

    def send(self, msg: EmailMessage) -> str:
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        try:
            sent = self._gmail("POST", "/messages/send", body={"raw": raw})
        except GmailError as error:
            if error.status == 400:
                raise Refused("Gmail refused this email") from error
            raise
        # If this read fails, the email stays as "sending", and the next round finds it.
        return self._real_id(sent["id"]) or str(msg["Message-ID"])
