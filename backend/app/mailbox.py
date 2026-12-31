"""One mail account, reached in one of two ways: Gmail app password, or Composio.

Both offer the same four actions, so the rest of the app does not care which is used:
start, new_messages, find_sent and send.
"""

import imaplib
import re
import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from email.message import EmailMessage
from typing import Protocol

from app.config import Settings

TIMEOUT = 30
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
Position = tuple[int, int]


class LoginFailed(RuntimeError):
    """The mail account refused us."""


class Refused(RuntimeError):
    """This one email can never be delivered."""


class SlowDown(RuntimeError):
    """We sent too much. Every new try makes it worse, so wait."""


class Mail(Protocol):
    def check(self) -> None:
        """Prove that reading and sending are allowed. Raises LoginFailed."""

    def start(self) -> Position:
        """Where the inbox ends right now."""

    def new_messages(self, after: Position) -> Iterator[tuple[Position, bytes | None]]:
        """Emails after `after`, oldest first. Does not mark them as read."""

    def find_sent(self, email: dict) -> str | None:
        """The ID of this email if it already left, or None."""

    def send(self, msg: EmailMessage) -> str:
        """Send it. Returns the ID it really went out with."""


@contextmanager
def connect(s: Settings) -> Iterator[Mail]:
    if s.composio_api_key:
        from app.composio import ComposioGmail
        with ComposioGmail(s) as mail:
            yield mail
        return
    mail = PasswordMail(s)
    try:
        yield mail
    finally:
        mail.close()


def _ok(answer):
    kind, data = answer
    if kind != "OK":
        raise imaplib.IMAP4.error(f"Mail server said {kind}: {data!r}")
    return data


class PasswordMail:
    """IMAP to read and SMTP to send. Each opens only when needed."""

    def __init__(self, s: Settings):
        self.s, self._imap, self._smtp = s, None, None

    @property
    def imap(self) -> imaplib.IMAP4:
        if self._imap is None:
            s = self.s
            client = (imaplib.IMAP4_SSL(s.imap_host, s.imap_port, timeout=TIMEOUT,
                                        ssl_context=ssl.create_default_context())
                      if s.mail_security == "ssl" else imaplib.IMAP4(s.imap_host, s.imap_port, timeout=TIMEOUT))
            self._imap = client
            try:
                client.login(s.agent_email, s.agent_password)
            except imaplib.IMAP4.error as error:
                raise LoginFailed("Check the email address and app password") from error
        return self._imap

    @property
    def smtp(self) -> smtplib.SMTP:
        if self._smtp is None:
            s = self.s
            if s.mail_security == "ssl":
                self._smtp = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=TIMEOUT,
                                              context=ssl.create_default_context())
                try:
                    self._smtp.login(s.agent_email, s.agent_password)
                except smtplib.SMTPAuthenticationError as error:
                    raise LoginFailed("Check the email address and app password") from error
            else:
                self._smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=TIMEOUT)
        return self._smtp

    def close(self) -> None:
        for client, leave in ((self._imap, "logout"), (self._smtp, "quit")):
            try:
                if client is not None:
                    getattr(client, leave)()
            except (OSError, imaplib.IMAP4.error, smtplib.SMTPException):
                pass

    def check(self) -> None:
        self.imap, self.smtp

    def _open_inbox(self) -> int:
        _ok(self.imap.select("INBOX", readonly=True))
        return int(self.imap.response("UIDVALIDITY")[1][0])

    def _numbers(self, *search: str) -> list[int]:
        return sorted(int(n) for n in (_ok(self.imap.uid("SEARCH", None, *search))[0] or b"").split())

    def start(self) -> Position:
        validity = self._open_inbox()
        return validity, max(self._numbers("ALL"), default=0)

    def new_messages(self, after: Position) -> Iterator[tuple[Position, bytes | None]]:
        validity = self._open_inbox()
        last, search = after[1], f"UID {after[1] + 1}:*"
        if after[0] != validity:
            # The numbers mean nothing now. Read the last 30 days. Saved replies are skipped later.
            since = date.today() - timedelta(days=30)
            last, search = 0, f"SINCE {since.day}-{MONTHS[since.month - 1]}-{since.year}"
        for uid in self._numbers(search):
            if uid <= last:  # "5:*" also returns the newest message when it is older than 5
                continue
            data = _ok(self.imap.uid("FETCH", str(uid), "(BODY.PEEK[])"))
            yield (validity, uid), next((part[1] for part in data if isinstance(part, tuple)), None)

    def find_sent(self, email: dict) -> str | None:
        for line in _ok(self.imap.list()):
            text = line.decode() if isinstance(line, bytes) else ""
            if r"\sent" in text.lower().split(")")[0]:
                folder = re.search(r'("(?:[^"\\]|\\.)*"|\S+)$', text)[1]
                _ok(self.imap.select(folder, readonly=True))
                if self._numbers("HEADER", "Message-ID", f'"{email["message_id"]}"'):
                    return email["message_id"]
        return None

    def send(self, msg: EmailMessage) -> str:
        try:
            self.smtp.send_message(msg)
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as error:
            codes = ([c for c, _ in error.recipients.values()]
                     if isinstance(error, smtplib.SMTPRecipientsRefused) else [error.smtp_code])
            # 4xx means "try later". 5.4.5 is Gmail's daily limit.
            if any(c < 500 for c in codes) or "5.4.5" in str(error):
                raise SlowDown("The mail server asked us to slow down") from error
            raise Refused("The mail server refused this email") from error
        return str(msg["Message-ID"])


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
