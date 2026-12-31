"""Connecting the accounts and pressing Start, through the real API."""

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from app import api, clock, composio, db, mailbox, setup, understand, worker
from app.config import Settings
from app.understand import Finding, Reading
from test_composio import PretendGmail

ROUTER_KEY = "sk-or-v1-test-key-1234"


class PretendComposio(PretendGmail):
    """Also handles connecting an account."""

    def __init__(self, me):
        super().__init__(me)
        self.accounts, self.configs, self.status_of = [], [], {}

    def __call__(self, request):
        path = request.url.path.removeprefix("/api/v3.1")
        if request.headers["x-api-key"] == "good-key-12345":
            request.headers["x-api-key"] = "good"
        if request.headers["x-api-key"] == "good":
            if path == "/auth_configs" and request.method == "GET":
                return httpx.Response(200, json={"items": self.configs})
            if path == "/auth_configs":
                self.configs.append({"id": "ac_1", "status": "ENABLED"})
                return httpx.Response(201, json={"auth_config": {"id": "ac_1"}})
            if path == "/connected_accounts/link":
                self.link = httpx.Response(200, content=request.content).json()
                self.status_of["acc_1"] = "INITIATED"
                return httpx.Response(201, json={"redirect_url": "https://connect.example/x", "connected_account_id": "acc_1"})
            if path.startswith("/connected_accounts/"):
                return httpx.Response(200, json={
                    "status": self.status_of[path.split("/")[-1]], "user_id": f"owner of {path.split('/')[-1]}"})
        return super().__call__(request)


@pytest.fixture
def web(world, monkeypatch):
    """A fresh app, with nothing filled in."""
    world.blank = world.s.model_copy(update=dict(agent_email="", agent_password="", customer_inbox="", llm_api_key=""))
    monkeypatch.setattr(api, "get_settings", lambda: world.blank)
    monkeypatch.setattr(understand, "ask", lambda c, s, temperature=0: Reading(automatic=False, unsure=False, findings=[
        Finding(action="promise", quote=c.text, reason="r", invoice_nos=["INV-1"], amount_rupees=None, promised_date="2026-12-30")]))
    with TestClient(api.app) as client:
        yield client


@pytest.fixture
def gmail(world, monkeypatch):
    pretend = PretendComposio(world.s.agent_email)
    real = composio.ComposioGmail.__init__
    monkeypatch.setattr(composio.ComposioGmail, "__init__", lambda self, s: real(self, s, httpx.MockTransport(pretend)))
    monkeypatch.setattr(composio.ComposioGmail, "account", None)
    return pretend


