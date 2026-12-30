"""What a person can decide in the workspace, and what each decision does."""

from dataclasses import dataclass
from datetime import date

from app import clock, lifecycle
from app.config import Settings
from app.inbox import plain_address
from app.intake import EMAIL
from app.playbook import long_date, rupees

DECISION = ["resume", "close"]
CHOICES = {
    "says_paid": ["received", "not_received"],
    "dispute": ["resolved", "close"],
    "promise_passed": DECISION,
    "no_reply": DECISION,
    "no_clear_answer": DECISION,
    "unread_reply": ["resume", "promise", "close"],
    "send_failed": DECISION,
    "request": ["done"],
    "unmatched_reply": ["assign", "dismiss"],
}


class NotAllowed(ValueError):
    """The person asked for something the rules do not permit."""


class AlreadyHandled(RuntimeError):
    pass


@dataclass(frozen=True)
class Choice:
    action: str
    note: str = ""
    amount_paise: int | None = None
    tds_paise: int = 0
    promised_date: date | None = None
    invoice_no: str | None = None
    new_email: str | None = None


def _finish(conn, item: dict, c: Choice, now) -> None:
    conn.execute("UPDATE attention_items SET resolved_at=%s, resolution=%s, note=%s WHERE id=%s",
                 (now, c.action, c.note or None, item["id"]))


def _clear_items(conn, number: str, now, why: str, kinds: list[str] | None = None) -> None:
    conn.execute("UPDATE attention_items SET resolved_at=%s, resolution=%s WHERE invoice_no=%s"
                 " AND resolved_at IS NULL AND (%s::text[] IS NULL OR type::text = ANY(%s))",
                 (now, why, number, kinds, kinds))


def _cancel_promises(conn, number: str) -> None:
    conn.execute("UPDATE promises SET status='cancelled' WHERE invoice_no=%s AND status='active'", (number,))


def _pay(conn, number: str, c: Choice, now, why: str) -> None:
    left = lifecycle.unpaid(conn, number)
    amount = c.amount_paise or 0
    if amount <= 0 or c.tds_paise < 0:
        raise NotAllowed("Enter an amount above zero")
    if amount + c.tds_paise > left:
        raise NotAllowed(f"That is more than the Rs {rupees(left)} still unpaid")
    conn.execute("INSERT INTO payments (invoice_no, amount_paise, tds_paise, note, business_at)"
                 " VALUES (%s,%s,%s,%s,%s)", (number, amount, c.tds_paise, c.note or None, now))
    tds = f" and Rs {rupees(c.tds_paise)} TDS" if c.tds_paise else ""
    left -= amount + c.tds_paise
    after = f"Rs {rupees(left)} is still unpaid" if left else "The invoice is fully paid"
    lifecycle.log(conn, now, "Payment recorded", f"{why} Rs {rupees(amount)}{tds}. {after}",
                  invoice_no=number, actor="person")
    # A promise is kept once the unpaid amount is down to what it said would be left.
    conn.execute("UPDATE promises SET status='kept' WHERE invoice_no=%s AND status IN ('active','passed')"
                 " AND unpaid_after_paise >= %s", (number, left))
    if left == 0:
        _cancel_promises(conn, number)
        _clear_items(conn, number, now, "invoice paid")
    elif not conn.execute("SELECT 1 FROM promises WHERE invoice_no=%s AND status='passed'", (number,)).fetchone():
        _clear_items(conn, number, now, "promise kept", ["promise_passed"])


def _change_email(conn, s: Settings, number: str, email: str, now) -> None:
    email = email.strip().lower()
    if not EMAIL.fullmatch(email.replace("+", "")):
        raise NotAllowed("That email address is not valid")
    if s.test_inbox_only and plain_address(email) != plain_address(s.customer_inbox):
        raise NotAllowed(f"Test mode is on, so the address must belong to {s.customer_inbox}")
    row = conn.execute("UPDATE customers SET contact_email=%s WHERE id="
                       "(SELECT customer_id FROM invoices WHERE invoice_no=%s) RETURNING name",
                       (email, number)).fetchone()
    lifecycle.log(conn, now, "Contact email changed", f"{row['name']} now gets emails at {email}",
                  invoice_no=number, actor="person")


