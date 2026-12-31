"""The agent's loop: read replies, act on them, check promises, send what is due."""

import imaplib
import logging
import smtplib
import time
from datetime import datetime, timedelta, timezone

import httpx

from app import act, clock, db, inbox, mailbox, outbox, playbook, setup, understand
from app.composio import ComposioError, GmailError
from app.config import Settings, get_settings

log = logging.getLogger("worker")
ONLY_ONE_WORKER = 4207


last_look = float("-inf")  # when we last read the inbox, in seconds since the computer started


def look_now(conn, s: Settings) -> bool:
    """With Composio each look costs a call. So once a minute, and always just before an email leaves."""
    return (not s.composio_api_key or time.monotonic() - last_look >= s.composio_check_seconds
            or outbox.is_due(conn, s))


def run_once(conn, s: Settings, book: playbook.Playbook, reader: act.Reader) -> None:
    """If the inbox cannot be read, this stops here and no email goes out."""
    global last_look
    if not look_now(conn, s):
        # What does not need the mail account still happens at once.
        act.handle_replies(conn, reader, len(book.steps))
        act.check_promises(conn, len(book.steps))
        return
    last_look = time.monotonic()
    with mailbox.connect(s) as mail:
        _round(conn, s, book, reader, mail)


def _round(conn, s: Settings, book: playbook.Playbook, reader: act.Reader, mail: mailbox.Mail) -> None:
    replies = inbox.read(conn, s, mail, len(book.steps))
    act.handle_replies(conn, reader, len(book.steps))
    act.check_promises(conn, len(book.steps))
    sent = outbox.send_due(conn, s, mail, book)
    if replies or sent:
        log.info("Replies saved: %s. Emails sent: %s", replies, sent)


def take_turn(conn, book: playbook.Playbook) -> bool:
    """One round, if a person has pressed Start. "Start over" waits until it is finished."""
    conn.execute("SELECT pg_advisory_lock(%s)", (setup.ONE_AT_A_TIME,))
    try:
        if not setup.started(conn):
            return False
        # Read again each round, so a change in the workspace works at once.
        s = setup.current(conn, get_settings())
        run_once(conn, s, book, lambda c: understand.ask(c, s))
        return True
    finally:
        if not conn.closed:
            conn.execute("SELECT pg_advisory_unlock(%s)", (setup.ONE_AT_A_TIME,))


def slowed_down(conn) -> str | None:
    """Tell the person when Gmail made us wait. The normal pause between emails is not news."""
    s = get_settings()
    until = outbox.wait_until(conn, s)
    normal = timedelta(seconds=setup.current(conn, s).seconds_between_emails * 1.25)
    if until is None or until - datetime.now(timezone.utc) <= normal:
        return None
    return f"The mail service asked us to slow down. Emails start again at {until.astimezone(clock.INDIA):%H:%M} India time"


def report(problem: str | None = None) -> None:
    """Tell the workspace the agent is alive, and what is wrong if something is."""
    try:
        with db.connect() as conn:
            conn.execute("INSERT INTO agent_health (seen_at, problem) VALUES (now(), %s)"
                         " ON CONFLICT (id) DO UPDATE SET seen_at=now(), problem=EXCLUDED.problem", (problem,))
    except Exception:
        log.exception("Could not report health")


def explain(error: Exception) -> str:
    """A plain sentence. Never an unknown raw error, which may hold private details."""
    if isinstance(error, ComposioError) and error.status in (402, 429):
        return f"The Composio limit is reached, so no emails are sent or read. {error}"
    if isinstance(error, (mailbox.LoginFailed, ComposioError)):
        return f"The agent cannot use its mail account. {error}"
    if isinstance(error, (OSError, smtplib.SMTPException, imaplib.IMAP4.error, httpx.HTTPError, GmailError)):
        return "The agent cannot reach the mail server. No emails are going out"
    return "The agent hit an unexpected error. See the worker log"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    book, wait = playbook.load(), get_settings().poll_seconds
    while True:
        try:
            with db.connect() as conn:
                conn.execute("SELECT pg_advisory_lock(%s)", (ONLY_ONE_WORKER,))
                db.create_tables(conn)
                while True:
                    started = take_turn(conn, book)
                    report(slowed_down(conn))
                    time.sleep(wait if started else 1)
        except Exception as error:
            # Failed calls to Composio may count too.
            pause = get_settings().composio_check_seconds if isinstance(error, ComposioError) else wait
            log.exception("This round failed. Trying again in %s seconds", pause)
            report(explain(error))
            time.sleep(pause)


if __name__ == "__main__":
    main()
