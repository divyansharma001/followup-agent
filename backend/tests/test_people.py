"""What each button does, through the real API."""

import pytest
from fastapi.testclient import TestClient

from app import api
from test_act import act, promise


@pytest.fixture
def web(world, monkeypatch):
    monkeypatch.setattr(api, "get_settings", lambda: world.s)
    with TestClient(api.app) as client:
        yield client


def item(web, no, kind=None):
    return next(i for i in web.get("/api/attention").json() if i["invoice_no"] == no and kind in (None, i["type"]))


def press(web, no, action, status=200, kind=None, **more):
    r = web.post(f"/api/attention/{item(web, no, kind)['id']}", json=dict(action=action, **more))
    assert r.status_code == status, r.text
    return r.json()


def test_dashboard(world, web):
    world.start()
    world.says("By 30 December", promise("INV-101", day="2026-12-30"), to_invoice="INV-101")
    world.says("Paid", act("says_paid", "INV-141"), to_invoice="INV-141")
    d = web.get("/api/dashboard").json()
    assert (d["emails"], d["replies"]) == (43, 2)
    assert d["promises"] == [dict(date="2026-12-30", paise=75090_00, invoices=["INV-101"], customers=["Sharma Traders"])]
    assert d["plans"] == [dict(date="2026-12-24", count=41, invoice_no="INV-102", step="Follow-up")]
    assert d["customers"][0] == dict(name="Annapurna Foods", unpaid_paise=12_72_240_00, needs_you=True,
                                     statuses=["chasing", "chasing", "waiting_confirmation"])
    assert {r["event"] for r in d["latest"]} >= {"Promise recorded", "Sent to a person"}


def test_says_paid_then_confirmed(world, web):
    world.start()
    world.says("Paid", act("says_paid", "INV-141"), to_invoice="INV-141")
    shown = item(web, "INV-141")
    assert (shown["customer"], shown["reply_text"], shown["unpaid_paise"]) == ("Annapurna Foods", "Paid", 563460_00)
    press(web, "INV-141", "received", amount_paise=563460_00)
    assert world.invoice("INV-141")["status"] == "paid"
    world.skip(3)
    assert world.invoice("INV-141")["steps_sent"] == 1


def test_says_paid_but_not_received_resumes_with_the_next_step(world, web):
    world.start()
    world.says("Paid", act("says_paid", "INV-141"), to_invoice="INV-141")
    world.skip(5)
    press(web, "INV-141", "not_received")
    world.tick()
    assert world.last_email("INV-141")["step"] == 2
    world.skip(3.9)
    assert world.invoice("INV-141")["steps_sent"] == 2
    world.skip(0.1)
    assert world.invoice("INV-141")["steps_sent"] == 3


def test_tds_is_suggested_and_settles_the_invoice(world, web):
    world.start()
    world.says("Deducted TDS, paid Rs 40,670", act("says_paid", "INV-119", amount_rupees=40670), to_invoice="INV-119")
    shown = item(web, "INV-119")
    assert (shown["claimed_paise"], shown["suggested_tds_paise"]) == (40670_00, 830_00)
    press(web, "INV-119", "received", amount_paise=40670_00, tds_paise=830_00)
    assert world.invoice("INV-119")["status"] == "paid"


def test_part_payment_keeps_the_promise_for_the_rest(world, web):
    world.start()
    world.says("Paid Rs 2,00,000 today, rest by month end", act("says_paid", "INV-121", amount_rupees=200000),
               promise("INV-121", day="2026-12-31"), to_invoice="INV-121")
    press(web, "INV-121", "received", amount_paise=200000_00)
    assert world.invoice("INV-121")["status"] == "promised"
    world.skip(11)
    assert world.invoice("INV-121")["status"] == "needs_decision"
    press(web, "INV-121", "resume")
    world.tick()
    assert "Rs 1,70,900" in world.last_email("INV-121")["body"]


def test_first_part_of_a_promise_kept_then_second_missed(world, web):
    world.start()
    world.says("Rs 20,000 on 25 Dec, rest by 15 January", promise("INV-107", day="2026-12-25", amount=20000),
               promise("INV-107", day="2027-01-15"), to_invoice="INV-107")
    world.skip(5)
    assert world.items("INV-107") == ["promise_passed"]
    assert web.post("/api/invoices/INV-107/payments", json=dict(amount_paise=20000_00)).status_code == 200
    assert world.invoice("INV-107")["status"] == "promised"
    assert [r["status"] for r in world.conn.execute("SELECT status FROM promises ORDER BY id")] == ["kept", "active"]


