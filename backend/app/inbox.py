"""Saves new replies and links each one to a customer and invoice."""

import logging
import re

from app import clock, lifecycle, mailbox
from app.config import Settings
from app.parse_email import Incoming, parse

log = logging.getLogger("inbox")
INVOICE_NO = re.compile(r"\bINV[-\s]?(\d+)\b", re.I)


def plain_address(email: str) -> str:
    """you+anything@gmail.com is the same inbox as you@gmail.com."""
    name, _, domain = email.lower().partition("@")
    return f"{name.split('+')[0]}@{domain}"


def match(conn, mail: Incoming) -> tuple[dict | None, str | None]:
    """Returns (invoice, how it was matched). Thread first, then number, then sender."""
    if mail.linked_ids:
        found = {r["message_id"]: r for r in conn.execute(
            "SELECT s.message_id, i.* FROM sent_emails s JOIN invoices i USING (invoice_no)"
            " WHERE s.message_id = ANY(%s)", (mail.linked_ids,))}
        for mid in mail.linked_ids:
            if mid in found:
                return found[mid], "thread"

    customers = {r["id"] for r in conn.execute("SELECT id, contact_email FROM customers")
                 if plain_address(r["contact_email"]) == plain_address(mail.from_email)}
    exact = {r["id"] for r in conn.execute(
        "SELECT id FROM customers WHERE lower(contact_email)=%s", (mail.from_email,))}
    customers = exact or customers
    if not customers:
        return None, None

    numbers = [f"INV-{n}" for n in INVOICE_NO.findall(f"{mail.subject}\n{mail.new_text}")]
    named = conn.execute(
        "SELECT * FROM invoices WHERE invoice_no = ANY(%s) AND customer_id = ANY(%s)",
        (numbers, list(customers))).fetchall()
    if named and len({r["customer_id"] for r in named}) == 1:
        return min(named, key=lambda r: numbers.index(r["invoice_no"])), "invoice_no"

    if not numbers and len(customers) == 1:
        still_open = conn.execute(
            "SELECT * FROM invoices WHERE customer_id=%s AND status NOT IN ('paid','closed')",
            (next(iter(customers)),)).fetchall()
        if len(still_open) == 1:
            return still_open[0], "sender"
    return None, None


def is_ours_to_read(conn, mail: Incoming) -> bool:
    """Ignore newsletters, security alerts and other mail that is not about invoices."""
    if INVOICE_NO.search(f"{mail.subject}\n{mail.new_text}"):
        return True
    return any(plain_address(r["contact_email"]) == plain_address(mail.from_email)
               for r in conn.execute("SELECT contact_email FROM customers"))


def save(conn, s: Settings, mail: Incoming, total_steps: int) -> str:
    """Store one email. Call inside a transaction. Returns what happened to it."""
    if plain_address(mail.from_email) == plain_address(s.agent_email):
        return "own email"
    if conn.execute("SELECT 1 FROM replies WHERE message_id=%s", (mail.message_id,)).fetchone():
        return "seen before"
    invoice, how = match(conn, mail)
    if invoice is None and (mail.bounced or not is_ours_to_read(conn, mail)):
        log.info("Ignored an email that is not about an invoice")
        return "ignored"

    now = clock.now(conn)
    problem = None
    if invoice is None:
        problem = ("unmatched_reply", "Could not tell which customer and invoice this is about")
    elif mail.bounced:
        problem = ("send_failed", "Our email could not be delivered. Check the address")
    elif not mail.new_text:
        problem = ("unread_reply", "The reply has no text. Check the original email")
    elif len(mail.new_text) > s.max_reply_chars:
        problem = ("unread_reply", "The reply is too long for the agent to read safely")

    number = invoice["invoice_no"] if invoice else None
    reply_id = conn.execute(
        "INSERT INTO replies (message_id, in_reply_to, customer_id, from_email, subject, body,"
        " new_text, attachments, automatic, status, matched_by, business_at)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (mail.message_id, mail.in_reply_to, invoice["customer_id"] if invoice else None,
         mail.from_email, mail.subject, mail.body, mail.new_text, mail.attachments,
         mail.automatic, "failed" if problem else "new", how, now)).fetchone()["id"]
    if invoice:
        conn.execute("INSERT INTO reply_invoices (reply_id, invoice_no) VALUES (%s, %s)",
                     (reply_id, number))
    by = {"thread": "the email thread", "invoice_no": "the invoice number",
          "sender": "the sender"}.get(how)
    lifecycle.log(conn, now, "Delivery failed" if mail.bounced else "Reply received",
                  f"Matched by {by}" if by else "No match found",
                  invoice_no=number, reply_id=reply_id)
    if problem and not (invoice and invoice["status"] in ("paid", "closed")):
        lifecycle.hand_over(conn, *problem, now, total_steps, invoice_no=number, reply_id=reply_id)
    return "handed over" if problem else "saved"


def begin(conn, s: Settings, mail: mailbox.Mail) -> None:
    """First time in this account. Mail that is already here is not about our emails."""
    conn.execute("INSERT INTO inbox_position (account, uid_validity, last_uid) VALUES (%s, %s, %s)"
                 " ON CONFLICT (id) DO UPDATE SET account=EXCLUDED.account,"
                 " uid_validity=EXCLUDED.uid_validity, last_uid=EXCLUDED.last_uid", (s.agent_email, *mail.start()))


def read(conn, s: Settings, mail: mailbox.Mail, total_steps: int) -> int:
    """Read everything new. Returns how many replies were stored."""
    place = conn.execute("SELECT * FROM inbox_position WHERE account=%s", (s.agent_email,)).fetchone()
    if place is None:
        begin(conn, s, mail)
        return 0
    stored = 0
    for position, raw in mail.new_messages((place["uid_validity"], place["last_uid"])):
        with conn.transaction():
            if raw is not None:
                stored += save(conn, s, parse(raw), total_steps) in ("saved", "handed over")
            conn.execute("UPDATE inbox_position SET uid_validity=%s, last_uid=%s", position)
    return stored
