from email.message import EmailMessage

import pytest

from app.parse_email import parse, without_quotes


def mail(text="hi", html=None, **headers):
    msg = EmailMessage()
    msg["From"] = "Rakesh <R@Example.com>"
    for k, v in headers.items():
        msg[k.replace("_", "-")] = v
    if text is not None:
        msg.set_content(text)
    if html:
        msg.set_content(html, subtype="html") if text is None else msg.add_alternative(html, subtype="html")
    return msg


@pytest.mark.parametrize("text", [
    "Will pay on 31st.\n\nOn Tue, 22 Dec 2026 at 10:00, Accounts <a@b.c> wrote:\n> Please pay\n> now",
    "Will pay on 31st.\n\nOn Tue, 22 Dec 2026 at 10:00, Accounts Receivable\n<a@b.c> wrote:\n\n> Please pay",
    "Will pay on 31st.\n\n-----Original Message-----\nFrom: a\nPlease pay",
    "Will pay on 31st.\n\nFrom: Accounts <a@b.c>\nSent: Tuesday\nTo: x\n\nPlease pay",
    "On Tue, 22 Dec 2026, Accounts <a@b.c> wrote:\n> Please pay\n\nWill pay on 31st.",
])
def test_quotes_are_removed(text):
    assert without_quotes(text) == "Will pay on 31st."


def test_plain_words_are_kept():
    text = "On 5 January we will pay.\nFrom: our bank it takes 2 days."
    assert without_quotes(text) == text


def test_html_only_email():
    html = ("<html><head><style>x{}</style></head><body><p>Paid.</p><br>UTR 123"
            "<div class='gmail_quote'>On Tue wrote:<blockquote>Please pay</blockquote></div></body></html>")
    got = parse(mail(None, html).as_bytes())
    assert got.new_text == "Paid.\nUTR 123" and "Please pay" in got.body


def test_automatic_and_normal():
    assert parse(mail(Auto_Submitted="auto-replied").as_bytes()).automatic
    assert parse(mail(Subject="Automatic reply: Final notice").as_bytes()).automatic
    assert not parse(mail(Auto_Submitted="no", Subject="Re: automatic reply").as_bytes()).automatic


def test_missing_id_nul_and_attachment():
    msg = mail("pay\x00ment proof")
    msg.add_attachment(b"x", maintype="image", subtype="png", filename="proof.png")
    a, b = parse(msg.as_bytes()), parse(msg.as_bytes())
    assert a.message_id == b.message_id and a.message_id.endswith("@no-id>")
    assert a.new_text == "payment proof" and a.attachments == ["proof.png"]
    assert a.from_email == "r@example.com"
