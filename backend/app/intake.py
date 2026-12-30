"""Loads the invoice file. If any line is wrong, nothing is loaded."""

import csv
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app import clock, lifecycle
from app.config import ROOT, Settings
from app.playbook import long_date

COLUMNS = ["customer", "contact_name", "contact_email", "invoice_no",
           "invoice_date", "due_date", "amount_inr"]
INVOICE_NO = re.compile(r"INV-\d+")
EMAIL = re.compile(r"[^@\s+]+@[^@\s]+\.[^@\s]+")


class BadFile(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("The invoice file has problems:\n" + "\n".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class InvoiceRow:
    customer: str
    contact_name: str
    contact_email: str
    invoice_no: str
    invoice_date: date
    due_date: date
    amount_paise: int


def read_file(path: Path, today: date) -> list[InvoiceRow]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise BadFile([f"missing columns: {', '.join(missing)}"])
        raw = [(reader.line_num, row) for row in reader]
    if not raw:
        raise BadFile(["the file has no invoices"])

    rows, errors, seen, contacts, owners = [], [], set(), {}, {}
    for line, row in raw:
        row = {c: (row[c] or "").strip() for c in COLUMNS}
        wrong = [f"{c} is empty" for c in COLUMNS if not row[c]]
        if not wrong:
            if not INVOICE_NO.fullmatch(row["invoice_no"]):
                wrong.append(f"invoice number {row['invoice_no']!r} is not like INV-101")
            if row["invoice_no"] in seen:
                wrong.append(f"{row['invoice_no']} appears twice")
            seen.add(row["invoice_no"])
            if not EMAIL.fullmatch(row["contact_email"]):
                wrong.append(f"email {row['contact_email']!r} is not valid")
            contact = (row["contact_name"], row["contact_email"].lower())
            if contacts.setdefault(row["customer"], contact) != contact:
                wrong.append(f"{row['customer']} has two different contacts")
            if owners.setdefault(contact[1], row["customer"]) != row["customer"]:
                wrong.append(f"{contact[1]} belongs to two customers")
            if not re.fullmatch(r"[1-9]\d{0,11}", row["amount_inr"]):
                wrong.append(f"amount {row['amount_inr']!r} is not a whole number above zero")
            try:
                issued = date.fromisoformat(row["invoice_date"])
                due = date.fromisoformat(row["due_date"])
            except ValueError:
                wrong.append("dates must be real and look like 2026-11-30")
            else:
                if due < issued:
                    wrong.append("due date is before the invoice date")
                if due >= today:
                    wrong.append(f"not overdue yet on {today}")
        if wrong:
            errors += [f"line {line}: {w}" for w in wrong]
            continue
        rows.append(InvoiceRow(row["customer"], *contact, row["invoice_no"], issued, due,
                               int(row["amount_inr"]) * 100))
    if errors:
        raise BadFile(errors)
    return rows


def test_address(placeholder: str, inbox: str) -> str:
    """sharma.traders@example.com becomes you+sharma.traders@gmail.com."""
    name, domain = inbox.split("@")
    return f"{name}+{placeholder.split('@')[0].lower()}@{domain}"


def load(conn, settings: Settings, path: Path = ROOT / "invoices.csv") -> int:
    """Start the clock and put every invoice into chasing."""
    with conn.transaction():
        if conn.execute("SELECT 1 FROM invoices LIMIT 1").fetchone():
            raise RuntimeError("Invoices are already loaded")
        clock.start(conn, settings.business_start, settings.seconds_per_day)
        now = clock.now(conn)
        rows = read_file(path, now.date())
        ids = {}
        for r in rows:
            if r.customer not in ids:
                email = (test_address(r.contact_email, settings.customer_inbox)
                         if settings.test_inbox_only else r.contact_email)
                ids[r.customer] = conn.execute(
                    "INSERT INTO customers (name, contact_name, contact_email)"
                    " VALUES (%s, %s, %s) RETURNING id",
                    (r.customer, r.contact_name, email)).fetchone()["id"]
            conn.execute(
                "INSERT INTO invoices (invoice_no, customer_id, amount_paise, invoice_date,"
                " due_date, next_action_at) VALUES (%s, %s, %s, %s, %s, %s)",
                (r.invoice_no, ids[r.customer], r.amount_paise, r.invoice_date, r.due_date, now))
            lifecycle.log(conn, now, "Chasing started",
                          f"Invoice was due on {long_date(r.due_date)} and is unpaid", invoice_no=r.invoice_no)
    return len(rows)
