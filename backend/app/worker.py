"""The agent's loop: read replies, act on them, check promises, send what is due."""

import imaplib
import logging
import smtplib
import time

import httpx

from app import act, db, inbox, intake, mailbox, outbox, playbook, understand
from app.composio import GmailError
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


def report(problem: str | None = None) -> None:
    """Tell the workspace the agent is alive, and what is wrong if something is."""
    try:
        with db.connect() as conn:
            conn.execute("INSERT INTO agent_health (seen_at, problem) VALUES (now(), %s)"
                         " ON CONFLICT (id) DO UPDATE SET seen_at=now(), problem=EXCLUDED.problem", (problem,))
    except Exception:
        log.exception("Could not report health")


def explain(error: Exception) -> str:
    """A plain sentence. Never the raw error, which may hold private details."""
    if isinstance(error, mailbox.LoginFailed):
        return f"The agent cannot use its mail account. {error}"
    if isinstance(error, (OSError, smtplib.SMTPException, imaplib.IMAP4.error, httpx.HTTPError, GmailError)):
        return "The agent cannot reach the mail server. No emails are going out"
    return "The agent hit an unexpected error. See the worker log"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    s, book = get_settings(), playbook.load()
    understand.AISettings()  # stop now if the AI key is missing
    while True:
        try:
            with db.connect() as conn:
                conn.execute("SELECT pg_advisory_lock(%s)", (ONLY_ONE_WORKER,))
                db.create_tables(conn)
                if not conn.execute("SELECT 1 FROM invoices LIMIT 1").fetchone():
                    # Log in first, so business time does not run while mail is broken.
                    with mailbox.connect(s) as mail:
                        inbox.read(conn, s, mail, len(book.steps))
                    log.info("Loaded %s invoices", intake.load(conn, s))
                while True:
                    run_once(conn, s, book, understand.ask)
                    report()
                    time.sleep(s.poll_seconds)
        except intake.BadFile:
            raise
        except Exception as error:
            log.exception("This round failed. Trying again in %s seconds", s.poll_seconds)
            report(explain(error))
            time.sleep(s.poll_seconds)


if __name__ == "__main__":
    main()
