"""Gmail through Composio. The user signs in with Google there, so we never hold a password.

Composio's proxy passes our request to the normal Gmail API:
https://docs.composio.dev/reference/api-reference/tools/postToolsExecuteProxy
"""

import base64
import logging
from collections.abc import Iterator
from datetime import timedelta
from email.message import EmailMessage

import httpx

from app.config import Settings
from app.mailbox import TIMEOUT, LoginFailed, Position, Refused, SlowDown

log = logging.getLogger(__name__)

COMPOSIO = "https://backend.composio.dev/api/v3.1"
OTHER_KEYS = ("ck_", "uak_")  # for personal use, and for the command line tool
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
# Marks our saved position as a Gmail history number, not an IMAP one.
HISTORY = 1
TOO_BIG = 10_000_000


class KeyRefused(LoginFailed):
    """The problem is the Composio key, not one Gmail account."""


class ComposioError(RuntimeError):
    """Composio answered, but with an error. The message is its own reason."""

    def __init__(self, status: int, reason: str):
        super().__init__(f"Composio answered with error {status}" + (f": {reason}" if reason else ""))
        self.status = status
        self.temporary = status == 429 or status >= 500


def _reason(answer: httpx.Response) -> str:
    try:
        return str(answer.json()["error"]["message"]).strip().rstrip(".")[:300]
    except (ValueError, KeyError, TypeError):
        return ""


class GmailError(RuntimeError):
    def __init__(self, status: int, where: str, data=None):
        super().__init__(f"Gmail answered {status} for {where}")
        self.status = status
        # https://developers.google.com/workspace/gmail/api/guides/handle-errors
        self.too_fast = status == 429 or (status == 403 and "limitexceeded" in str(data).lower())


class ComposioGmail:
    # Composio wants the account and the user it belongs to.
    account: tuple[str, tuple[str, str]] | None = None  # (key, (account id, user id)), found once per run

    def __init__(self, s: Settings, transport: httpx.BaseTransport | None = None):
        self.s = s
        self.http = httpx.Client(timeout=TIMEOUT, headers={"x-api-key": s.composio_api_key},
                                 transport=transport)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    # --- talking to Composio ---

    def _call(self, method: str, path: str, **more) -> dict:
        answer = self.http.request(method, f"{COMPOSIO}{path}", **more)
        if answer.status_code == 401:
            if self.s.composio_api_key.startswith(OTHER_KEYS):
                raise KeyRefused("This is a different kind of Composio key. Use a project key, which starts with ak_")
            raise KeyRefused("Composio refused this key. Copy the whole key again, or make a new one")
        if answer.status_code == 403:
            raise KeyRefused("This Composio key is not allowed to do this. Use a key that may run proxy execute")
        if answer.is_error:
            raise ComposioError(answer.status_code, _reason(answer))
        return answer.json()

    def _connected(self) -> list[tuple[str, str]]:
        found = self._call("GET", "/connected_accounts", params={"toolkit_slugs": "gmail", "statuses": "ACTIVE"})
        return [(a["id"], a.get("user_id") or "") for a in found["items"]]

    def _account(self) -> tuple[str, str]:
        chosen = self.s.composio_account_id
        if chosen and self.s.composio_user_id:
            return chosen, self.s.composio_user_id
        known = ComposioGmail.account
        if known and known[0] == self.s.composio_api_key and chosen in ("", known[1][0]):
            return known[1]
        if chosen:
            found = [(chosen, self._call("GET", f"/connected_accounts/{chosen}").get("user_id") or "")]
        else:
            found = self._connected()
        if not found:
            raise LoginFailed("No Gmail account is connected in Composio")
        if len(found) > 1:
            raise LoginFailed("Composio has several Gmail accounts. Choose one in Settings")
        ComposioGmail.account = (self.s.composio_api_key, found[0])
        return found[0]

    def _gmail(self, method: str, path: str, query: dict | None = None, body: dict | None = None,
               account: tuple[str, str] | None = None) -> dict:
        account_id, user_id = account or self._account()
        ask = {"endpoint": GMAIL + path, "method": method, "connected_account_id": account_id,
               "parameters": [{"name": k, "value": str(v), "type": "query"} for k, v in (query or {}).items()]}
        if body is not None:
            ask["body"] = body
        if user_id:
            ask["user_id"] = user_id
        result = self._call("POST", "/tools/execute/proxy", json=ask)
        if result["status"] == 401:
            raise LoginFailed("Gmail access has ended. Connect the account again in Settings")
        if result["status"] >= 400:
            raise GmailError(result["status"], f"{method} {path.split('/')[1]}", result.get("data"))
        return result.get("data") or {}

    # --- connecting an account from the Set up page ---

    def accounts(self) -> list[dict]:
        """Gmail accounts already connected in Composio, each with its address."""
        found = []
        for account in self._connected():
            try:
                found.append({"id": account[0], "email": self._address(account)})
            except KeyRefused:
                raise
            except (LoginFailed, GmailError, ComposioError) as error:
                if getattr(error, "temporary", False):
                    raise
                log.warning("Skipped a Gmail account in Composio: %s", error)  # this one no longer works
        return found

    def sign_in_link(self, back_to: str) -> dict:
        """A page where the person signs in with Google."""
        ready = [c["id"] for c in self._call("GET", "/auth_configs", params={"toolkit_slug": "gmail"})["items"]
                 if c.get("status", "ENABLED") == "ENABLED"]
        config = ready[0] if ready else self._call("POST", "/auth_configs", json={
            "toolkit": {"slug": "gmail"}, "auth_config": {"type": "use_composio_managed_auth"}})["auth_config"]["id"]
        link = self._call("POST", "/connected_accounts/link", json={
            "auth_config_id": config, "user_id": "followup-agent", "callback_url": back_to})
        return {"url": link["redirect_url"], "account_id": link["connected_account_id"]}

    def signed_in_as(self, account: str) -> tuple[str, str] | None:
        """The Gmail address and its Composio user, or None while the person has not finished."""
        found = self._call("GET", f"/connected_accounts/{account}")
        status, user = found["status"], found.get("user_id") or ""
        if status == "ACTIVE":
            return self._address((account, user)), user
        if status in ("INITIALIZING", "INITIATED"):
            return None
        raise LoginFailed("The Google sign-in did not finish. Try again")

    def _address(self, account: tuple[str, str]) -> str:
        return self._gmail("GET", "/profile", account=account)["emailAddress"].lower()

    # --- the four actions ---

    def check(self) -> None:
        self.start()

    def start(self) -> Position:
        me = self._gmail("GET", "/profile")
        if me["emailAddress"].lower() != self.s.agent_email:
            raise LoginFailed("The Gmail account in Composio is not the agent's address")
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
            if error.too_fast:
                raise SlowDown("Gmail asked us to slow down") from error
            raise
        except ComposioError as error:
            if error.status == 429:
                raise SlowDown("Composio asked us to slow down") from error
            raise
        # If this read fails, the email stays as "sending", and the next round finds it.
        return self._real_id(sent["id"]) or str(msg["Message-ID"])
