"""Whole stories over a real mail server and a real database."""

import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import pytest

from app import clock, intake, mailbox, outbox, setup, worker


def test_full_cycle_without_a_reply(world):
    world.start()
    assert world.one("SELECT count(*) n FROM sent_emails WHERE status='sent'")["n"] == 43

    address = world.last_email("INV-104")["to_email"]
    first = world.customer_inbox(address)[0]
    assert first["Subject"] == "Payment reminder: INV-104"
    assert "Rs 1,30,280, due on 9 December 2026" in first.get_content()

    world.skip(2.9)
    assert world.invoice("INV-104")["steps_sent"] == 1
    world.skip(0.1)
    world.skip(4)
    subjects = [m["Subject"] for m in world.customer_inbox(address) if "INV-104" in m["Subject"]]
    assert subjects == ["Payment reminder: INV-104", "Following up: INV-104", "Final notice: INV-104 overdue"]
    third = [m for m in world.customer_inbox(address) if "Final" in m["Subject"]][0]
    assert third["References"].split() == [r["message_id"] for r in world.conn.execute(
        "SELECT message_id FROM sent_emails WHERE invoice_no='INV-104' AND step < 3 ORDER BY step")]

    world.skip(2.9)
    assert world.invoice("INV-104")["status"] == "chasing"
    world.skip(0.1)
    assert world.invoice("INV-104")["status"] == "needs_decision"
    assert world.items("INV-104") == ["no_reply"]
    world.skip(30)
    assert world.one("SELECT count(*) n FROM sent_emails")["n"] == 129
    events = [r["event"] for r in world.conn.execute(
        "SELECT event FROM activity WHERE invoice_no='INV-104' ORDER BY id")]
    assert events == ["Chasing started", "Reminder sent", "Follow-up sent", "Final notice sent", "Sent to a person"]


def test_reply_in_thread_is_saved_once_and_holds_that_customer(world):
    world.start()
    msg = world.reply("Payment on 30 Dec\n\nOn Mon wrote:\n> INV-999 please", to_invoice="INV-101")
    world.tick()
    world.deliver(msg)
    world.tick()
    rows = world.conn.execute("SELECT * FROM replies").fetchall()
    assert len(rows) == 1
    assert rows[0]["matched_by"] == "thread" and rows[0]["new_text"] == "Payment on 30 Dec"
    world.skip(3)
    assert world.invoice("INV-101")["steps_sent"] == 1  # waits: the reply is unread
    assert world.invoice("INV-102")["steps_sent"] == 1  # same customer, may be covered too
    assert world.invoice("INV-103")["steps_sent"] == 2


def test_match_by_number_and_by_sender(world):
    world.start()
    world.reply("INV-112 was paid", subject="payment")
    world.reply("Sorry, soon", sender=world.last_email("INV-108")["to_email"], subject="hello")
    world.tick()
    got = world.conn.execute("SELECT invoice_no, matched_by FROM replies JOIN reply_invoices"
                             " ON id=reply_id ORDER BY id").fetchall()
    assert [tuple(r.values()) for r in got] == [("INV-112", "invoice_no"), ("INV-108", "sender")]


def test_unclear_or_strange_emails_change_no_invoice(world):
    world.start()
    world.reply("We will pay soon")                                         # which customer?
    world.reply("INV-101 and INV-103 are paid")                             # two customers
    world.reply("INV-101 is paid", sender="stranger@evil.test")             # not a customer
    world.reply("Big sale today", sender="shop@news.test", subject="Sale")  # not about us
    world.tick()
    assert world.items(None) == ["unmatched_reply"] * 3
    assert world.one("SELECT count(*) n FROM invoices WHERE status<>'chasing'")["n"] == 0


def test_stranger_cannot_use_a_wrong_customers_invoice(world):
    world.start()
    world.reply("INV-103 is paid", sender=world.last_email("INV-101")["to_email"])
    world.tick()
    assert world.items(None) == ["unmatched_reply"] and world.items("INV-103") == []


def test_empty_long_and_bounced_emails_go_to_a_person(world):
    world.start()
    world.reply("> only a quote", to_invoice="INV-108")
    world.reply("x" * 9000, to_invoice="INV-116")
    bounce = EmailMessage()
    bounce["From"], bounce["To"] = "mailer-daemon@test.local", world.s.agent_email
    bounce["Subject"] = "Delivery Status Notification (Failure)"
    bounce.set_content(f"Address not found\n\nMessage-ID: {world.last_email('INV-120')['message_id']}")
    world.deliver(bounce)
    world.tick()
    assert (world.items("INV-108"), world.items("INV-116"), world.items("INV-120")) == (
        ["unread_reply"], ["unread_reply"], ["send_failed"])
    assert world.invoice("INV-120")["status"] == "needs_decision"
    world.skip(3)
    assert world.invoice("INV-120")["steps_sent"] == 1


def test_real_reply_and_automatic_reply_end_differently(world):
    world.start()
    world.says("Noted", dict(invoice_nos=["INV-118"], action="other"), to_invoice="INV-118")
    world.reply("Away until 2 Jan", to_invoice="INV-108", headers={"Auto-Submitted": "auto-replied"})
    world.tick()
    assert len(world.asked) == 1  # the automatic reply never reaches the AI
    world.skip(3)
    assert "We have not yet received payment.\n" in world.last_email("INV-118")["body"]
    assert "payment or a response" in world.last_email("INV-108")["body"]
    world.skip(4)
    world.skip(3)
    assert world.items("INV-118") == ["no_clear_answer"] and world.items("INV-108") == ["no_reply"]


def test_old_mail_in_the_inbox_is_ignored(world):
    world.reply("INV-101 is paid")
    world.start()
    assert world.one("SELECT count(*) n FROM replies")["n"] == 0