def ok(web, path, **body):
    r = web.post(f"/api/setup/{path}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def wrong(web, path, step, text, **body):
    r = web.post(f"/api/setup/{path}", json=body)
    assert r.status_code == 422 and r.json()["step"] == step and text in r.json()["detail"], r.text


def test_set_up_with_a_password_then_start(world, web):
    shown = web.get("/api/setup").json()
    assert (shown["file"]["invoices"], shown["file"]["customers"]) == (43, 20)
    assert "INV-101" in shown["preview"]["subject"] and not shown["started"]
    assert not any(shown[k]["ready"] for k in ("mail", "inbox", "ai"))

    wrong(web, "start", "mail", "Connect the agent's Gmail")
    ok(web, "mail/password", email=world.s.agent_email, password="abcd efgh ijkl mnop")
    wrong(web, "start", "inbox", "Choose a test inbox")
    wrong(web, "inbox", "inbox", "two different accounts", email=world.s.agent_email)
    wrong(web, "inbox", "inbox", "without a +", email="me+x@gmail.com")
    wrong(web, "inbox", "inbox", "full email", email="me")
    ok(web, "inbox", email=world.s.customer_inbox)
    wrong(web, "start", "ai", "Add an AI key")
    ok(web, "ai", key=ROUTER_KEY)
    assert world.one("SELECT count(*) n FROM invoices")["n"] == 0  # nothing starts by itself

    assert ok(web, "start") == {"invoices": 43}
    wrong(web, "start", "file", "already started")
    world.s = setup.current(world.conn, world.blank)
    world.tick()
    assert world.one("SELECT count(*) n FROM sent_emails WHERE status='sent'")["n"] == 43
    state = web.get("/api/state").json()
    assert state["counts"] == {"chasing": 43} and state["unpaid_paise"] == 98_88_360_00
    assert state["agent_email"] == world.s.agent_email and state["next_email_at"].startswith("2026-12-24")


def test_secrets_never_come_back(world, web):
    ok(web, "mail/password", email=world.s.agent_email, password="abcdefghijklmnop")
    ok(web, "ai", key=ROUTER_KEY)
    text = web.get("/api/setup").text + web.get("/api/state").text
    assert "abcdefgh" not in text and ROUTER_KEY not in text and '"key_end":"1234"' in text


def test_sign_in_with_google_through_composio(world, web, gmail):
    wrong(web, "mail/composio", "mail", "refused this key", key="bad")
    for key in ("ck_bad", "uak_bad"):
        wrong(web, "mail/composio", "mail", "project key, which starts with ak_", key=key)
    assert ok(web, "mail/composio", key="good-key-12345") == {"accounts": []}
    link = ok(web, "mail/composio/link", key="good-key-12345")
    assert link == {"url": "https://connect.example/x", "account_id": "acc_1"}
    assert gmail.link["auth_config_id"] == "ac_1" and gmail.link["callback_url"] == "http://testserver/?gmail=done"
    done = dict(key="good-key-12345", account_id="acc_1")
    assert ok(web, "mail/composio/finish", **done) == {"connected": False}
    assert not web.get("/api/setup").json()["mail"]["ready"]
    gmail.status_of["acc_1"] = "ACTIVE"
    assert ok(web, "mail/composio/finish", **done) == {"connected": True}
    assert web.get("/api/setup").json()["mail"] == dict(ready=True, email=world.s.agent_email, by="composio", key_end="2345")
    gmail.accounts = ["acc_1"]
    # An empty key means the saved one.
    assert ok(web, "mail/composio") == {"accounts": [{"id": "acc_1", "email": world.s.agent_email}]}
    gmail.status_of["acc_1"] = "FAILED"
    wrong(web, "mail/composio/finish", "mail", "did not finish", **done)


def test_a_broken_gmail_account_does_not_hide_the_others(world, web, gmail):
    gmail.accounts, gmail.broken = ["old", "acc_1"], {"old": 422}
    assert ok(web, "mail/composio", key="good") == {"accounts": [{"id": "acc_1", "email": world.s.agent_email}]}


def test_composio_problems_are_explained(world, web, gmail, monkeypatch):
    gmail.accounts, gmail.broken = ["acc_1"], {"acc_1": 500}
    wrong(web, "mail/composio", "mail", "Composio answered with error 500: Account is broken.", key="good")
    gmail.broken, gmail.status_of = {"acc_1": 422}, {"acc_1": "ACTIVE"}
    wrong(web, "mail/composio/finish", "mail", "error 422: Account is broken.", key="good", account_id="acc_1")

    def offline(self, *_, **__):
        raise httpx.ConnectError("no internet")
    monkeypatch.setattr(composio.ComposioGmail, "_call", offline)
    wrong(web, "mail/composio", "mail", "Check your internet connection", key="good")


@pytest.mark.parametrize("code, text", [(401, "refused"), (402, "no credit"), (404, "cannot use the model"), (500, "Try again")])
def test_a_bad_ai_key_is_explained_and_not_saved(world, web, monkeypatch, code, text):
    def fail(c, s, temperature=0):
        answer = httpx.Response(code, request=httpx.Request("POST", "http://ai"))
        raise understand.Unavailable("x") from openai.APIStatusError("x", response=answer, body=None)
    monkeypatch.setattr(understand, "ask", fail)
    wrong(web, "ai", "ai", text, key=ROUTER_KEY)
    assert not web.get("/api/setup").json()["ai"]["ready"]


def test_the_service_is_chosen_from_the_key(world, web):
    ok(web, "ai", key=ROUTER_KEY)
    s = setup.current(world.conn, world.blank)
    assert "openrouter" in s.llm_base_url and s.llm_model == "openai/gpt-4.1-mini"
    ok(web, "ai", key="sk-proj-something-long")
    s = setup.current(world.conn, world.blank)
    assert s.llm_base_url == "" and s.llm_model == "gpt-4.1-mini"


def test_a_refused_password_is_explained_and_not_saved(world, web, monkeypatch):
    def refuse(self):
        raise mailbox.LoginFailed("Check the email address and app password")
    monkeypatch.setattr(mailbox.PasswordMail, "check", refuse)
    wrong(web, "mail/password", "mail", "app password", email="a@g.test", password="x")
    assert not web.get("/api/setup").json()["mail"]["ready"]


def begin(world, web):
    ok(web, "mail/password", email=world.s.agent_email, password="abcdefghijklmnop")
    ok(web, "inbox", email=world.s.customer_inbox)
    ok(web, "ai", key=ROUTER_KEY)
    ok(web, "start")
    ok(web, "timing", seconds_per_day=86400)
    world.s = setup.current(world.conn, world.blank)
    world.tick()


def test_changing_the_test_inbox_moves_every_customer(world, web):
    begin(world, web)
    ok(web, "inbox", email="new@test.local")
    addresses = {r["contact_email"] for r in world.conn.execute("SELECT contact_email FROM customers")}
    assert len(addresses) == 20 and all(a.startswith("new+") for a in addresses)
    world.s = setup.current(world.conn, world.blank)
    world.skip(3)
    assert world.last_email("INV-101")["to_email"] == "new+sharma.traders@test.local"


def test_a_new_agent_account_starts_from_its_own_end(world, web):
    begin(world, web)
    ok(web, "mail/password", email="second@test.local", password="x")
    world.s = setup.current(world.conn, world.blank)
    world.reply("old mail about INV-101", subject="INV-101")  # already there before the agent looks
    world.tick()
    assert world.one("SELECT count(*) n FROM replies")["n"] == 0
    world.reply("> INV-101", subject="INV-101", sender="x@else.test")
    world.tick()
    assert world.one("SELECT count(*) n FROM replies")["n"] == 1


def test_timing_changes_the_running_clock(world, web):
    begin(world, web)
    ok(web, "timing", seconds_per_day=300, wait_days=5, seconds_between_emails=120)
    assert web.get("/api/setup").json()["seconds_between_emails"] == 120
    assert web.get("/api/state").json()["seconds_per_day"] == 300
    assert web.get("/api/setup").json()["wait_days"] == 5
    clock.change(world.conn, seconds_per_day=30)  # what the speed command does
    assert web.get("/api/setup").json()["seconds_per_day"] == 30
    assert web.post("/api/setup/timing", json={"seconds_per_day": 0}).status_code == 422


def test_start_date(world, web):
    ok(web, "timing", start_now=True)
    assert web.get("/api/setup").json()["start_now"] is True
    ok(web, "timing", start_now=False)
    assert web.get("/api/setup").json()["start_now"] is False
    assert Settings().business_start.day == 21


def test_start_over_keeps_the_connections(world, web):
    begin(world, web)
    world.reply("hello", to_invoice="INV-101")
    ok(web, "start-over")
    shown = web.get("/api/setup").json()
    assert not shown["started"] and shown["mail"]["ready"] and shown["inbox"]["ready"] and shown["ai"]["ready"]
    assert web.get("/api/state").json()["loaded"] is False
    ok(web, "start")
    world.tick()
    assert world.one("SELECT count(*) n FROM sent_emails")["n"] == 43
    assert world.one("SELECT count(*) n FROM replies")["n"] == 0


def test_start_over_waits_for_the_agent_to_finish(world, web, monkeypatch):
    begin(world, web)
    busy = []

    def during_the_round(*_):
        with db.connect() as other:
            with pytest.raises(setup.Problem, match="still busy"):
                setup.start_over(other, wait_seconds=1)
        busy.append(True)
    monkeypatch.setattr(worker, "run_once", during_the_round)
    monkeypatch.setattr(worker, "get_settings", lambda: world.blank)
    assert worker.take_turn(world.conn, world.book) is True and busy
    assert setup.started(world.conn)
    ok(web, "start-over")
    assert worker.take_turn(world.conn, world.book) is False  # nothing to do until Start


def test_other_websites_cannot_use_it(world, web):
    body = {"wait_days": 5}
    assert web.post("/api/setup/timing", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert web.get("/api/setup", headers={"Host": "evil.example"}).status_code == 400
    assert web.post("/api/setup/timing", json=body, headers={"Origin": "http://testserver"}).status_code == 200
