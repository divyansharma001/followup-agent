"""Business time. It can run fast, pause and jump ahead, but never go back.

We save one pair of times: a real moment and the business moment it stood for.
Everything else is worked out from that pair, so a restart changes nothing.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")
REAL_DAY = 86400


def business_time(clock: dict, real_now: datetime) -> datetime:
    if clock["paused"]:
        return clock["business_anchor"].astimezone(INDIA)
    passed = (real_now - clock["real_anchor"]) * (REAL_DAY / clock["seconds_per_day"])
    return (clock["business_anchor"] + passed).astimezone(INDIA)


def now(conn) -> datetime:
    row = conn.execute("SELECT * FROM clock").fetchone()
    if row is None:
        raise RuntimeError("The clock is not set. Load the invoices first.")
    return business_time(row, datetime.now(timezone.utc))


def start(conn, business_start: datetime | None, seconds_per_day: int) -> None:
    real = datetime.now(timezone.utc)
    conn.execute(
        "INSERT INTO clock (real_anchor, business_anchor, seconds_per_day) VALUES (%s, %s, %s)",
        (real, business_start or real, seconds_per_day),
    )


def change(conn, *, paused: bool | None = None, seconds_per_day: int | None = None,
           skip_days: float = 0) -> datetime:
    """Change the clock without moving business time, except by `skip_days`."""
    if skip_days < 0:
        raise ValueError("Business time cannot go back")
    if seconds_per_day is not None and seconds_per_day <= 0:
        raise ValueError("Seconds per day must be above zero")
    with conn.transaction():
        row = conn.execute("SELECT * FROM clock FOR UPDATE").fetchone()
        real = datetime.now(timezone.utc)
        moment = business_time(row, real) + timedelta(days=skip_days)
        conn.execute(
            "UPDATE clock SET real_anchor=%s, business_anchor=%s, paused=%s, seconds_per_day=%s",
            (real, moment,
             row["paused"] if paused is None else paused,
             seconds_per_day or row["seconds_per_day"]),
        )
    return moment
