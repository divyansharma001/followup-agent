"""Checks on the invoice file, playbook, clock and answer keys."""

import csv
import json
import re
from datetime import date, datetime, timedelta, timezone

import pytest

from app import clock, playbook
from app.config import ROOT
from app.intake import COLUMNS, BadFile, read_file
from app.lifecycle import pick_status

TODAY = date(2026, 12, 21)
GOOD = ["A Ltd", "Asha", "a@example.com", "INV-1", "2026-10-01", "2026-11-01", "100"]


def file(tmp_path, *rows, header=COLUMNS):
    path = tmp_path / "in.csv"
    with path.open("w", newline="") as f:
        csv.writer(f).writerows([header, *rows])
    return path


def test_real_file_loads():
    rows = read_file(ROOT / "invoices.csv", TODAY)
    assert (len(rows), len({r.customer for r in rows})) == (43, 20)
    assert rows[0].amount_paise == 75090_00


@pytest.mark.parametrize("column,value,message", [
    ("amount_inr", "0", "above zero"), ("amount_inr", "-5", "above zero"),
    ("amount_inr", "12.5", "above zero"), ("amount_inr", "", "empty"),
    ("due_date", "2026-02-30", "real"), ("due_date", "2026-09-01", "before the invoice date"),
    ("due_date", "2026-12-21", "not overdue"), ("invoice_no", "101", "not like INV-101"),
    ("contact_email", "nope", "not valid"),
])
def test_bad_values_are_refused(tmp_path, column, value, message):
    row = list(GOOD)
    row[COLUMNS.index(column)] = value
    with pytest.raises(BadFile, match=message):
        read_file(file(tmp_path, row), TODAY)


def test_all_errors_are_listed_together(tmp_path):
    other = ["A Ltd", "Someone Else", "a@example.com", "INV-1", "2026-10-01", "2026-11-01", "5"]
    with pytest.raises(BadFile) as error:
        read_file(file(tmp_path, GOOD, other), TODAY)
    text = str(error.value)
    assert "line 3: INV-1 appears twice" in text and "two different contacts" in text


def test_missing_column_and_empty_file(tmp_path):
    with pytest.raises(BadFile, match="missing columns: amount_inr"):
        read_file(file(tmp_path, GOOD[:-1], header=COLUMNS[:-1]), TODAY)
    with pytest.raises(BadFile, match="no invoices"):
        read_file(file(tmp_path), TODAY)


def test_playbook_rules():
    assert [s.day for s in playbook.load().steps] == [0, 3, 7]
    step = dict(step=1, name="A", day=0, subject="s", body="b")
    for bad in ([dict(step, body="{password}")], [dict(step, day=1)],
                [step, dict(step, step=2)], [step, dict(step, step=3, day=2)], []):
        with pytest.raises(ValueError):
            playbook.Playbook(steps=bad)


@pytest.mark.parametrize("paise,text", [
    (75090_00, "75,090"), (130280_00, "1,30,280"), (1_00_00_000_00, "1,00,00,000"),
    (500_00, "500"), (100050, "1,000.50")])
def test_rupees(paise, text):
    assert playbook.rupees(paise) == text


def test_clock_runs_fast_and_pauses():
    real = datetime(2026, 12, 31, tzinfo=timezone.utc)
    start = datetime(2026, 12, 21, 9, tzinfo=clock.INDIA)
    row = dict(real_anchor=real, business_anchor=start, seconds_per_day=60, paused=False)
    assert clock.business_time(row, real + timedelta(minutes=3)) == start + timedelta(days=3)
    assert clock.business_time(row | {"paused": True}, real + timedelta(minutes=3)) == start


@pytest.mark.parametrize("facts,status", [
    (dict(), "chasing"), (dict(has_promise=True), "promised"),
    (dict(open_items={"request"}), "chasing"),
    (dict(open_items={"no_reply"}, has_promise=True), "needs_decision"),
    (dict(open_items={"dispute", "no_reply"}), "disputed"),
    (dict(open_items={"says_paid", "dispute"}), "waiting_confirmation"),
    (dict(open_items={"says_paid"}, unpaid_paise=0), "paid"),
    (dict(closed=True, unpaid_paise=0), "closed")])
def test_status_order(facts, status):
    assert pick_status(**dict(closed=False, unpaid_paise=1, open_items=set(), has_promise=False) | facts) == status


def test_answer_keys_agree_with_the_given_files():
    amounts = {r["invoice_no"]: int(r["amount_inr"]) for r in csv.DictReader((ROOT / "invoices.csv").open())}
    samples = json.loads((ROOT / "evals/sample_replies.json").read_text())
    held_out = [c for name in ("held_out", "held_out_2") for c in json.loads((ROOT / f"evals/{name}.json").read_text())]
    given = [t.strip() for t in re.findall(r"^\s*> (.*)$", (ROOT / "sample_replies.md").read_text(), re.M)]
    assert [c["text"] for c in samples] == given and len(held_out) == 32
    assert not {c["text"] for c in held_out} & set(given)
    for case in samples + held_out:
        totals = {}
        for e in case["expected"]:
            assert e["action"] in {"promise", "dispute", "says_paid", "request", "other", "hand_to_person"}
            assert ("date" in e) == (e["action"] == "promise")
            if "date" in e:
                assert date.fromisoformat(e["date"]) >= date.fromisoformat(case["received"])
            totals[e["invoice"]] = totals.get(e["invoice"], 0) + e.get("amount", 0)
        assert all(total <= amounts[no] for no, total in totals.items()), case["id"]
