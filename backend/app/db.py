"""Database connection and first-time setup."""

import psycopg
from psycopg.rows import dict_row

from app.config import ROOT, get_settings


def connect() -> psycopg.Connection:
    """Every change happens inside `with conn.transaction()`."""
    return psycopg.connect(get_settings().database_url, row_factory=dict_row, autocommit=True)


def create_tables(conn: psycopg.Connection) -> None:
    if conn.execute("SELECT to_regclass('invoices') AS t").fetchone()["t"]:
        return
    with conn.transaction():
        conn.execute((ROOT / "db" / "schema.sql").read_text())
