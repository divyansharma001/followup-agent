"""The agent on a pretend Composio and Gmail. This Gmail changes every Message-ID we give it."""

import base64
import json
import re
from email import message_from_bytes, policy
from email.message import EmailMessage

import httpx
import pytest

from app import clock, composio, mailbox, worker
from test_act import promise


class PretendGmail:
    def __init__(self, me):
        self.broken = {}  # account: error code
        self.limit, self.tries, self.calls = False, 0, []
        self.me, self.mails, self.history, self.oldest = me, {}, 100, 0
        self.status, self.lose_answer, self.accounts = None, False, ["acc_1"]

    def add(self, raw, label):
        self.history += 1
        key = f"m{len(self.mails) + 1}"
        self.mails[key] = dict(raw=raw, label=label, at=self.history, msg=message_from_bytes(raw, policy=policy.default))
        return key

    def __call__(self, request):
        if request.headers["x-api-key"] != "good":
            return httpx.Response(401, json={})
        if request.url.path.endswith("/connected_accounts"):
            return httpx.Response(200, json={"items": [{"id": i, "user_id": f"owner of {i}"} for i in self.accounts]})
        if request.method == "GET":
            account = request.url.path.split("/")[-1]
            return httpx.Response(200, json={"status": "ACTIVE", "user_id": f"owner of {account}"})
        ask = json.loads(request.content)
        if ask.get("user_id") != f"owner of {ask['connected_account_id']}":  # as in a project with 2FA
            return httpx.Response(400, json={"error": {"message": "user_id is required.", "status": 400}})
        if ask["connected_account_id"] in self.broken:
            return httpx.Response(self.broken[ask["connected_account_id"]], json={"error": {"message": "Account is broken."}})
        assert ask["connected_account_id"] == "acc_1"
        tool = request.url.path.split("/")[-1]
        self.calls.append(tool)
        if tool == "proxy":
            assert ask["endpoint"] == composio.GMAIL + "/messages/send"  # the free plan has few of these
            status, data = self.answer("POST", "/messages/send", {}, ask["body"])
            return httpx.Response(200, json={"status": status, "data": data})
        # Composio's tools give Gmail's answers, with a few names changed.
        a = ask["arguments"]
        path, q = {
            "GMAIL_GET_PROFILE": lambda: ("/profile", {}),
            "GMAIL_LIST_HISTORY": lambda: ("/history", {"startHistoryId": a["start_history_id"], "pageToken": a.get("page_token", 0)}),
            "GMAIL_FETCH_EMAILS": lambda: ("/messages", {"q": a["query"]}),
            "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID": lambda: (f"/messages/{a['message_id']}", {"format": a["format"]}),
        }[tool]()
        status, data = self.answer("GET", path, q, None)
        if status >= 400:
            return httpx.Response(200, json={"successful": False, "error": "no", "data": {"status_code": status, "message": "no"}})
        if path == "/messages":
            data = {"messages": [{"messageId": m["id"]} for m in data.get("messages", [])]}
        return httpx.Response(200, json={"successful": True, "error": None, "data": data})

    def answer(self, method, path, q, body):
        if self.status:
            return self.status, None
        if path == "/profile":
            return 200, {"emailAddress": self.me, "historyId": str(self.history)}
        if path == "/history":
            if int(q["startHistoryId"]) < self.oldest:
                return 404, None
            new = [dict(id=str(m["at"]), messagesAdded=[{"message": {"id": k, "labelIds": [m["label"]]}}])
                   for k, m in self.mails.items() if m["at"] > int(q["startHistoryId"])]
            cut = int(q.get("pageToken", 0))  # one record per page
            return 200, {"history": new[cut:cut + 1], "historyId": str(self.history)} | (
                {"nextPageToken": str(cut + 1)} if cut + 1 < len(new) else {})
        if path == "/messages/send":
            self.tries += 1
            if self.limit:
                return 429, None
            raw = base64.urlsafe_b64decode(body["raw"])
            changed = re.sub(rb"(?mi)^Message-ID:\s*<[^>]*>", b"Message-ID: <gmail-%d@mail.gmail.com>" % len(self.mails), raw, count=1)
            assert changed != raw
            key = self.add(changed, "SENT")
            if self.lose_answer:
                self.lose_answer = False
                raise httpx.ReadTimeout("lost")
            return 200, {"id": key}
        if path == "/messages":
            if "in:inbox" in q["q"]:
                return 200, {"messages": [{"id": k} for k, m in reversed(self.mails.items()) if m["label"] == "INBOX"]}
            if "rfc822msgid" in q["q"]:
                return 200, {}
            to, subject = re.search(r'to:(\S+) subject:"([^"]+)"', q["q"]).groups()
            return 200, {"messages": [{"id": k} for k, m in self.mails.items()
                                      if m["label"] == "SENT" and m["msg"]["To"] == to and m["msg"]["Subject"] == subject]}
        mail = self.mails[path.split("/")[-1]]
        if q["format"] == "raw":
            if mail.get("size", 0) > 10_000_000:
                return 413, None
            return 200, {"raw": base64.urlsafe_b64encode(mail["raw"]).decode().rstrip("=")}
        return 200, {"payload": {"headers": [{"name": k, "value": str(v)} for k, v in mail["msg"].items()]}}


