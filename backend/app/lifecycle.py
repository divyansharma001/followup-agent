"""The one place that decides an invoice's status."""

from datetime import datetime

WAITING, DISPUTED = "says_paid", "dispute"
IN_WORDS = {"waiting_confirmation": "waiting for confirmation", "needs_decision": "needs a decision"}
NEEDS_DECISION = {"promise_passed", "no_reply", "no_clear_answer", "unread_reply", "send_failed"}


def pick_status(*, closed: bool, unpaid_paise: int, open_items: set[str],
                has_promise: bool) -> str:
    """The first line that is true wins. See docs/phase-2-design.md."""
    if closed:
        return "closed"
    if unpaid_paise <= 0:
        return "paid"
    if WAITING in open_items:
        return "waiting_confirmation"
    if DISPUTED in open_items:
        return "disputed"
    if open_items & NEEDS_DECISION:
        return "needs_decision"
    if has_promise:
        return "promised"
    return "chasing"


def log(conn, at: datetime, event: str, reason: str, *, invoice_no: str | None = None,
        reply_id: int | None = None, actor: str = "agent") -> None:
    conn.execute(
        "INSERT INTO activity (invoice_no, reply_id, actor, event, reason, business_at)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (invoice_no, reply_id, actor, event, reason, at))


def unpaid(conn, invoice_no: str) -> int:
    return conn.execute(
        "SELECT i.amount_paise - COALESCE((SELECT sum(amount_paise + tds_paise) FROM payments p"
        " WHERE p.invoice_no = i.invoice_no), 0)::bigint AS left_over"
        " FROM invoices i WHERE invoice_no = %s", (invoice_no,)).fetchone()["left_over"]


def update_status(conn, invoice_no: str, at: datetime, total_steps: int) -> str:
    """Work the status out again from the facts. Call inside a transaction."""
    inv = conn.execute("SELECT * FROM invoices WHERE invoice_no=%s FOR UPDATE",
                       (invoice_no,)).fetchone()
    items = {r["type"] for r in conn.execute(
        "SELECT type FROM attention_items WHERE invoice_no=%s AND resolved_at IS NULL",
        (invoice_no,))}
    promise = conn.execute(
        "SELECT 1 FROM promises WHERE invoice_no=%s AND status='active' LIMIT 1",
        (invoice_no,)).fetchone()
    new = pick_status(closed=inv["status"] == "closed", unpaid_paise=unpaid(conn, invoice_no),
                      open_items=items, has_promise=bool(promise))
    if new == inv["status"]:
        return new
    if new == "chasing":
        # Chasing restarts now. After a full playbook, a new round begins.
        again = inv["steps_sent"] >= total_steps
        conn.execute(
            "UPDATE invoices SET status=%s, next_action_at=%s, round=round+%s,"
            " steps_sent=CASE WHEN %s THEN 0 ELSE steps_sent END WHERE invoice_no=%s",
            (new, at, int(again), again, invoice_no))
    else:
        conn.execute("UPDATE invoices SET status=%s, next_action_at=NULL WHERE invoice_no=%s",
                     (new, invoice_no))
    return new


def hand_over(conn, kind: str, reason: str, at: datetime, total_steps: int, *,
              invoice_no: str | None = None, reply_id: int | None = None) -> None:
    """Put something on the "Needs attention" list. Call inside a transaction."""
    added = conn.execute(
        "INSERT INTO attention_items (type, invoice_no, reply_id, reason, opened_at)"
        " VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (invoice_no, type) WHERE resolved_at IS NULL AND type <> 'request'"
        " DO NOTHING RETURNING id", (kind, invoice_no, reply_id, reason, at)).fetchone()
    if not added:
        return
    log(conn, at, "Sent to a person", reason, invoice_no=invoice_no, reply_id=reply_id)
    if invoice_no:
        update_status(conn, invoice_no, at, total_steps)
