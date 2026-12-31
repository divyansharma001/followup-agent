"""The agent's loop: read replies, act on them, check promises, send what is due."""

import imaplib
import logging
import smtplib
import time

import httpx

from app import act, db, inbox, mailbox, outbox, playbook, setup, understand
from app.composio import ComposioError, GmailError
from app.config import Settings, get_settings

log = logging.getLogger("worker")
ONLY_ONE_WORKER = 4207


def run_once(conn, s: Settings, book: playbook.Playbook, reader: act.Reader) -> None:
    """If the inbox cannot be read, this stops here and no email goes out."""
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
                    report()
                    time.sleep(wait if started else 1)
        except Exception as error:
            log.exception("This round failed. Trying again in %s seconds", wait)
            report(explain(error))
            time.sleep(wait)


if __name__ == "__main__":
    main()