@pytest.fixture
def gmail(world, monkeypatch):
    world.s.composio_api_key = "good"
    pretend = PretendGmail(world.s.agent_email)
    real = composio.ComposioGmail.__init__
    monkeypatch.setattr(composio.ComposioGmail, "__init__", lambda self, s: real(self, s, httpx.MockTransport(pretend)))
    monkeypatch.setattr(composio.ComposioGmail, "account", None)
    world.deliver = lambda msg: pretend.add(msg.as_bytes(), "INBOX")
    return pretend


def sent(gmail, number):
    return [m["msg"] for m in gmail.mails.values() if m["label"] == "SENT" and number in m["msg"]["Subject"]]


def test_send_reply_and_follow_up(world, gmail):
    world.start()
    assert len(gmail.mails) == 43
    assert world.last_email("INV-101")["message_id"] == str(sent(gmail, "INV-101")[0]["Message-ID"])
    world.says("By 30 December", promise("INV-101", day="2026-12-30"), to_invoice="INV-101")
    assert world.one("SELECT matched_by FROM replies")["matched_by"] == "thread"
    assert world.invoice("INV-101")["status"] == "promised"
    world.skip(3)
    assert len(sent(gmail, "INV-101")) == 1 and len(sent(gmail, "INV-102")) == 2
    assert sent(gmail, "INV-102")[1]["In-Reply-To"] == sent(gmail, "INV-102")[0]["Message-ID"]


def test_several_replies_are_each_read_once(world, gmail):
    world.start()
    for no in ("INV-101", "INV-103", "INV-106"):
        world.reply(f"> {no}", to_invoice=no)
    world.tick()
    world.tick()
    assert world.one("SELECT count(*) n FROM replies")["n"] == 3


def test_old_history_is_read_again_without_repeats(world, gmail):
    world.start()
    world.reply("> one", to_invoice="INV-101")
    world.tick()
    world.reply("> two", to_invoice="INV-103")
    gmail.oldest = gmail.history + 1
    world.tick()
    gmail.oldest = 0
    world.tick()
    assert world.one("SELECT count(*) n FROM replies")["n"] == 2


def test_lost_answer_does_not_send_twice(world, gmail):
    gmail.lose_answer = True
    with pytest.raises(httpx.ReadTimeout):
        world.start()
    world.tick()
    assert len(gmail.mails) == 43
    assert {r["status"] for r in world.conn.execute("SELECT status FROM sent_emails")} == {"sent"}


def test_huge_email_goes_to_a_person(world, gmail):
    world.start()
    world.reply("Paid, see attached", to_invoice="INV-101")
    list(gmail.mails.values())[-1]["size"] = 20_000_000
    world.tick()
    assert world.items("INV-101") == ["unread_reply"]


def test_clear_errors_and_nothing_sent(world, gmail):
    def problem(text):
        with pytest.raises(mailbox.LoginFailed, match=text):
            world.start()
        assert not gmail.mails
    world.s.composio_api_key = "bad"
    problem("refused this key")
    world.s.composio_api_key = "good"
    gmail.accounts = []
    problem("No Gmail account")
    gmail.accounts = ["a", "b"]
    problem("several Gmail accounts")
    gmail.accounts = ["acc_1"]
    gmail.status = 401
    problem("Connect the account again")
    gmail.status, gmail.me = None, "someone@else.test"
    problem("not the agent")


def test_the_agent_page_shows_why_composio_failed(world, gmail):
    gmail.broken = {"acc_1": 422}
    with pytest.raises(composio.ComposioError) as error:
        world.start()
    assert worker.explain(error.value) == (
        "The agent cannot use its mail account. Composio answered with error 422: Account is broken")


def test_an_account_chosen_in_the_env_file_works_alone(world, gmail):
    gmail.accounts = ["a", "acc_1"]
    world.s.composio_account_id = "acc_1"
    world.start()
    assert len(gmail.mails) == 43


@pytest.mark.parametrize("status, data, too_fast", [
    (429, None, True), (403, {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}, True),
    (403, {"error": {"errors": [{"reason": "insufficientPermissions"}]}}, False)])
def test_gmail_limits_are_recognised(status, data, too_fast):
    assert composio.GmailError(status, "POST messages", data).too_fast is too_fast


def test_gmail_limit_sends_nothing_more(world, gmail):
    gmail.limit = True
    world.start()
    world.tick()
    assert not gmail.mails and gmail.tries == 1


def test_composio_calls_are_used_sparingly(world, gmail, monkeypatch):
    world.start()
    assert gmail.calls.count("proxy") == 43  # one for each email, none for reading
    world.tick()  # moves past our own emails
    world.s.composio_check_seconds = 60
    gmail.calls.clear()
    world.reply("> hello", to_invoice="INV-101")
    world.tick()
    assert not gmail.calls  # looked a moment ago
    monkeypatch.setattr(worker, "last_look", worker.last_look - 60)
    world.tick()
    assert gmail.calls == ["GMAIL_LIST_HISTORY", "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID"]
    assert world.one("SELECT count(*) n FROM replies")["n"] == 1


def test_the_inbox_is_read_just_before_an_email_leaves(world, gmail):
    world.start()
    world.s.composio_check_seconds = 60
    gmail.calls.clear()
    world.reply("> hello", to_invoice="INV-101")
    world.skip(3)
    assert gmail.calls[0] == "GMAIL_LIST_HISTORY" and "proxy" in gmail.calls
    assert len(sent(gmail, "INV-101")) == 1  # the unread reply came first


def test_a_used_up_plan_is_explained():
    assert worker.explain(composio.ComposioError(402, "Monthly limit reached")).startswith("The Composio limit is reached")
