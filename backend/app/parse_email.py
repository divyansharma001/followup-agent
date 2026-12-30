"""Turns a raw email into clean fields. No database and no decisions here."""

import hashlib
import re
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.utils import parseaddr
from html.parser import HTMLParser

MESSAGE_ID = re.compile(r"<[^<>\s]+>")
WROTE = re.compile(r"^[ \t]*On\b[^\n]{0,300}(?:\n[^\n]{0,200})?\bwrote:[ \t]*$", re.M)
OUTLOOK = re.compile(
    r"^[ \t]*(?:-{2,}\s*Original Message\s*-{2,}"
    r"|_{10,}\s*\n\s*From:"
    r"|From:[^\n]+\n[ \t]*(?:Sent|Date):[^\n]+\n)", re.M | re.I)
AUTO_SUBJECT = re.compile(r"^\s*(automatic reply|auto(matic)?[- ]?(reply|response)|out of office)", re.I)


@dataclass(frozen=True)
class Incoming:
    message_id: str
    in_reply_to: str | None
    linked_ids: list[str]     # every email this one points back to
    from_email: str
    subject: str
    body: str
    new_text: str
    attachments: list[str]
    automatic: bool
    bounced: bool


class _Html(HTMLParser):
    """Keeps readable text and leaves out quoted older emails."""

    BREAKS = {"br", "p", "div", "tr", "li"}
    EMPTY = {"br", "img", "hr", "meta", "link", "input", "wbr", "col"}

    def __init__(self, keep_quotes: bool):
        super().__init__()
        self.keep_quotes, self.out, self.stack = keep_quotes, [], []

    def handle_starttag(self, tag, attrs):
        if tag in self.BREAKS:
            self.out.append("\n")
        if tag in self.EMPTY:
            return
        classes = (dict(attrs).get("class") or "").split()
        quoted = tag == "blockquote" or "gmail_quote" in classes
        self.stack.append((tag, tag in {"style", "script", "head"}
                           or (quoted and not self.keep_quotes)))

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.stack):
            while self.stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        if not any(hidden for _, hidden in self.stack):
            self.out.append(data)


def html_text(html: str, keep_quotes: bool = False) -> str:
    parser = _Html(keep_quotes)
    parser.feed(html)
    parser.close()
    return tidy("".join(parser.out))


def tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    # Postgres cannot store NUL, and other control characters are never real text.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def without_quotes(text: str) -> str:
    """Remove the older emails below or around the customer's own words."""
    cut = OUTLOOK.search(text)
    if cut:
        text = text[:cut.start()]
    text = WROTE.sub("", text)
    return tidy("\n".join(l for l in text.split("\n") if not l.lstrip().startswith(">")))


def _content(part) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeError):
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def parse(raw: bytes) -> Incoming:
    msg = message_from_bytes(raw, policy=policy.default)
    head = lambda name: tidy(str(msg.get(name) or "")).replace("\n", " ")

    plain, html = msg.get_body(("plain",)), msg.get_body(("html",))
    if plain is not None and (text := tidy(_content(plain))):
        body, new_text = text, without_quotes(text)
    elif html is not None:
        source = _content(html)
        body, new_text = html_text(source, keep_quotes=True), without_quotes(html_text(source))
    else:
        body = new_text = ""

    sender = parseaddr(head("From"))[1].lower()
    bounced = (msg.get_content_type() == "multipart/report"
               and "delivery-status" in str(msg.get("Content-Type", "")).lower()
               ) or sender.split("@")[0] in {"mailer-daemon", "postmaster"}
    automatic = (head("Auto-Submitted").lower() not in {"", "no"}
                 or bool(msg.get("X-Autoreply") or msg.get("X-Autorespond"))
                 or head("Precedence").lower() == "auto_reply"
                 or bool(AUTO_SUBJECT.match(head("Subject"))))

    own = MESSAGE_ID.search(head("Message-ID"))
    replied = MESSAGE_ID.findall(head("In-Reply-To"))
    # Newest first, so the closest email wins.
    linked = [*replied, *reversed(MESSAGE_ID.findall(head("References")))]
    if bounced:
        linked += MESSAGE_ID.findall(raw.decode("latin-1"))
    return Incoming(
        message_id=own[0] if own else f"<{hashlib.sha256(raw).hexdigest()}@no-id>",
        in_reply_to=replied[0] if replied else None,
        linked_ids=list(dict.fromkeys(linked)),
        from_email=sender,
        subject=head("Subject"),
        body=body,
        new_text=new_text,
        attachments=[tidy(a.get_filename() or "file") for a in msg.iter_attachments()]
        if msg.is_multipart() else [],
        automatic=automatic or bounced,
        bounced=bounced,
    )
