"""Talks to the mail server: SMTP to send, IMAP to read."""

import imaplib
import re
import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from email.message import EmailMessage

from app.config import Settings

TIMEOUT = 30


@contextmanager
def smtp(s: Settings) -> Iterator[smtplib.SMTP]:
    if s.mail_security == "ssl":
        client = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=TIMEOUT,
                                  context=ssl.create_default_context())
    else:
        client = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=TIMEOUT)
    with client:
        if s.mail_security == "ssl":
            client.login(s.agent_email, s.agent_password)
        yield client


@contextmanager
def imap(s: Settings) -> Iterator[imaplib.IMAP4]:
    if s.mail_security == "ssl":
        client = imaplib.IMAP4_SSL(s.imap_host, s.imap_port, timeout=TIMEOUT,
                                   ssl_context=ssl.create_default_context())
    else:
        client = imaplib.IMAP4(s.imap_host, s.imap_port, timeout=TIMEOUT)
    try:
        client.login(s.agent_email, s.agent_password)
        yield client
    finally:
        try:
            client.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


def _ok(answer):
    kind, data = answer
    if kind != "OK":
        raise imaplib.IMAP4.error(f"Mail server said {kind}: {data!r}")
    return data


def open_inbox(client: imaplib.IMAP4) -> tuple[int, int]:
    """Returns (uid_validity, the newest message number)."""
    _ok(client.select("INBOX", readonly=True))
    validity = int(client.response("UIDVALIDITY")[1][0])
    uids = _ok(client.uid("SEARCH", None, "ALL"))[0]
    return validity, max((int(u) for u in (uids or b"").split()), default=0)


def new_messages(client: imaplib.IMAP4, after: int) -> Iterator[tuple[int, bytes]]:
    """Messages after number `after`, oldest first. Does not mark them as read."""
    found = _ok(client.uid("SEARCH", None, f"UID {after + 1}:*"))[0]
    # "5:*" also returns the newest message when it is older than 5.
    for uid in sorted(int(u) for u in (found or b"").split()):
        if uid <= after:
            continue
        data = _ok(client.uid("FETCH", str(uid), "(BODY.PEEK[])"))
        raw = next((part[1] for part in data if isinstance(part, tuple)), None)
        if raw is not None:
            yield uid, raw


def was_sent(client: imaplib.IMAP4, message_id: str) -> bool:
    """Is this email in the Sent folder?"""
    for line in _ok(client.list()):
        text = line.decode() if isinstance(line, bytes) else ""
        if r"\sent" in text.lower().split(")")[0]:
            folder = re.search(r'("(?:[^"\\]|\\.)*"|\S+)$', text)[1]
            _ok(client.select(folder, readonly=True))
            return bool(_ok(client.uid("SEARCH", None, "HEADER", "Message-ID",
                                       f'"{message_id}"'))[0])
    return False


def build(s: Settings, *, to: str, subject: str, body: str, message_id: str,
          earlier: list[str]) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = f"Accounts Receivable <{s.agent_email}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    if earlier:
        msg["In-Reply-To"] = earlier[-1]
        msg["References"] = " ".join(earlier)
    msg.set_content(body)
    return msg
