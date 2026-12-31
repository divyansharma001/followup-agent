"""The Set up and Settings pages: connect the accounts, then start.

What a person saves here goes into the `settings` table and wins over .env.
Each connection is tried for real before it is saved.
"""

import imaplib
import logging
import smtplib
from contextlib import contextmanager
from datetime import datetime

import httpx
import openai
import psycopg
from pydantic import ValidationError

from app import clock, inbox, intake, mailbox, understand
from app.composio import ComposioError, ComposioGmail, GmailError
from app.config import ROOT, Settings
from app.inbox import plain_address
from app.playbook import Playbook, fill

log = logging.getLogger(__name__)

ONE_START = 4209
ONE_AT_A_TIME = 4210  # a round of the agent, or a start over, never both
OPENROUTER = "https://openrouter.ai/api/v1"


class Problem(ValueError):
    """Something the person can fix. `step` says where: mail, inbox, ai or file."""

    def __init__(self, step: str, message: str):
        super().__init__(message)
        self.step = step


# --- saved settings ---------------------------------------------------------

def current(conn, base: Settings) -> Settings:
    saved = {r["name"]: r["value"] for r in conn.execute("SELECT * FROM settings")}
    return Settings(**base.model_dump() | saved)


def save(conn, **values) -> None:
    with conn.transaction():
        for name, value in values.items():
            conn.execute("INSERT INTO settings (name, value) VALUES (%s, %s)"
                         " ON CONFLICT (name) DO UPDATE SET value=EXCLUDED.value", (name, str(value)))


def started(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM invoices LIMIT 1").fetchone())


def _with(s: Settings, step: str, **values) -> Settings:
    """The settings as they would be, or a clear problem."""
    try:
        return Settings(**s.model_dump() | values)
    except ValidationError as error:
        raise Problem(step, "Enter a full email address, such as name@gmail.com") from error


# --- connections ------------------------------------------------------------

@contextmanager
def _mail_problems(service: str = "Gmail"):
    try:
        yield
    except mailbox.LoginFailed as error:
        raise Problem("mail", f"{error}.") from error
    except (ComposioError, GmailError) as error:
        log.warning("%s", error)
        raise Problem("mail", f"{error}.") from error
    except (OSError, smtplib.SMTPException, imaplib.IMAP4.error, httpx.HTTPError) as error:
        log.warning("Could not reach %s: %s", service, type(error).__name__)
        raise Problem("mail", f"Could not reach {service}. Check your internet connection and try again.") from error


def _two_accounts(s: Settings, step: str) -> None:
    # The agent ignores its own emails, so it would never see these replies.
    if s.agent_email and s.customer_inbox and plain_address(s.agent_email) == plain_address(s.customer_inbox):
        raise Problem(step, "The agent and the test inbox must be two different accounts.")


def connect_with_password(conn, s: Settings, email: str, password: str) -> None:
    new = _with(s, "mail", agent_email=email, agent_password=password, composio_api_key="", composio_account_id="",
                composio_user_id="")
    if not new.mail_is_set:
        raise Problem("mail", "Enter the Gmail address and its app password.")
    _two_accounts(new, "mail")
    with _mail_problems(), mailbox.connect(new) as mail:
        mail.check()
    save(conn, agent_email=new.agent_email, agent_password=new.agent_password,
         composio_api_key="", composio_account_id="", composio_user_id="")


def _composio_key(s: Settings, key: str) -> str:
    """An empty key means the one we already have."""
    key = key.strip() or s.composio_api_key
    if not key:
        raise Problem("mail", "Enter your Composio API key.")
    return key


def composio_accounts(s: Settings, key: str) -> list[dict]:
    with _mail_problems("Composio"), ComposioGmail(_with(s, "mail", composio_api_key=_composio_key(s, key))) as c:
        return c.accounts()


def composio_link(s: Settings, key: str, back_to: str) -> dict:
    with _mail_problems("Composio"), ComposioGmail(_with(s, "mail", composio_api_key=_composio_key(s, key))) as c:
        return c.sign_in_link(back_to)


def composio_finish(conn, s: Settings, key: str, account: str) -> bool:
    """False while the person is still on Google's page."""
    key = _composio_key(s, key)
    with _mail_problems("Composio"), ComposioGmail(_with(s, "mail", composio_api_key=key)) as c:
        found = c.signed_in_as(account)
    if found is None:
        return False
    email, user = found
    _two_accounts(_with(s, "mail", agent_email=email), "mail")
    save(conn, agent_email=email, agent_password="", composio_api_key=key, composio_account_id=account,
         composio_user_id=user)
    return True


def set_inbox(conn, s: Settings, email: str) -> None:
    new = _with(s, "inbox", customer_inbox=email)
    if not intake.EMAIL.fullmatch(new.customer_inbox):  # this also refuses a + in the name
        raise Problem("inbox", "Enter a full email address without a +, such as name@gmail.com.")
    _two_accounts(new, "inbox")
    with conn.transaction():
        save(conn, customer_inbox=new.customer_inbox)
        for c in conn.execute("SELECT id, contact_email FROM customers FOR UPDATE").fetchall():
            if s.customer_inbox and plain_address(c["contact_email"]) == plain_address(s.customer_inbox):
                name, _ = c["contact_email"].split("@")
                tag = name.partition("+")[2]
                own, domain = new.customer_inbox.split("@")
                conn.execute("UPDATE customers SET contact_email=%s WHERE id=%s",
                             (f"{own}+{tag}@{domain}" if tag else new.customer_inbox, c["id"]))


def _try_ai(s: Settings) -> None:
    try:
        understand.try_out(s)
    except understand.Unavailable as error:
        cause = error.__cause__
        code = getattr(cause, "status_code", None)
        why = ("This key was refused. Copy it again." if code in (401, 403)
               else "This AI account has no credit left." if code == 402
               else "This AI account is over its limit. Check its credit, or try again in a minute." if code == 429
               else f"This key cannot use the model {s.llm_model}." if code in (400, 404)
               else "Could not reach the AI. Check your internet connection and try again."
               if isinstance(cause, openai.APIConnectionError)
               else "The AI did not answer correctly. Try again.")
        raise Problem("ai", why) from error


def set_ai(conn, s: Settings, key: str) -> None:
    key = key.strip()
    if not key:
        raise Problem("ai", "Enter your AI key.")
    router = key.startswith("sk-or-")
    values = dict(llm_api_key=key, llm_base_url=OPENROUTER if router else "",
                  llm_model="openai/gpt-4.1-mini" if router else "gpt-4.1-mini")
    _try_ai(_with(s, "ai", **values))
    save(conn, **values)


def set_timing(conn, seconds_per_day: int | None, wait_days: int | None, start_now: bool | None,
               seconds_between_emails: int | None = None) -> None:
    with conn.transaction():
        if seconds_per_day is not None:
            save(conn, seconds_per_day=seconds_per_day)
            if started(conn):
                clock.change(conn, seconds_per_day=seconds_per_day)
        if seconds_between_emails is not None:
            save(conn, seconds_between_emails=seconds_between_emails)
        if wait_days is not None:
            save(conn, wait_after_last_step_days=wait_days)
        if start_now is not None and not started(conn):
            conn.execute("DELETE FROM settings WHERE name='business_start'")
            if start_now:
                save(conn, business_start="")


# --- start and start over ---------------------------------------------------

def start(conn, s: Settings) -> int:
    """Check everything once more, then hand the invoices to the agent."""
    if started(conn):
        raise Problem("file", "The agent has already started.")
    if not s.mail_is_set:
        raise Problem("mail", "Connect the agent's Gmail first.")
    if not s.customer_inbox:
        raise Problem("inbox", "Choose a test inbox first.")
    _two_accounts(s, "inbox")
    if not s.ai_is_set:
        raise Problem("ai", "Add an AI key first.")
    _try_ai(s)
    with _mail_problems(), mailbox.connect(s) as mail:
        mail.check()
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ONE_START,))
            if started(conn):
                raise Problem("file", "The agent has already started.")
            inbox.begin(conn, s, mail)
            try:
                return intake.load(conn, s)
            except intake.BadFile as error:
                raise Problem("file", str(error)) from error


