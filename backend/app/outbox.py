"""Sends the playbook emails that are due, each one once."""

import logging
import smtplib
from datetime import timedelta
from email.utils import make_msgid

from app import clock, lifecycle, mailbox
from app.config import Settings
from app.inbox import plain_address
from app.playbook import PLACEHOLDER, Playbook, fill, rupees

log = logging.getLogger("outbox")


class Blocked(RuntimeError):
    """A guardrail stopped this email."""


def check(s: Settings, to: str, subject: str, body: str, unpaid_paise: int) -> None:
    """The last look before an email leaves."""
    if s.test_inbox_only and plain_address(to) != plain_address(s.customer_inbox):
        raise Blocked(f"{to} is not the test inbox")
    if PLACEHOLDER.search(subject + body):
        raise Blocked("the email has an unfilled placeholder")
    if "\n" in subject or "\r" in subject:
        raise Blocked("the subject has a line break")
    if unpaid_paise <= 0 or rupees(unpaid_paise) not in body:
        raise Blocked("the email does not show the unpaid amount")


def has_replied(conn, inv: dict) -> bool:
    """Has a real person answered since this round began?"""
    return bool(conn.execute(
        "SELECT 1 FROM replies r JOIN reply_invoices ri ON ri.reply_id = r.id"
        " WHERE ri.invoice_no=%(no)s AND NOT r.automatic AND r.business_at >= COALESCE("
        " (SELECT min(business_at) FROM sent_emails WHERE invoice_no=%(no)s AND round=%(round)s),"
        " 'infinity') LIMIT 1", {"no": inv["invoice_no"], "round": inv["round"]}).fetchone())


def prepare_next(conn, s: Settings, book: Playbook) -> dict | None | bool:
    """Take one due invoice and save its email as "sending".

    Returns the email, True if the invoice was handled without one, None if nothing is due.
    """
    with conn.transaction():
        now = clock.now(conn)
        inv = conn.execute(
            "SELECT i.*, c.contact_name, c.contact_email FROM invoices i"
            " JOIN customers c ON c.id = i.customer_id"
            " WHERE i.status='chasing' AND i.next_action_at <= %s"
            # A reply that is waiting to be read may be a promise. Do not talk over it.
            " AND NOT EXISTS (SELECT 1 FROM replies r WHERE r.customer_id=i.customer_id"
            "                 AND r.status='new')"
            " AND NOT EXISTS (SELECT 1 FROM sent_emails e WHERE e.invoice_no=i.invoice_no"
            "                 AND e.status='sending')"
            " ORDER BY i.next_action_at, i.invoice_no LIMIT 1 FOR UPDATE OF i SKIP LOCKED",
            (now,)).fetchone()
        if inv is None:
            return None
        number, sent, total = inv["invoice_no"], inv["steps_sent"], len(book.steps)
        replied = has_replied(conn, inv)
        if sent >= total:
            kind, why = (("no_clear_answer", "The customer replied, but gave no clear answer")
                         if replied else ("no_reply", "The customer did not reply"))
            lifecycle.hand_over(conn, kind, f"All {total} emails were sent. {why}", now, total,
                                invoice_no=number)
            return True

        step = book.steps[sent]
        left = lifecycle.unpaid(conn, number)
        subject, body = fill(step, contact_name=inv["contact_name"], invoice_no=number,
                             unpaid_paise=left, due_date=inv["due_date"], has_replied=replied)
        try:
            check(s, inv["contact_email"], subject, body, left)
        except Blocked as why:
            lifecycle.hand_over(conn, "send_failed", f"Email was not sent: {why}", now, total,
                                invoice_no=number)
            return True
        email = conn.execute(
            "INSERT INTO sent_emails (invoice_no, round, step, message_id, to_email, subject,"
            " body, status, business_at) VALUES (%s,%s,%s,%s,%s,%s,%s,'sending',%s) RETURNING *",
            (number, inv["round"], step.step, make_msgid(domain=s.agent_email.split("@")[1]),
             inv["contact_email"], subject, body, now)).fetchone()
        gap = (book.steps[sent + 1].day - step.day if sent + 1 < total
               else s.wait_after_last_step_days)
        conn.execute("UPDATE invoices SET steps_sent=steps_sent+1, next_action_at=%s"
                     " WHERE invoice_no=%s", (now + timedelta(days=gap), number))
        return email


def mark_sent(conn, email: dict, book: Playbook) -> None:
    step = book.steps[email["step"] - 1]
    with conn.transaction():
        conn.execute("UPDATE sent_emails SET status='sent' WHERE id=%s", (email["id"],))
        extra = f", round {email['round']}" if email["round"] > 1 else ""
        lifecycle.log(conn, email["business_at"], f"{step.name} sent",
                      f"Playbook step {step.step}, day {step.day}{extra}",
                      invoice_no=email["invoice_no"])


def deliver(conn, s: Settings, book: Playbook, client: smtplib.SMTP, email: dict) -> bool:
    earlier = [r["message_id"] for r in conn.execute(
        "SELECT message_id FROM sent_emails WHERE invoice_no=%s AND status='sent' ORDER BY id",
        (email["invoice_no"],))]
    msg = mailbox.build(s, to=email["to_email"], subject=email["subject"], body=email["body"],
                        message_id=email["message_id"], earlier=earlier)
    try:
        client.send_message(msg)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as error:
        codes = ([c for c, _ in error.recipients.values()]
                 if isinstance(error, smtplib.SMTPRecipientsRefused) else [error.smtp_code])
        if any(c < 500 for c in codes):
            raise  # "try later": the email stays as "sending" and is tried again
        with conn.transaction():
            conn.execute("UPDATE sent_emails SET status='failed' WHERE id=%s", (email["id"],))
            lifecycle.hand_over(conn, "send_failed", "The mail server refused this email",
                                clock.now(conn), len(book.steps), invoice_no=email["invoice_no"])
        return False
    mark_sent(conn, email, book)
    return True


def finish_interrupted(conn, s: Settings, book: Playbook) -> list[dict]:
    """Emails left as "sending" by a crash. Returns those that still need to go out."""
    stuck = conn.execute("SELECT * FROM sent_emails WHERE status='sending' ORDER BY id").fetchall()
    if not stuck:
        return []
    again = []
    with mailbox.imap(s) as client:
        for email in stuck:
            if mailbox.was_sent(client, email["message_id"]):
                mark_sent(conn, email, book)
                continue
            inv = conn.execute(
                "SELECT i.status, EXISTS (SELECT 1 FROM replies r WHERE r.status='new'"
                " AND r.customer_id=i.customer_id) AS unread FROM invoices i WHERE invoice_no=%s",
                (email["invoice_no"],)).fetchone()
            if inv["status"] != "chasing":
                conn.execute("UPDATE sent_emails SET status='cancelled' WHERE id=%s",
                             (email["id"],))
            elif not inv["unread"]:
                again.append(email)
    return again


def send_due(conn, s: Settings, book: Playbook) -> int:
    count = 0
    waiting = finish_interrupted(conn, s, book)
    due = conn.execute("SELECT 1 FROM invoices WHERE next_action_at <= %s LIMIT 1",
                       (clock.now(conn),)).fetchone()
    if not waiting and not due:
        return 0
    with mailbox.smtp(s) as client:
        for email in waiting:
            count += deliver(conn, s, book, client, email)
        for _ in range(s.max_emails_per_round):
            email = prepare_next(conn, s, book)
            if email is None:
                break
            if email is not True:
                count += deliver(conn, s, book, client, email)
    return count