def decide(conn, s: Settings, item_id: int, c: Choice, steps: int) -> None:
    with conn.transaction():
        found = conn.execute("SELECT invoice_no FROM attention_items WHERE id=%s", (item_id,)).fetchone()
        if found is None:
            raise LookupError("This item does not exist")
        number = found["invoice_no"]
        # The agent locks the invoice first too, so the two can never act at the same moment.
        if number:
            conn.execute("SELECT 1 FROM invoices WHERE invoice_no=%s FOR UPDATE", (number,))
        item = conn.execute("SELECT * FROM attention_items WHERE id=%s FOR UPDATE", (item_id,)).fetchone()
        if item["resolved_at"]:
            raise AlreadyHandled("This was already handled")
        if c.action not in CHOICES[item["type"]]:
            raise NotAllowed("That action does not fit this item")
        now = clock.now(conn)
        said = f". Note: {c.note}" if c.note else ""
        note = lambda event, why: lifecycle.log(conn, now, event, why + said, invoice_no=number,
                                                reply_id=item["reply_id"], actor="person")

        if c.new_email:
            if not number or item["type"] not in ("request", "send_failed", "no_reply", "unread_reply"):
                raise NotAllowed("The email address cannot be changed here")
            _change_email(conn, s, number, c.new_email, now)

        if c.action == "close":
            if not c.note:
                raise NotAllowed("Write a short note to close this invoice")
            _finish(conn, item, c, now)
            _cancel_promises(conn, number)
            _clear_items(conn, number, now, "invoice closed")
            conn.execute("UPDATE invoices SET status='closed', close_note=%s, next_action_at=NULL"
                         " WHERE invoice_no=%s", (c.note, number))
            lifecycle.log(conn, now, "Invoice closed", c.note, invoice_no=number, actor="person")
            return
        if c.action == "assign":
            _assign(conn, item, c, now)
            return

        _finish(conn, item, c, now)
        if c.action == "received":
            _pay(conn, number, c, now, "A person confirmed")
        elif c.action == "not_received":
            _cancel_promises(conn, number)
            note("Payment not received", "A person checked, and the money has not arrived")
        elif c.action == "resolved":
            _cancel_promises(conn, number)
            note("Dispute resolved", "A person settled the problem")
        elif c.action == "resume":
            _cancel_promises(conn, number)
            note("Asked to resume", "A person decided to chase again")
        elif c.action == "promise":
            _promise(conn, item, c, now)
        elif c.action == "done":
            note("Request handled", item["reason"])
        elif c.action == "dismiss":
            note("Reply dismissed", "A person said it needs no action")
        if number:
            _restate(conn, number, now, steps)


def _restate(conn, number: str, now, steps: int) -> None:
    before = conn.execute("SELECT status FROM invoices WHERE invoice_no=%s", (number,)).fetchone()["status"]
    after = lifecycle.update_status(conn, number, now, steps)
    if after == before:
        return
    if after == "chasing":
        inv = conn.execute("SELECT round, steps_sent FROM invoices WHERE invoice_no=%s", (number,)).fetchone()
        lifecycle.log(conn, now, "Chasing resumed",
                      f"Next is playbook step {inv['steps_sent'] + 1}"
                      + (f", round {inv['round']}" if inv["round"] > 1 else ""), invoice_no=number)
    else:
        lifecycle.log(conn, now, "Status changed", f"Status is now {lifecycle.IN_WORDS.get(after, after)}", invoice_no=number)


def _promise(conn, item: dict, c: Choice, now) -> None:
    number, left = item["invoice_no"], lifecycle.unpaid(conn, item["invoice_no"])
    amount = c.amount_paise or left
    if c.promised_date is None or c.promised_date < now.date():
        raise NotAllowed("Choose a date that is today or later")
    if not 0 < amount <= left:
        raise NotAllowed(f"The amount must be between Rs 1 and Rs {rupees(left)}")
    conn.execute("UPDATE promises SET status='replaced' WHERE invoice_no=%s AND status='active'", (number,))
    conn.execute("INSERT INTO promises (invoice_no, reply_id, amount_paise, promised_date, unpaid_after_paise)"
                 " VALUES (%s,%s,%s,%s,%s)", (number, item["reply_id"], amount, c.promised_date, left - amount))
    lifecycle.log(conn, now, "Promise recorded", f"A person read the reply: Rs {rupees(amount)} by"
                  f" {long_date(c.promised_date)}", invoice_no=number, reply_id=item["reply_id"], actor="person")


def _assign(conn, item: dict, c: Choice, now) -> None:
    """Tell the agent which invoice a reply is about. It then reads the reply as usual."""
    inv = conn.execute("SELECT * FROM invoices WHERE invoice_no=%s", (c.invoice_no,)).fetchone()
    if inv is None:
        raise NotAllowed("Choose an invoice")
    _finish(conn, item, c, now)
    conn.execute("INSERT INTO reply_invoices VALUES (%s,%s) ON CONFLICT DO NOTHING",
                 (item["reply_id"], inv["invoice_no"]))
    conn.execute("UPDATE replies SET customer_id=%s, matched_by='person', status='new', attempts=0,"
                 " retry_at=NULL WHERE id=%s", (inv["customer_id"], item["reply_id"]))
    lifecycle.log(conn, now, "Reply matched", "A person chose this invoice for the reply",
                  invoice_no=inv["invoice_no"], reply_id=item["reply_id"], actor="person")


def record_payment(conn, number: str, c: Choice, steps: int) -> None:
    """Money that arrived without the customer telling us."""
    with conn.transaction():
        inv = conn.execute("SELECT * FROM invoices WHERE invoice_no=%s FOR UPDATE", (number,)).fetchone()
        if inv is None:
            raise LookupError("This invoice does not exist")
        if inv["status"] in ("paid", "closed"):
            raise NotAllowed(f"This invoice is already {inv['status']}")
        now = clock.now(conn)
        _pay(conn, number, c, now, "A person recorded")
        _restate(conn, number, now, steps)
