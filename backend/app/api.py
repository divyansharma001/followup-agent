"""The workspace's data and buttons. The agent works without this."""

from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from app import clock, db, people, playbook, setup
from app.config import ROOT, Settings, get_settings

BOOK = playbook.load()
UNPAID = ("GREATEST(0, i.amount_paise - COALESCE((SELECT sum(amount_paise + tds_paise) FROM payments p"
          " WHERE p.invoice_no=i.invoice_no), 0))::bigint")
TDS_RATES = (1, 2, 5, 10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    with db.connect() as conn:
        db.create_tables(conn)
    with ConnectionPool(s.database_url, min_size=1, max_size=8,
                        kwargs={"row_factory": dict_row, "autocommit": True}) as pool:
        app.state.pool = pool
        yield


app = FastAPI(title="Follow-up agent", lifespan=lifespan)


def database():
    with app.state.pool.connection() as conn:
        yield conn


Conn = Annotated[object, Depends(database)]


def settings(conn: Conn) -> Settings:
    return setup.current(conn, get_settings())


Current = Annotated[Settings, Depends(settings)]

# There is no login, so only pages from this computer may use the app.
# The first line stops a website that points its own name at this computer.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def only_our_own_page(request: Request, call_next):
    """Stops another website, open in the same browser, from pressing buttons here."""
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and origin.split("//")[-1] != request.headers.get("host"):
        return JSONResponse({"detail": "Only the workspace itself can do this"}, status_code=403)
    return await call_next(request)


def problem(status: int):
    return lambda request, error: JSONResponse({"detail": str(error)}, status_code=status)


app.add_exception_handler(people.NotAllowed, problem(422))
app.add_exception_handler(people.AlreadyHandled, problem(409))
app.add_exception_handler(LookupError, problem(404))
app.add_exception_handler(setup.Problem, lambda request, error: JSONResponse(
    {"detail": str(error), "step": error.step}, status_code=422))


@app.get("/api/state")
def state(conn: Conn, s: Current) -> dict:
    row = conn.execute("SELECT * FROM clock").fetchone()
    beat = conn.execute("SELECT problem, extract(epoch FROM now() - seen_at)::int AS seconds_ago"
                        " FROM agent_health").fetchone()
    return {
        "loaded": row is not None,
        "now": clock.now(conn) if row else None,
        "paused": row["paused"] if row else False,
        "seconds_per_day": row["seconds_per_day"] if row else None,
        "agent_email": s.agent_email,
        "next_email_at": conn.execute("SELECT min(next_action_at) AS t FROM invoices WHERE status='chasing'"
                                      " AND steps_sent < %s", (len(BOOK.steps),)).fetchone()["t"],
        "counts": {r["status"]: r["n"] for r in conn.execute("SELECT status, count(*) AS n FROM invoices GROUP BY 1")},
        "unpaid_paise": conn.execute(f"SELECT COALESCE(sum({UNPAID}), 0)::bigint AS n FROM invoices i"
                                     " WHERE status <> 'closed'").fetchone()["n"],
        "attention": conn.execute("SELECT count(*) AS n FROM attention_items WHERE resolved_at IS NULL").fetchone()["n"],
        "agent": ("starting" if beat is None else "stopped" if beat["seconds_ago"] > 90
                  else "problem" if beat["problem"] else "running"),
        "problem": beat["problem"] if beat else None,
    }


class ClockChange(BaseModel):
    paused: bool | None = None
    skip_days: float = Field(0, ge=0, le=60)


@app.post("/api/clock")
def change_clock(body: ClockChange, conn: Conn, s: Current) -> dict:
    if not conn.execute("SELECT 1 FROM clock").fetchone():
        raise people.NotAllowed("The invoices are not loaded yet")
    clock.change(conn, paused=body.paused, skip_days=body.skip_days)
    return state(conn, s)


# --- set up and settings ---

@app.get("/api/setup")
def show_setup(conn: Conn, s: Current) -> dict:
    return setup.show(conn, s, get_settings(), BOOK)


Text = Annotated[str, Field(max_length=500)]


class Password(BaseModel):
    email: Text
    password: Text


@app.post("/api/setup/mail/password")
def mail_password(body: Password, conn: Conn, s: Current) -> dict:
    setup.connect_with_password(conn, s, body.email, body.password)
    return {"ok": True}


class ComposioKey(BaseModel):
    key: Text = ""  # empty means the saved one


@app.post("/api/setup/mail/composio")
def composio_accounts(body: ComposioKey, s: Current) -> dict:
    return {"accounts": setup.composio_accounts(s, body.key)}


@app.post("/api/setup/mail/composio/link")
def composio_link(body: ComposioKey, s: Current, request: Request) -> dict:
    return setup.composio_link(s, body.key, f"{request.base_url}?gmail=done")


class ComposioAccount(ComposioKey):
    account_id: str = Field(pattern=r"^[\w-]{1,100}$")


@app.post("/api/setup/mail/composio/finish")
def composio_finish(body: ComposioAccount, conn: Conn, s: Current) -> dict:
    return {"connected": setup.composio_finish(conn, s, body.key, body.account_id)}


class Inbox(BaseModel):
    email: Text


@app.post("/api/setup/inbox")
def save_inbox(body: Inbox, conn: Conn, s: Current) -> dict:
    setup.set_inbox(conn, s, body.email)
    return {"ok": True}


class AIKey(BaseModel):
    key: Text


@app.post("/api/setup/ai")
def save_ai(body: AIKey, conn: Conn, s: Current) -> dict:
    setup.set_ai(conn, s, body.key)
    return {"ok": True}


class Timing(BaseModel):
    seconds_per_day: int | None = Field(None, ge=1, le=86400)
    wait_days: int | None = Field(None, ge=0, le=60)
    start_now: bool | None = None
    seconds_between_emails: int | None = Field(None, ge=5, le=3600)


@app.post("/api/setup/timing")
def save_timing(body: Timing, conn: Conn) -> dict:
    setup.set_timing(conn, body.seconds_per_day, body.wait_days, body.start_now, body.seconds_between_emails)
    return {"ok": True}


@app.post("/api/setup/start")
def start(conn: Conn, s: Current) -> dict:
    return {"invoices": setup.start(conn, s)}


@app.post("/api/setup/start-over")
def start_over(conn: Conn) -> dict:
    setup.start_over(conn)
    return {"ok": True}


def suggested_tds(unpaid: int, claimed: int | None) -> int:
    """If the shortfall is exactly a usual TDS rate, offer it."""
    short = unpaid - (claimed or unpaid)
    return short if any(short * 100 == unpaid * rate for rate in TDS_RATES) else 0


@app.get("/api/attention")
def attention(conn: Conn) -> list[dict]:
    rows = conn.execute(
        f"SELECT a.id, a.type, a.reason, a.opened_at, a.invoice_no, c.name AS customer, c.contact_name,"
        f" c.contact_email, i.amount_paise, {UNPAID} AS unpaid_paise, i.due_date, i.status, i.steps_sent,"
        f" r.new_text AS reply_text, r.body AS reply_full, r.from_email, r.subject AS reply_subject,"
        f" r.business_at AS replied_at, r.attachments,"
        f" (SELECT sum(ra.amount_paise)::bigint FROM reply_actions ra WHERE ra.reply_id=a.reply_id"
        f"   AND ra.invoice_no=a.invoice_no AND ra.action='says_paid') AS claimed_paise"
        f" FROM attention_items a LEFT JOIN invoices i USING (invoice_no) LEFT JOIN customers c ON c.id=i.customer_id"
        # With no reply of its own, show the last thing a real person wrote.
        f" LEFT JOIN replies r ON r.id = COALESCE(a.reply_id, (SELECT max(r2.id) FROM replies r2 JOIN reply_invoices ri"
        f"   ON ri.reply_id=r2.id WHERE ri.invoice_no=a.invoice_no AND NOT r2.automatic))"
        f" WHERE a.resolved_at IS NULL ORDER BY a.opened_at, a.id").fetchall()
    for r in rows:
        if r["invoice_no"] is None:
            r["unpaid_paise"] = None  # no invoice, so no amount
        r["actions"] = people.CHOICES[r["type"]]
        r["suggested_tds_paise"] = (suggested_tds(r["unpaid_paise"], r["claimed_paise"])
                                    if r["type"] == "says_paid" else 0)
    return rows


@app.get("/api/dashboard")
def dashboard(conn: Conn) -> dict:
    """The home page. Everything here is also on another page, in more detail."""
    rows = lambda sql, *args: conn.execute(sql, args).fetchall()
    promises = rows("SELECT p.promised_date AS date, sum(p.amount_paise)::bigint AS paise,"
                    " array_agg(DISTINCT p.invoice_no ORDER BY p.invoice_no) AS invoices,"
                    " array_agg(DISTINCT c.name ORDER BY c.name) AS customers"
                    " FROM promises p JOIN invoices i USING (invoice_no) JOIN customers c ON c.id=i.customer_id"
                    " WHERE p.status='active' GROUP BY 1 ORDER BY 1")
    # What the agent will do by itself, day by day. After the last email comes a person.
    plans = rows("SELECT (next_action_at AT TIME ZONE 'Asia/Kolkata')::date AS date, steps_sent, count(*) AS n,"
                 " min(invoice_no) AS invoice_no FROM invoices WHERE status='chasing' GROUP BY 1, 2 ORDER BY 1, 2")
    customers = rows(f"SELECT c.name, sum({UNPAID})::bigint AS unpaid_paise,"
                     " array_agg(i.status::text ORDER BY i.status, i.invoice_no) AS statuses,"
                     " EXISTS (SELECT 1 FROM attention_items a JOIN invoices i2 USING (invoice_no)"
                     "   WHERE i2.customer_id=c.id AND a.resolved_at IS NULL) AS needs_you"
                     " FROM customers c JOIN invoices i ON i.customer_id=c.id WHERE i.status NOT IN ('paid','closed')"
                     " GROUP BY c.id ORDER BY 2 DESC, 1 LIMIT 4")
    done = conn.execute("SELECT (SELECT count(*) FROM sent_emails WHERE status='sent') AS emails,"
                        " (SELECT count(*) FROM replies WHERE status='done') AS replies").fetchone()
    return done | {
        "promises": promises,
        "plans": [dict(date=p["date"], count=p["n"], invoice_no=p["invoice_no"],
                       step=BOOK.steps[p["steps_sent"]].name if p["steps_sent"] < len(BOOK.steps) else None)
                  for p in plans],
        "customers": customers,
        "latest": rows("SELECT a.id, a.event, a.reason, a.invoice_no, a.business_at, c.name AS customer"
                       " FROM activity a LEFT JOIN invoices i USING (invoice_no) LEFT JOIN customers c ON c.id=i.customer_id"
                       " WHERE a.event NOT IN ('Chasing stopped', 'Chasing started', 'Status changed', 'Reply received')"
                       " ORDER BY a.id DESC LIMIT 4"),
    }


class Decision(BaseModel):
    action: Literal["received", "not_received", "resolved", "resume", "close", "promise", "done", "assign", "dismiss"]
    note: str = Field("", max_length=1000)
    amount_paise: int | None = Field(None, gt=0)
    tds_paise: int = Field(0, ge=0)
    promised_date: date | None = None
    invoice_no: str | None = None
    new_email: str | None = Field(None, max_length=254)


@app.post("/api/attention/{item_id}")
def decide(item_id: int, body: Decision, conn: Conn, s: Current) -> dict:
    values = body.model_dump() | {"note": body.note.strip()}
    people.decide(conn, s, item_id, people.Choice(**values), len(BOOK.steps))
    return {"ok": True}


@app.get("/api/invoices")
def invoices(conn: Conn) -> list[dict]:
    return conn.execute(
        f"SELECT i.invoice_no, c.name AS customer, i.amount_paise, {UNPAID} AS unpaid_paise, i.due_date, i.status,"
        f" i.steps_sent, i.round, i.next_action_at,"
        f" (SELECT min(promised_date) FROM promises p WHERE p.invoice_no=i.invoice_no AND p.status='active') AS promised_date"
        f" FROM invoices i JOIN customers c ON c.id=i.customer_id ORDER BY i.invoice_no").fetchall()


@app.get("/api/invoices/{number}")
def invoice(number: str, conn: Conn) -> dict:
    row = conn.execute(
        f"SELECT i.*, {UNPAID} AS unpaid_paise, c.name AS customer, c.contact_name, c.contact_email"
        f" FROM invoices i JOIN customers c ON c.id=i.customer_id WHERE invoice_no=%s", (number,)).fetchone()
    if row is None:
        raise HTTPException(404, "This invoice does not exist")
    many = lambda sql: conn.execute(sql, (number,)).fetchall()
    return row | {
        "total_steps": len(BOOK.steps),
        "emails": many("SELECT id, step, round, to_email, subject, body, status, business_at FROM sent_emails"
                       " WHERE invoice_no=%s ORDER BY id"),
        "replies": many("SELECT r.id, r.from_email, r.subject, r.new_text, r.automatic, r.status, r.attachments,"
                        " r.business_at FROM replies r JOIN reply_invoices ri ON ri.reply_id=r.id"
                        " WHERE ri.invoice_no=%s ORDER BY r.id"),
        "promises": many("SELECT amount_paise, promised_date, status FROM promises WHERE invoice_no=%s ORDER BY id"),
        "payments": many("SELECT amount_paise, tds_paise, note, business_at FROM payments WHERE invoice_no=%s ORDER BY id"),
        "open_items": many("SELECT id, type, reason FROM attention_items WHERE invoice_no=%s AND resolved_at IS NULL"
                           " ORDER BY id"),
        "activity": many("SELECT id, actor, event, reason, reply_id, business_at FROM activity WHERE invoice_no=%s"
                         " ORDER BY id DESC"),
    }


class Payment(BaseModel):
    amount_paise: int = Field(gt=0)
    tds_paise: int = Field(0, ge=0)
    note: str = Field("", max_length=1000)


@app.post("/api/invoices/{number}/payments")
def pay(number: str, body: Payment, conn: Conn) -> dict:
    people.record_payment(conn, number, people.Choice("received", note=body.note.strip(),
                          amount_paise=body.amount_paise, tds_paise=body.tds_paise), len(BOOK.steps))
    return {"ok": True}


@app.get("/api/activity")
def activity(conn: Conn, before: int | None = None, search: str = "", actor: Literal["", "agent", "person"] = "",
             kind: Literal["", "emails", "replies", "handovers"] = "") -> dict:
    size = 50
    rows = conn.execute(
        "SELECT a.id, a.actor, a.event, a.reason, a.invoice_no, a.business_at, c.name AS customer,"
        " CASE WHEN a.event='Reply received' THEN r.new_text END AS reply_text"
        " FROM activity a LEFT JOIN invoices i USING (invoice_no) LEFT JOIN customers c ON c.id=i.customer_id"
        " LEFT JOIN replies r ON r.id=a.reply_id"
        " WHERE (%(before)s::int IS NULL OR a.id < %(before)s) AND (%(actor)s='' OR a.actor=%(actor)s)"
        " AND (%(search)s='' OR strpos(lower(concat_ws(' ', a.invoice_no, c.name)), lower(%(search)s)) > 0)"
        " AND (%(kind)s='' OR (%(kind)s='emails' AND a.event LIKE '%% sent')"
        "   OR (%(kind)s='replies' AND a.event LIKE 'Reply%%') OR (%(kind)s='handovers' AND a.event='Sent to a person'))"
        " ORDER BY a.id DESC LIMIT %(size)s",
        dict(before=before, actor=actor, search=search.strip()[:100], kind=kind, size=size + 1)).fetchall()
    return {"rows": rows[:size], "more": len(rows) > size}


if (ROOT / "web" / "dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True))
