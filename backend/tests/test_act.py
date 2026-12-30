"""Whole stories from a customer's reply to the invoice's new status."""

import pytest

from app import clock


def promise(*nos, day, amount=None):
    return dict(invoice_nos=list(nos), action="promise", promised_date=day, amount_rupees=amount)


def act(action, *nos, **more):
    return dict(invoice_nos=list(nos), action=action) | more


def events(world, no):
    return [r["event"] for r in world.conn.execute("SELECT event FROM activity WHERE invoice_no=%s ORDER BY id", (no,))]


def test_promise_stops_emails_and_a_missed_date_goes_to_a_person(world):
    world.start()
    world.says("We will pay by 23 December", promise("INV-101", day="2026-12-23"), to_invoice="INV-101")
    assert world.invoice("INV-101")["status"] == "promised"
    world.skip(2)  # 23 December: the day is not over
    assert world.invoice("INV-101")["status"] == "promised"
    world.skip(1)
    assert world.invoice("INV-101")["status"] == "needs_decision" and world.items("INV-101") == ["promise_passed"]
    world.skip(10)
    assert world.invoice("INV-101")["steps_sent"] == 1
    assert world.invoice("INV-102")["steps_sent"] == 3  # the other invoice was still chased
    assert events(world, "INV-101") == ["Chasing started", "Reminder sent", "Reply received", "Promise recorded",
                                        "Chasing stopped", "Sent to a person"]


def test_dispute_then_says_paid_keeps_both_open(world):
    world.start()
    world.says("2 coils damaged", act("dispute", "INV-103"), to_invoice="INV-103")
    assert world.invoice("INV-103")["status"] == "disputed"
    world.says("Already paid", act("says_paid", "INV-103"), to_invoice="INV-103")
    assert world.invoice("INV-103")["status"] == "waiting_confirmation"
    assert world.items("INV-103") == ["dispute", "says_paid"]
    assert world.asked[-1].invoices[0].problem == "because"  # the AI was told about the dispute
    assert "dispute - because" in world.asked[-1].history[0]
    assert world.one("SELECT count(*) n FROM payments")["n"] == 0


def test_request_is_flagged_and_chasing_continues(world):
    world.start()
    world.says("Unsubscribe", act("request", "INV-142"), to_invoice="INV-142")
    assert world.items("INV-142") == ["request"] and world.invoice("INV-142")["status"] == "chasing"
    world.skip(3)
    assert world.invoice("INV-142")["steps_sent"] == 2


def test_part_paid_and_the_rest_promised(world):
    world.start()
    world.says("Paid Rs 2,00,000 today, rest by month end", act("says_paid", "INV-121", amount_rupees=200000),
               promise("INV-121", day="2026-12-31"), to_invoice="INV-121")
    assert world.invoice("INV-121")["status"] == "waiting_confirmation"
    assert world.one("SELECT amount_paise FROM promises")["amount_paise"] == 170900_00


def test_one_reply_covers_three_invoices(world):
    world.start()
    nos = ["INV-109", "INV-110", "INV-111"]
    world.says("All three on 5 Jan", promise(*nos, day="2027-01-05"), to_invoice="INV-109")
    assert {world.invoice(n)["status"] for n in nos} == {"promised"}


def test_new_promise_replaces_the_old_one_and_answers_a_missed_one(world):
    world.start()
    world.says("Tomorrow", promise("INV-114", day="2026-12-22"), to_invoice="INV-114")
    world.skip(2)
    assert world.invoice("INV-114")["status"] == "needs_decision"
    world.says("Sorry, 30 Dec", promise("INV-114", day="2026-12-30"), to_invoice="INV-114")
    assert world.invoice("INV-114")["status"] == "promised"
    world.says("Make that 31 Dec", promise("INV-114", day="2026-12-31"), to_invoice="INV-114")
    assert [r["status"] for r in world.conn.execute("SELECT status FROM promises ORDER BY id")] == [
        "passed", "replaced", "active"]


def test_plain_reply_does_not_cancel_a_promise(world):
    world.start()
    world.says("By 30 Dec", promise("INV-101", day="2026-12-30"), to_invoice="INV-101")
    world.says("Thanks", act("other", "INV-101"), to_invoice="INV-101")
    assert world.invoice("INV-101")["status"] == "promised"


@pytest.mark.parametrize("finding,unsure", [
    (act("says_paid", "INV-103"), False),  # another customer's invoice
    (act("other", "INV-101"), True)])
def test_unsafe_answer_goes_to_a_person_and_changes_nothing_else(world, finding, unsure):
    world.start()
    world.says("Something odd", finding, unsure=unsure, to_invoice="INV-101")
    assert world.items("INV-101") == ["unread_reply"] and world.items("INV-103") == []
    assert world.one("SELECT count(*) n FROM reply_actions")["n"] == 0
    assert world.one("SELECT ai_output FROM replies")["ai_output"]["unsure"] is unsure


def test_ai_down_waits_then_gives_the_reply_to_a_person(world):
    world.start()
    world.reply("We will pay soon", to_invoice="INV-101")
    world.tick()
    world.tick()
    assert len(world.asked) == 1  # it waits before trying again
    world.skip(3)
    assert world.invoice("INV-101")["steps_sent"] == 1  # and does not email over the unread reply
    for _ in range(2):
        world.conn.execute("UPDATE replies SET retry_at = now()")
        world.tick()
    assert len(world.asked) == 3 and world.items("INV-101") == ["unread_reply"]
    assert world.invoice("INV-102")["steps_sent"] == 2  # the rest of the customer moves again


def test_reply_on_a_paid_invoice_never_reopens_it(world):
    world.start()
    world.conn.execute("UPDATE invoices SET status='closed', close_note='x', next_action_at=NULL WHERE invoice_no='INV-108'")
    world.says("Paid", act("says_paid", "INV-108"), to_invoice="INV-108")
    assert world.invoice("INV-108")["status"] == "closed" and world.items("INV-108") == ["request"]


def test_machine_reply_found_by_the_ai_does_not_count_as_an_answer(world):
    world.start()
    world.says("Ticket EJM-44817", act("other", "INV-137"), automatic=True, to_invoice="INV-137")
    for days in (3, 4, 3):
        world.skip(days)
    assert world.items("INV-137") == ["no_reply"]


def test_second_reply_waits_for_the_first(world):
    world.start()
    world.reply("first", to_invoice="INV-101")
    world.tick()
    world.says("second", act("other", "INV-101"), to_invoice="INV-101")
    assert [c.text for c in world.asked] == ["first"]
