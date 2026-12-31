"""Small commands for testing: status, pause, resume, skip, speed."""

import argparse

from app import clock, db


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="show the clock and count invoices by status")
    sub.add_parser("pause", help="stop business time")
    sub.add_parser("resume", help="start business time again")
    sub.add_parser("skip", help="jump ahead").add_argument("days", type=float)
    sub.add_parser("speed", help="real seconds per business day").add_argument("seconds", type=int)
    args = parser.parse_args()

    with db.connect() as conn:
        has_tables = conn.execute("SELECT to_regclass('clock') AS t").fetchone()["t"]
        if not has_tables or not conn.execute("SELECT 1 FROM clock").fetchone():
            parser.exit(1, "The agent has not loaded the invoices yet. Open the workspace and press Start.\n")
        if args.command in ("pause", "resume"):
            clock.change(conn, paused=args.command == "pause")
        elif args.command == "skip":
            clock.change(conn, skip_days=args.days)
        elif args.command == "speed":
            clock.change(conn, seconds_per_day=args.seconds)
        row = conn.execute("SELECT * FROM clock").fetchone()
        print(f"Business time: {clock.now(conn):%a %d %b %Y %H:%M}"
              f" ({'paused' if row['paused'] else 'running'},"
              f" 1 day = {row['seconds_per_day']} seconds)")
        for r in conn.execute("SELECT status, count(*) AS n FROM invoices GROUP BY 1 ORDER BY 1"):
            print(f"  {r['status']}: {r['n']}")
        for r in conn.execute("SELECT step, status, count(*) AS n FROM sent_emails"
                              " GROUP BY 1, 2 ORDER BY 1, 2"):
            print(f"  email step {r['step']} {r['status']}: {r['n']}")


if __name__ == "__main__":
    main()
