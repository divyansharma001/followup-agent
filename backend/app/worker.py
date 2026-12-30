"""The agent's loop: read replies, act on them, check promises, send what is due."""

import logging
import time

from app import act, db, inbox, intake, outbox, playbook, understand
from app.config import Settings, get_settings

log = logging.getLogger("worker")
ONLY_ONE_WORKER = 4207


def run_once(conn, s: Settings, book: playbook.Playbook, reader: act.Reader) -> None:
    """If the inbox cannot be read, this stops here and no email goes out."""
    replies = inbox.read(conn, s, len(book.steps))
    act.handle_replies(conn, reader, len(book.steps))
    act.check_promises(conn, len(book.steps))
    sent = outbox.send_due(conn, s, book)
    if replies or sent:
        log.info("Replies saved: %s. Emails sent: %s", replies, sent)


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
                    inbox.read(conn, s, len(book.steps))
                    log.info("Loaded %s invoices", intake.load(conn, s))
                while True:
                    run_once(conn, s, book, understand.ask)
                    time.sleep(s.poll_seconds)
        except intake.BadFile:
            raise
        except Exception:
            log.exception("This round failed. Trying again in %s seconds", s.poll_seconds)
            time.sleep(s.poll_seconds)


if __name__ == "__main__":
    main()