def test_dispute_blocks_chasing_until_it_is_settled(world, web):
    world.start()
    world.says("Damaged", act("dispute", "INV-103"), to_invoice="INV-103")
    world.says("Paid", act("says_paid", "INV-103"), to_invoice="INV-103")
    press(web, "INV-103", "not_received", kind="says_paid")
    assert world.invoice("INV-103")["status"] == "disputed"
    press(web, "INV-103", "resolved")
    assert world.invoice("INV-103")["status"] == "chasing"


def test_close_needs_a_note_and_ends_everything(world, web):
    world.start()
    for days in (3, 4, 3):
        world.skip(days)
    assert "note" in press(web, "INV-104", "close", status=422, note="  ")["detail"]
    press(web, "INV-104", "close", note="Written off")
    assert world.invoice("INV-104")["status"] == "closed"
    world.skip(20)
    assert world.invoice("INV-104")["steps_sent"] == 3


def test_resume_after_silence_starts_round_two(world, web):
    world.start()
    for days in (3, 4, 3):
        world.skip(days)
    press(web, "INV-104", "resume")
    world.tick()
    assert (world.last_email("INV-104")["round"], world.last_email("INV-104")["step"]) == (2, 1)


def test_request_done_and_new_email(world, web):
    world.start()
    world.says("Use our new address", act("request", "INV-115"), to_invoice="INV-115")
    assert "Test mode" in press(web, "INV-115", "done", status=422, new_email="x@other.test")["detail"]
    name, domain = world.s.customer_inbox.split("@")
    press(web, "INV-115", "done", new_email=f"{name}+new@{domain}")
    world.skip(3)
    assert world.last_email("INV-115")["to_email"] == f"{name}+new@{domain}"


def test_unmatched_reply_is_assigned_and_then_read(world, web):
    world.start()
    world.says("We will pay on 30 December", promise("INV-101", day="2026-12-30"))
    assert world.items(None) == ["unmatched_reply"] and item(web, None)["unpaid_paise"] is None
    press(web, None, "assign", status=422, invoice_no="INV-999")
    press(web, None, "assign", invoice_no="INV-101")
    world.tick()
    assert world.invoice("INV-101")["status"] == "promised"


def test_person_reads_an_unclear_reply_as_a_promise(world, web):
    world.start()
    world.says("Cheque dated 28/12", act("other", "INV-120"), unsure=True, to_invoice="INV-120")
    press(web, "INV-120", "promise", status=422, promised_date="2026-12-01")
    press(web, "INV-120", "promise", promised_date="2026-12-28")
    assert world.invoice("INV-120")["status"] == "promised"


def test_wrong_and_repeated_decisions_are_refused(world, web):
    world.start()
    world.says("Paid", act("says_paid", "INV-141"), to_invoice="INV-141")
    number = item(web, "INV-141")["id"]
    press(web, "INV-141", "close", status=422, note="x")
    press(web, "INV-141", "received", status=422, amount_paise=999999_00)
    press(web, "INV-141", "received", status=422)
    press(web, "INV-141", "not_received")
    assert web.post(f"/api/attention/{number}", json={"action": "not_received"}).status_code == 409
    assert web.post("/api/attention/9999", json={"action": "done"}).status_code == 404


def test_lists_detail_activity_and_clock(world, web):
    assert web.get("/api/state").json()["loaded"] is False
    world.start()
    world.says("Paid", act("says_paid", "INV-141"), to_invoice="INV-141")
    assert len(web.get("/api/invoices").json()) == 43
    detail = web.get("/api/invoices/INV-141").json()
    assert detail["emails"][0]["step"] == 1 and detail["replies"][0]["new_text"] == "Paid"
    assert all(a["reason"] for a in detail["activity"])
    assert web.get("/api/invoices/INV-999").status_code == 404
    first = web.get("/api/activity").json()
    assert len(first["rows"]) == 50 and first["more"]
    assert web.get(f"/api/activity?before={first['rows'][-1]['id']}").json()["rows"][0]["id"] < first["rows"][-1]["id"]
    assert {r["invoice_no"] for r in web.get("/api/activity?search=annapurna").json()["rows"]} == {
        "INV-139", "INV-140", "INV-141"}
    assert {r["event"] for r in web.get("/api/activity?kind=emails").json()["rows"]} == {"Reminder sent"}
    before = web.get("/api/state").json()["now"]
    assert web.post("/api/clock", json={"skip_days": 1}).json()["now"] > before
    assert web.post("/api/clock", json={"skip_days": -1}).status_code == 422
