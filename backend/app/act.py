"""Acts on replies and on promises whose date has passed. Plain rules, no AI."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from app import clock, lifecycle
from app.playbook import long_date, rupees
from app.understand import Context, Decision, NotSafe, OpenInvoice, Reading, Unavailable, check

log = logging.getLogger("act")
Reader = Callable[[Context], Reading]

# Real seconds to wait after the first and second failure. The third goes to a person.
RETRY_AFTER = [30, 120]
# A clear new answer replaces these.
ANSWERED = ["no_reply", "no_clear_answer", "promise_passed"]


def context_for(conn, reply: dict) -> Context:
    """Only this customer's facts. This is the agent's memory for one reply."""
    invoices = [OpenInvoice(
        r["invoice_no"], r["unpaid"], r["due_date"], r["status"],
        [(p["amount_paise"], p["promised_date"]) for p in conn.execute(
            "SELECT * FROM promises WHERE invoice_no=%s AND status='active' ORDER BY promised_date",
            (r["invoice_no"],))],
        r["problem"]) for r in conn.execute(
            "SELECT i.*, GREATEST(0, i.amount_paise - COALESCE((SELECT sum(amount_paise + tds_paise)"
            "   FROM payments p WHERE p.invoice_no=i.invoice_no), 0))::bigint AS unpaid,"
            " (SELECT reason FROM attention_items a WHERE a.invoice_no=i.invoice_no"
            "   AND a.type='dispute' AND a.resolved_at IS NULL) AS problem"
            " FROM invoices i WHERE customer_id=%s ORDER BY invoice_no", (reply["customer_id"],))]
    history = [f"{r['business_at'].astimezone(clock.INDIA):%Y-%m-%d} about {r['invoice_no']}:"
               f" {r['action']} - {r['reason']}" for r in conn.execute(
        "SELECT r.business_at, a.* FROM reply_actions a JOIN replies r ON r.id=a.reply_id"
        " WHERE r.customer_id=%s AND r.id < %s ORDER BY a.id DESC LIMIT 6",
        (reply["customer_id"], reply["id"]))][::-1]
    return Context(
        today=reply["business_at"].astimezone(clock.INDIA).date(),
        customer=conn.execute("SELECT name FROM customers WHERE id=%s",
                              (reply["customer_id"],)).fetchone()["name"],
        about=[r["invoice_no"] for r in conn.execute(
            "SELECT invoice_no FROM reply_invoices WHERE reply_id=%s ORDER BY 1", (reply["id"],))],
        invoices=invoices, text=reply["new_text"], attachments=reply["attachments"], history=history)


def _apply(conn, reply: dict, decisions: list[Decision], now: datetime, steps: int) -> None:
    for number in sorted({d.invoice_no for d in decisions}):
        inv = conn.execute("SELECT * FROM invoices WHERE invoice_no=%s FOR UPDATE", (number,)).fetchone()
        conn.execute("INSERT INTO reply_invoices VALUES (%s, %s) ON CONFLICT DO NOTHING",
                     (reply["id"], number))
        mine = [d for d in decisions if d.invoice_no == number]
        note = lambda event, why: lifecycle.log(conn, now, event, why, invoice_no=number,
                                                reply_id=reply["id"])
        ask_person = lambda kind, why: lifecycle.hand_over(conn, kind, why, now, steps,
                                                           invoice_no=number, reply_id=reply["id"])
        for d in mine:
            conn.execute(
                "INSERT INTO reply_actions (reply_id, invoice_no, action, amount_paise, action_date,"
                " reason, quote) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (reply["id"], number, d.action, d.amount_paise, d.promised_date, d.reason, d.quote))

        if inv["status"] in ("paid", "closed"):
            note("Reply logged", f"Invoice is already {inv['status']}. {mine[0].reason}")
            if any(d.action != "other" for d in mine):
                ask_person("request", f"Reply on a {inv['status']} invoice: {mine[0].reason}")
            continue

        promises = [d for d in mine if d.action == "promise"]
        if promises:
            conn.execute("UPDATE promises SET status='replaced' WHERE invoice_no=%s AND status='active'",
                         (number,))
        left = lifecycle.unpaid(conn, number) - sum(d.amount_paise for d in mine if d.action == "says_paid")
        for d in sorted(promises, key=lambda d: d.promised_date):
            left -= d.amount_paise
            conn.execute("INSERT INTO promises (invoice_no, reply_id, amount_paise, promised_date,"
                         " unpaid_after_paise) VALUES (%s,%s,%s,%s,%s)",
                         (number, reply["id"], d.amount_paise, d.promised_date, left))
            note("Promise recorded", f"Customer will pay Rs {rupees(d.amount_paise)} by"
                                     f" {long_date(d.promised_date)}")
        for d in mine:
            if d.action == "says_paid":
                ask_person("says_paid", f"Customer says Rs {rupees(d.amount_paise)} is paid")
            elif d.action == "dispute":
                ask_person("dispute", d.reason)
            elif d.action == "request":
                ask_person("request", d.reason)
            elif d.action == "other":
                note("Reply logged", f"No promise, dispute or payment. {d.reason}")
        if any(d.action in ("promise", "says_paid", "dispute") for d in mine):
            conn.execute(
                "UPDATE attention_items SET resolved_at=%s, resolution='customer answered'"
                " WHERE invoice_no=%s AND type::text = ANY(%s) AND resolved_at IS NULL",
                (now, number, ANSWERED))
        before = inv["status"]
        after = lifecycle.update_status(conn, number, now, steps)
        if before == "chasing" and after != "chasing":
            note("Chasing stopped", f"Status is now {lifecycle.IN_WORDS.get(after, after)}")


def _give_to_person(conn, reply: dict, why: str, now: datetime, steps: int) -> None:
    conn.execute("UPDATE replies SET status='failed' WHERE id=%s", (reply["id"],))
    for r in conn.execute(
            "SELECT i.invoice_no, i.status FROM reply_invoices JOIN invoices i USING (invoice_no)"
            " WHERE reply_id=%s", (reply["id"],)).fetchall():
        done = r["status"] in ("paid", "closed")
        lifecycle.hand_over(conn, "request" if done else "unread_reply", why, now, steps,
                            invoice_no=r["invoice_no"], reply_id=reply["id"])


def handle_reply(conn, reply: dict, reader: Reader, steps: int) -> None:
    if reply["automatic"]:  # no AI needed
        with conn.transaction():
            for r in conn.execute("SELECT invoice_no FROM reply_invoices WHERE reply_id=%s",
                                  (reply["id"],)).fetchall():
                lifecycle.log(conn, clock.now(conn), "Reply logged", "This is an automatic reply",
                              invoice_no=r["invoice_no"], reply_id=reply["id"])
            conn.execute("UPDATE replies SET status='done' WHERE id=%s", (reply["id"],))
        return
    try:
        reading = reader(context_for(conn, reply))
    except Unavailable as error:
        tries = reply["attempts"] + 1
        log.warning("AI could not read reply %s (try %s): %s", reply["id"], tries, error)
        with conn.transaction():
            retry = (datetime.now(timezone.utc) + timedelta(seconds=RETRY_AFTER[tries - 1])
                     if tries <= len(RETRY_AFTER) else None)
            conn.execute("UPDATE replies SET attempts=%s, retry_at=%s WHERE id=%s",
                         (tries, retry, reply["id"]))
            if retry is None:
                _give_to_person(conn, reply, f"The AI could not read this reply after {tries} tries",
                                clock.now(conn), steps)
        return
    with conn.transaction():
        now = clock.now(conn)
        # A person may have changed something while the AI was reading.
        conn.execute("SELECT 1 FROM invoices WHERE customer_id=%s ORDER BY invoice_no FOR UPDATE",
                     (reply["customer_id"],))
        conn.execute("UPDATE replies SET ai_output=%s WHERE id=%s",
                     (Jsonb(reading.model_dump()), reply["id"]))
        try:
            decisions = check(context_for(conn, reply), reading)
        except NotSafe as why:
            _give_to_person(conn, reply, str(why), now, steps)
            return
        _apply(conn, reply, decisions, now, steps)
        machine = reading.automatic and all(d.action == "other" for d in decisions)
        conn.execute("UPDATE replies SET status='done', automatic=%s WHERE id=%s",
                     (machine, reply["id"]))


def handle_replies(conn, reader: Reader, steps: int) -> int:
    count = 0
    for reply in conn.execute("SELECT * FROM replies WHERE status='new' AND"
                              " (retry_at IS NULL OR retry_at <= now()) ORDER BY id").fetchall():
        # Read one customer's replies in the order they came.
        if conn.execute("SELECT 1 FROM replies WHERE status='new' AND customer_id=%s AND id < %s",
                        (reply["customer_id"], reply["id"])).fetchone():
            continue
        handle_reply(conn, reply, reader, steps)
        count += 1
    return count


def check_promises(conn, steps: int) -> int:
    """A promise has passed when its whole day is over and the money is not recorded."""
    with conn.transaction():
        now = clock.now(conn)
        late = conn.execute(
            "SELECT p.* FROM promises p JOIN invoices i USING (invoice_no)"
            " WHERE p.status='active' AND i.status='promised' AND p.promised_date < %s"
            " ORDER BY p.invoice_no, p.promised_date FOR UPDATE", (now.date(),)).fetchall()
        for p in late:
            conn.execute("UPDATE promises SET status='passed' WHERE id=%s", (p["id"],))
            lifecycle.hand_over(
                conn, "promise_passed",
                f"Customer promised Rs {rupees(p['amount_paise'])} by {long_date(p['promised_date'])}."
                " The date passed and no payment is recorded", now, steps,
                invoice_no=p["invoice_no"], reply_id=p["reply_id"])
    return len(late)
