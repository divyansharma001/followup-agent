"""The whole job, from the first email to the last decision, with rules checked at every step."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from app import api, clock, intake
from app.config import ROOT

CASES = json.loads((ROOT / "evals/sample_replies.json").read_text())


@pytest.fixture
def web(world, monkeypatch):
    monkeypatch.setattr(api, "get_settings", lambda: world.s)
    with TestClient(api.app) as client:
        yield client


def findings(case):
    """The right answer for a given reply, in the form the AI fills in."""
    written = case["text"].replace(",", "")
    if case["id"] == 32:
        return [dict(invoice_nos=["INV-133", "INV-134"], action="says_paid", amount_rupees=167610),
                dict(invoice_nos=["INV-132"], action="promise", promised_date="2027-01-31")]
    return [dict(invoice_nos=[e["invoice"]], action=e["action"], promised_date=e.get("date"),
                 amount_rupees=e["amount"] if str(e.get("amount")) in written else None) for e in case["expected"]]


def watch(world):
    """Move the agent one round, and check that it broke no rule."""
    before = {r["invoice_no"]: r["status"] for r in world.conn.execute("SELECT * FROM invoices")}
    last = world.one("SELECT COALESCE(max(id), 0) AS n FROM sent_emails")["n"]
    world.tick()
    for e in world.conn.execute("SELECT * FROM sent_emails WHERE id > %s", (last,)):
        assert before[e["invoice_no"]] == "chasing", f"{e['invoice_no']} was {before[e['invoice_no']]}"
    rules = {
        "same email twice": "SELECT 1 FROM sent_emails GROUP BY invoice_no, round, step HAVING count(*) > 1",
        "agent recorded money": "SELECT 1 FROM activity WHERE event='Payment recorded' AND actor='agent'",
        "missing reason": "SELECT 1 FROM activity WHERE trim(reason) = ''",
        "stopped, but nobody is told": "SELECT 1 FROM invoices i WHERE status IN ('disputed','waiting_confirmation','needs_decision')"
            " AND NOT EXISTS (SELECT 1 FROM attention_items a WHERE a.invoice_no=i.invoice_no AND resolved_at IS NULL)",
        "promised without a promise": "SELECT 1 FROM invoices i WHERE status='promised'"
            " AND NOT EXISTS (SELECT 1 FROM promises p WHERE p.invoice_no=i.invoice_no AND p.status='active')",
        "ended, but still open": "SELECT 1 FROM invoices i JOIN attention_items a USING (invoice_no)"
            " WHERE i.status='closed' AND a.resolved_at IS NULL",
    }
    for name, sql in rules.items():
        assert not world.conn.execute(sql).fetchone(), name


def test_every_given_reply_until_every_invoice_is_finished(world, web):
    world.start()
    clock.change(world.conn, skip_days=1)
    for case in CASES:
        world.says(case["text"], *findings(case), to_invoice=case["thread"][0])
    counts = {r["status"]: r["n"] for r in world.conn.execute("SELECT status, count(*) n FROM invoices GROUP BY 1")}
    assert counts == {"chasing": 13, "promised": 13, "disputed": 6, "waiting_confirmation": 11}

    # Two months pass. A person clears the list every few days.
    answers = {"says_paid": "received", "dispute": "resolved", "promise_passed": "resume",
               "no_reply": "close", "no_clear_answer": "close", "request": "done"}
    resumed = set()
    for _ in range(30):
        clock.change(world.conn, skip_days=2)
        watch(world)
        for item in web.get("/api/attention").json():
            action = answers[item["type"]]
            body = {"action": action, "note": "Agreed on the phone"}
            if action == "received":
                body |= {"amount_paise": item["claimed_paise"], "tds_paise": item["suggested_tds_paise"]}
            if action == "resume":
                resumed.add(item["invoice_no"])
            answer = web.post(f"/api/attention/{item['id']}", json=body)
            # Closing an invoice also clears its other items.
            assert answer.status_code in (200, 409), (item, answer.text)
        watch(world)

    ended = {r["status"]: r["n"] for r in world.conn.execute("SELECT status, count(*) n FROM invoices GROUP BY 1")}
    assert set(ended) == {"paid", "closed"} and sum(ended.values()) == 43
    assert ended["paid"] == 10  # all "says paid", except INV-121, which paid only a part
    assert "INV-138" in resumed and world.last_email("INV-138")["step"] == 3
    assert web.get("/api/attention").json() == []


def test_the_full_cycle_runs_in_seconds_on_a_fast_clock(world):
    """The README asks for a cycle in minutes. Here one day is one second."""
    world.s.seconds_per_day = 1
    world.first_look()
    intake.load(world.conn, world.s)
    stop = time.time() + 40
    while time.time() < stop:
        world.tick()
        if world.one("SELECT count(*) n FROM invoices WHERE status='needs_decision'")["n"] == 43:
            break
        time.sleep(0.2)
    assert world.one("SELECT count(*) n FROM sent_emails WHERE status='sent'")["n"] == 129
    gaps = world.one("SELECT min(b.business_at - a.business_at) AS first, min(c.business_at - b.business_at) AS second"
                     " FROM sent_emails a JOIN sent_emails b USING (invoice_no) JOIN sent_emails c USING (invoice_no)"
                     " WHERE a.step=1 AND b.step=2 AND c.step=3")
    assert gaps["first"].days >= 3 and gaps["second"].days >= 4
    assert {r["type"] for r in world.conn.execute("SELECT type FROM attention_items")} == {"no_reply"}