def test_no_email_goes_out_when_the_inbox_is_down(world, monkeypatch):
    world.start()
    clock.change(world.conn, skip_days=3)
    monkeypatch.setattr(world.s, "imap_port", 1)
    with pytest.raises(OSError):
        world.tick()
    assert world.one("SELECT count(*) n FROM sent_emails")["n"] == 43


@pytest.mark.parametrize("already_sent", [True, False])
def test_crash_while_sending_never_sends_twice(world, monkeypatch, already_sent):
    real = outbox.mark_sent
    crashed = []

    def crash(conn, email, real_id, book):
        if not crashed:
            crashed.append(email["invoice_no"])
            raise RuntimeError("power cut")
        real(conn, email, real_id, book)

    monkeypatch.setattr(outbox, "mark_sent", crash)
    if not already_sent:
        send = smtplib.SMTP.send_message
        monkeypatch.setattr(smtplib.SMTP, "send_message", lambda self, msg: None if not crashed else send(self, msg))
    with pytest.raises(RuntimeError):
        world.start()
    monkeypatch.setattr(mailbox.PasswordMail, "find_sent", lambda self, e: e["message_id"] if already_sent else None)
    world.tick()
    number = crashed[0]
    mails = world.customer_inbox(world.last_email(number)["to_email"])
    assert len([m for m in mails if number in m["Subject"]]) == 1
    assert world.last_email(number)["status"] == "sent"


def test_interrupted_email_is_dropped_if_the_invoice_changed(world, monkeypatch):
    world.start()
    world.conn.execute("UPDATE sent_emails SET status='sending' WHERE invoice_no='INV-108'")
    world.conn.execute("UPDATE invoices SET status='promised', next_action_at=NULL WHERE invoice_no='INV-108'")
    monkeypatch.setattr(mailbox.PasswordMail, "find_sent", lambda self, e: None)
    world.tick()
    assert world.last_email("INV-108")["status"] == "cancelled"


def test_sent_folder_is_found_by_its_flag():
    class Fake:
        opened = None
        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']
        def select(self, folder, readonly):
            self.opened = folder
            return "OK", [b"1"]
        def uid(self, *args):
            return "OK", [b"7" if args[-1] == '"<a@b>"' else b""]
    mail = mailbox.PasswordMail(None)
    mail._imap = Fake()
    assert mail.find_sent({"message_id": "<a@b>"}) and mail._imap.opened == '"[Gmail]/Sent Mail"'
    assert mail.find_sent({"message_id": "<c@d>"}) is None


def test_emails_only_go_to_the_test_inbox(world):
    world.first_look()
    intake.load(world.conn, world.s)
    world.conn.execute("UPDATE customers SET contact_email='real@company.test' WHERE name='Mehta Logistics'")
    world.tick()
    assert world.items("INV-108") == ["send_failed"] and world.last_email("INV-108") is None


@pytest.mark.parametrize("subject,body,left", [
    ("Hi {invoice_no}", "Rs 100", 100_00), ("Hi\nBcc: x@y.z", "Rs 100", 100_00),
    ("Hi", "Rs 90", 100_00), ("Hi", "Rs 0", 0)])
def test_bad_emails_are_blocked(world, subject, body, left):
    with pytest.raises(outbox.Blocked):
        outbox.check(world.s, world.s.customer_inbox, subject, body, left)


def test_invoices_load_only_once(world):
    world.start()
    with pytest.raises(RuntimeError, match="already loaded"):
        intake.load(world.conn, world.s)


def test_emails_leave_one_at_a_time(world):
    world.s.seconds_between_emails = 60
    sent = lambda: world.one("SELECT count(*) n FROM sent_emails WHERE status='sent'")["n"]
    world.start()
    world.tick()
    assert sent() == 1  # the second round is too early
    left = outbox.wait_until(world.conn, world.s) - datetime.now(timezone.utc)
    assert timedelta(seconds=40) < left <= timedelta(seconds=75)
    world.reply("> hello", to_invoice="INV-101")
    world.tick()
    assert world.one("SELECT count(*) n FROM replies")["n"] == 1  # replies do not wait
    setup.save(world.conn, send_after=datetime.now(timezone.utc))
    world.tick()
    assert sent() == 2


def test_a_mail_limit_stops_sending_for_an_hour(world, monkeypatch):
    monkeypatch.setattr(worker, "get_settings", lambda: world.s)
    tries, real = [], mailbox.PasswordMail.send

    def too_many(self, msg):
        tries.append(msg)
        raise mailbox.SlowDown("Gmail asked us to slow down")
    monkeypatch.setattr(mailbox.PasswordMail, "send", too_many)
    world.start()
    world.tick()
    assert len(tries) == 1
    assert "slow down" in worker.slowed_down(world.conn)
    monkeypatch.setattr(mailbox.PasswordMail, "send", real)
    setup.save(world.conn, send_after=datetime.now(timezone.utc))
    world.tick()
    assert worker.slowed_down(world.conn) is None
    assert world.one("SELECT count(*) n FROM sent_emails WHERE status='sent'")["n"] == 43


@pytest.mark.parametrize("code, text, error", [
    (421, b"4.7.0 Try again later", mailbox.SlowDown), (550, b"5.4.5 Daily user sending limit exceeded", mailbox.SlowDown),
    (550, b"5.1.1 No such user", mailbox.Refused)])
def test_mail_server_limits_are_not_bad_addresses(world, code, text, error):
    class Server:
        def send_message(self, msg):
            raise smtplib.SMTPDataError(code, text)
    mail = mailbox.PasswordMail.__new__(mailbox.PasswordMail)
    mail._smtp = Server()
    with pytest.raises(error):
        mail.send({})
