"""The schema this repo builds against, read from `schema/`.

Shared by the build and by `tools/check.py`, which compares a database's tables
with the ones the schema file declares.
"""

import re
import sqlite3

DB_PATH = "db/manabi_do_content.db"
"""The committed database, the source of truth."""

SCHEMA_VERSION_PATH = "schema/version.txt"


def version() -> int:
    """Read the schema version this repo builds against.

    The app owns the schema, because drift generates its code from
    `schema.drift`. This repo vendors a copy under `schema/` and records the
    version beside it. The app refuses a database whose version does not match
    its own, so the two repos fail loudly instead of drifting apart.
    """
    with open(SCHEMA_VERSION_PATH, encoding="utf-8") as f:
        raw = f.read().strip()
    if not raw.isdigit():
        raise SystemExit(f"{SCHEMA_VERSION_PATH} must hold a number, found {raw!r}")
    return int(raw)


SCHEMA_PATH = "schema/content.drift"


def to_plain_sql(drift_file: str) -> str:
    """Turn a drift schema file into SQL plain sqlite3 can execute.

    Mirrors `_toPlainSql` in manabi_do/test/schema_test.dart, which asserts the
    two stay in agreement. Only two drift-isms need handling:
      * a trailing `) AS RowName;` naming the generated Dart row class
      * DATETIME / BOOLEAN, which drift stores as INTEGER
    """
    sql = re.sub(r"^\s*--.*$", "", drift_file, flags=re.MULTILINE)
    sql = re.sub(r"\)\s*AS\s+\w+\s*;", ");", sql)
    sql = re.sub(r"\bDATETIME\b", "INTEGER", sql)
    sql = re.sub(r"\bBOOLEAN\b", "INTEGER", sql)
    return sql


def create_tables(db: sqlite3.Connection) -> None:
    """Create the schema from the single source of truth shared with drift."""
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        db.executescript(to_plain_sql(f.read()))
