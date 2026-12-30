"""Database connection and first-time setup."""

import psycopg
from psycopg.rows import dict_row

from app.config import ROOT, get_settings


def connect() -> psycopg.Connection:
    """Every change happens inside `with conn.transaction()`."""
    return psycopg.connect(get_settings().database_url, row_factory=dict_row, autocommit=True)


def create_tables(conn: psycopg.Connection) -> None:
    with conn.transaction():
        # The worker and the workspace may start at the same moment.
        conn.execute("SELECT pg_advisory_xact_lock(4208)")
        if conn.execute("SELECT to_regclass('invoices') AS t").fetchone()["t"]:
            return
        conn.execute((ROOT / "db" / "schema.sql").read_text())
