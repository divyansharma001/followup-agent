"""Checks on what the AI answers. No AI is called here."""

from datetime import date

import pytest

from app.evals import score
from app.understand import (Context, Finding, NotSafe, OpenInvoice, Reading, amounts_in, calendar,
                            check, dates_in, matching_invoices, prompt)

DUE = date(2026, 12, 1)
TODAY = date(2026, 12, 22)


def ctx(text, *invoices, about=None):
    items = [OpenInvoice(no, rupees * 100, DUE) for no, rupees in (invoices or [("INV-1", 1000)])]
    return Context(TODAY, "A Ltd", about or [items[0].invoice_no], items, text)


def f(action, *nos, amount=None, day=None, quote=None):
    return dict(invoice_nos=list(nos or ["INV-1"]), action=action, amount_rupees=amount,
                promised_date=day, reason="because", quote=quote)


def run(c, *findings, unsure=False):
    return [(d.invoice_no, d.action, d.amount_paise and d.amount_paise // 100, d.promised_date and str(d.promised_date))
            for d in check(c, Reading(automatic=False, unsure=unsure, findings=[
                Finding(**x | {"quote": x["quote"] or c.text}) for x in findings]))]


def test_no_amount_means_everything_unpaid():
    want = [("INV-1", "promise", 1000, "2026-12-30")]
    c = ctx("by 30 Dec")
    assert run(c, f("promise", day="2026-12-30")) == want
    assert run(c, f("promise", day="2026-12-30", amount=1000)) == want  # AI filled in the full amount


def test_part_now_and_the_rest_later():
    assert run(ctx("Rs 400 on 28 Dec, rest on 10 Jan"), f("promise", amount=400, day="2026-12-28"),
               f("promise", day="2027-01-10")) == [
        ("INV-1", "promise", 400, "2026-12-28"), ("INV-1", "promise", 600, "2027-01-10")]
    assert run(ctx("Paid Rs 400, rest by 31 Dec"), f("says_paid", amount=400), f("promise", day="2026-12-31")) == [
        ("INV-1", "says_paid", 400, None), ("INV-1", "promise", 600, "2026-12-31")]


def test_one_amount_split_over_invoices():
    c = ctx("Paid Rs 1,67,610. Rest by 31 Jan", ("INV-132", 584590), ("INV-133", 35950), ("INV-134", 131660))
    everything = ("INV-132", "INV-133", "INV-134")
    assert run(c, f("says_paid", *everything, amount=167610), f("promise", *everything, day="2027-01-31")) == [
        ("INV-133", "says_paid", 35950, None), ("INV-134", "says_paid", 131660, None),
        ("INV-132", "promise", 584590, "2027-01-31")]
    assert "Rs 1,67,610 exactly matches the unpaid total of INV-133 + INV-134" in prompt(c)
    with pytest.raises(NotSafe, match="split is not clear"):
        run(ctx("Paid Rs 500 for both", ("INV-1", 400), ("INV-2", 900)), f("says_paid", "INV-1", "INV-2", amount=500))


def test_two_possible_splits_are_not_guessed():
    items = [OpenInvoice(n, p, DUE) for n, p in (("A", 100), ("B", 200), ("C", 300))]
    assert matching_invoices(300, items) is None and matching_invoices(500, items) == ["B", "C"]


@pytest.mark.parametrize("text,finding,why", [
    ("Will pay", f("promise", day="31st"), "date is not clear"),
    ("Paid by 15 Dec", f("promise", day="2026-12-15"), "already passed"),
    ("Will pay in 2028", f("promise", day="2028-01-01"), "very far away"),
    ("Paid Rs 500", f("says_paid", amount=600), "not in the reply"),
    ("Paid Rs 5,000", f("says_paid", amount=5000), "more than INV-1 still owes"),
    ("Paid", f("says_paid", "INV-9"), "not this customer's invoice"),
    ("Paid", f("says_paid", quote="we have paid in full"), "quoted words"),
    ("Paid", f("says_paid", quote="..."), "quoted words"),
])
def test_unsafe_answers_are_refused(text, finding, why):
    with pytest.raises(NotSafe, match=why):
        run(ctx(text), finding)


def test_a_promise_without_a_date_is_not_a_promise():
    assert run(ctx("Will pay soon"), f("promise")) == [("INV-1", "other", None, None)]
    assert run(ctx("Goods damaged. Fix it and we will pay"), f("dispute"), f("promise")) == [("INV-1", "dispute", None, None)]


def test_unsure_and_empty_are_refused():
    with pytest.raises(NotSafe, match="not sure"):
        run(ctx("hmm"), f("other"), unsure=True)
    with pytest.raises(NotSafe, match="found nothing"):
        run(ctx("hmm"))
    empty = Reading(automatic=True, unsure=False, findings=[])
    assert [d.action for d in check(ctx("Ticket 5"), empty)] == ["other"]


def test_small_talk_and_repeats_are_dropped():
    got = run(ctx("Thanks. Paid. Please check"), f("other", quote="Thanks"), f("says_paid", quote="Paid"),
              f("says_paid", quote="Paid"), f("request", quote="Please check"))
    assert got == [("INV-1", "says_paid", 1000, None)]


def test_other_invoices_change_only_when_the_customer_means_them():
    two = [("INV-104", 1000), ("INV-105", 500)]
    claim = f("says_paid", "INV-104", "INV-105")
    numbers = lambda text: [n for n, *_ in run(ctx(text, *two), claim)]
    assert numbers("Payment done. UTR HDFCN52026122104471") == ["INV-104"]
    for text in ("Both are paid", "Paid, and the other one too", "104 and 105 are paid", "Paid Rs 1,500", "Dono ka payment ho gaya"):
        assert numbers(text) == ["INV-104", "INV-105"], text
    with pytest.raises(NotSafe, match="which invoice"):
        run(ctx("Paid", *two), f("says_paid", "INV-105"))


def test_a_repeated_promise_on_another_invoice_changes_nothing():
    old = OpenInvoice("INV-101", 1000_00, DUE, "promised", [(1000_00, date(2026, 12, 30))])
    c = Context(TODAY, "A Ltd", ["INV-102"], [old, OpenInvoice("INV-102", 500_00, DUE)], "With the other one")
    assert run(c, f("promise", "INV-101", "INV-102", day="2026-12-30")) == [("INV-102", "promise", 500, "2026-12-30")]


def test_amounts_and_calendar():
    assert amounts_in("Rs 2,00,000, 50k, 1.5 lakh, UTR HDFCN52026") == {200000_00, 50000_00, 150000_00}
    lines = calendar(TODAY).split("\n")
    for line in ("today = Tuesday 2026-12-22", "tomorrow = 2026-12-23", "this Friday = 2026-12-25",
                 "next Monday = 2026-12-28", "this week = 2026-12-27", "next week = 2027-01-03",
                 "end of this month = 2026-12-31", "mid January = 2027-01-15", "end of January = 2027-01-31"):
        assert line in lines


def test_the_score_notices_harmful_answers():
    want = [dict(invoice="INV-1", action="other")]
    assert score(want, [dict(invoice="INV-1", action="promise", amount=1, date="x")])["harmful"]
    safe = score(want, [dict(invoice="INV-1", action="hand_to_person")])
    assert not safe["harmful"] and safe["person"] and not safe["right"]


@pytest.mark.parametrize("text,day", [
    ("by 30th December", "2026-12-30"), ("on 5th Jan", "2027-01-05"), ("Jan 5", "2027-01-05"),
    ("on 31st", "2026-12-31"), ("on the 2nd", "2027-01-02"), ("05/01/2027", "2027-01-05"), ("5-1", "2027-01-05"),
    ("this Friday", "2026-12-25"), ("on Monday", "2026-12-28"), ("kal tak", "2026-12-23"),
    ("this week", "2026-12-27"), ("next week", "2027-01-03"), ("mid-January", "2027-01-15"),
    ("month end", "2026-12-31"), ("end of January", "2027-01-31"), ("in 3 days", "2026-12-25")])
def test_dates_the_customer_wrote_are_accepted(text, day):
    assert date.fromisoformat(day) in dates_in(text, TODAY)


@pytest.mark.parametrize("text", [
    "We were supposed to pay by 15 December but could not. Sorry.", "Will pay soon", "Will pay Rs 29,000",
    "UTR ICICR52026122998812"])
def test_a_made_up_date_is_refused(text):
    with pytest.raises(NotSafe, match="not in the reply"):
        run(ctx(text), f("promise", day="2026-12-29"))
