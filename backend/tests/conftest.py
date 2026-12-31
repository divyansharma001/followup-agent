import imaplib
import smtplib
import time
import uuid
from email import message_from_bytes, policy
from email.message import EmailMessage

import pytest

from app import clock, db, inbox, intake, mailbox, playbook, worker
from app.config import Settings
from app.understand import Finding, Reading, Unavailable


class World:
    """The whole agent, plus a customer who can read and answer emails."""

    def __init__(self, conn):
        run = uuid.uuid4().hex[:8]
        self.conn = conn
        self.s = Settings(agent_email=f"agent{run}@test.local", customer_inbox=f"buyer{run}@test.local",
                          business_start="2026-12-21T09:00:00+05:30", seconds_between_emails=0,
                          composio_check_seconds=0)
        self.book = playbook.load()
        self.answers = {}  # reply text -> what the pretend AI says
        self.asked = []

    def first_look(self):
        """Remember where the inbox ends, as the worker does before it loads invoices."""
        with mailbox.connect(self.s) as mail:
            inbox.read(self.conn, self.s, mail, 3)

    def start(self):
        self.first_look()
        intake.load(self.conn, self.s)
        clock.change(self.conn, paused=True)
        self.tick()

    def ai(self, context):
        self.asked.append(context)
        if context.text not in self.answers:
            raise Unavailable("no answer")
        return self.answers[context.text]

    def says(self, text, *findings, unsure=False, automatic=False, **reply):
        """The customer sends `text`, and the AI reads it as `findings`."""
        self.answers[text] = Reading(unsure=unsure, automatic=automatic, findings=[
            Finding(**dict(quote=text, amount_rupees=None, promised_date=None, reason="because") | f)
            for f in findings])
        self.reply(text, **reply)
        self.tick()

    def tick(self):
        worker.run_once(self.conn, self.s, self.book, self.ai)

    def skip(self, days):
        clock.change(self.conn, skip_days=days)
        self.tick()

    def one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()

    def invoice(self, no):
        return self.one("SELECT * FROM invoices WHERE invoice_no=%s", no)

    def last_email(self, no):
        return self.one("SELECT * FROM sent_emails WHERE invoice_no=%s ORDER BY id DESC LIMIT 1", no)

    def items(self, no):
        return [r["type"] for r in self.conn.execute(
            "SELECT type FROM attention_items WHERE invoice_no IS NOT DISTINCT FROM %s ORDER BY id", (no,))]

    def customer_inbox(self, address):
        client = imaplib.IMAP4(self.s.imap_host, self.s.imap_port)
        client.login(address, "x")
        client.select("INBOX")
        found = client.search(None, "ALL")[1][0].split()
        mails = [message_from_bytes(client.fetch(n, "(RFC822)")[1][0][1], policy=policy.default)
                 for n in found]
        client.logout()
        return mails

    def reply(self, text, *, to_invoice=None, sender=None, subject="Re: hello", headers=None):
        msg = EmailMessage()
        msg["From"] = sender or self.s.customer_inbox
        msg["To"] = self.s.agent_email
        msg["Subject"] = subject
        msg["Message-ID"] = f"<{uuid.uuid4().hex}@customer.test>"
        if to_invoice:
            msg["In-Reply-To"] = self.last_email(to_invoice)["message_id"]
        for k, v in (headers or {}).items():
            msg[k] = v
        msg.set_content(text)
        self.deliver(msg)
        return msg

    def deliver(self, msg):
        with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port) as client:
            client.send_message(msg)


@pytest.fixture
def conn():
    for _ in range(30):
        try:
            c = db.connect()
            break
        except Exception:
            time.sleep(1)
    assert c.info.dbname.endswith("_test"), "tests must never touch the real database"
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    db.create_tables(c)
    yield c
    c.close()


@pytest.fixture(scope="session", autouse=True)
def mail_server_ready():
    s = Settings()
    for _ in range(60):
        try:
            smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=2).quit()
            imaplib.IMAP4(s.imap_host, s.imap_port, timeout=2).logout()
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError("test mail server did not start")


@pytest.fixture
def world(conn):
    return World(conn)