def start_over(conn, wait_seconds: int = 90) -> None:
    """Forget everything that happened. Connections stay."""
    with conn.transaction():
        conn.execute("SELECT set_config('lock_timeout', %s, true)", (f"{wait_seconds}s",))
        try:
            # If the agent is in the middle of sending, let it finish first.
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ONE_AT_A_TIME,))
        except psycopg.errors.LockNotAvailable as error:
            raise Problem("file", "The agent is still busy. Try again in a minute.") from error
        conn.execute("TRUNCATE clock, inbox_position, customers, invoices, sent_emails, replies, reply_invoices,"
                     " reply_actions, promises, payments, attention_items, activity RESTART IDENTITY")


# --- what the page shows ----------------------------------------------------

def show(conn, s: Settings, base: Settings, book: Playbook) -> dict:
    """Never sends a whole key or password back, only the last 4 characters."""
    end = lambda secret: secret[-4:] if len(secret) >= 12 else None
    first_day = s.business_start or datetime.now(clock.INDIA)
    try:
        rows, problem = intake.read_file(ROOT / "invoices.csv", first_day.astimezone(clock.INDIA).date()), None
    except intake.BadFile as error:
        rows, problem = [], str(error)
    running = conn.execute("SELECT * FROM clock").fetchone()
    preview = None
    if rows:
        subject, body = fill(book.steps[0], contact_name=rows[0].contact_name, invoice_no=rows[0].invoice_no,
                             unpaid_paise=rows[0].amount_paise, due_date=rows[0].due_date, has_replied=False)
        preview = {"subject": subject, "body": body}
    return {
        "started": started(conn),
        "mail": {"ready": s.mail_is_set, "email": s.agent_email,
                 "by": "composio" if s.composio_api_key else "password" if s.agent_password else None,
                 "key_end": end(s.composio_api_key)},
        "inbox": {"ready": bool(s.customer_inbox), "email": s.customer_inbox,
                  "example": intake.test_address(rows[0].contact_email, s.customer_inbox)
                  if rows and s.customer_inbox else None},
        "ai": {"ready": s.ai_is_set, "model": s.llm_model, "key_end": end(s.llm_api_key)},
        "file": {"invoices": len(rows), "customers": len({r.customer for r in rows}),
                 "problem": problem},
        "preview": preview,
        "steps": [{"name": step.name, "day": step.day} for step in book.steps],
        "seconds_per_day": running["seconds_per_day"] if running else s.seconds_per_day,
        "seconds_between_emails": s.seconds_between_emails,
        "wait_days": s.wait_after_last_step_days,
        "start_now": s.business_start is None,
        "start_date": base.business_start,
    }
