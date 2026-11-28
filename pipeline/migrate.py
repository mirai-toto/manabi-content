#!/usr/bin/env python3
"""Bring the committed database to the schema in schema/content.drift.

Run from the repo root, after copying a new schema.drift from the app over
schema/content.drift and updating schema/version.txt:
    python3 pipeline/migrate.py

Builds a fresh database from the schema and copies every row across, column
by column: a column both schemas share keeps its values, a new column starts
at its default (null unless the schema says otherwise), and a dropped column
is left behind. Filling a new fact column is the next sync's job; a new
curriculum column, which no sync writes, is filled here (FILL).
"""

import sqlite3

import schema
from committed_db import WORK_PATH, Report, clean_up, install


# How to fill a new column no sync writes, the first time a schema has it.
FILL: dict[tuple[str, str], str] = {
    # Kanji study groups (schema 34): the groups the app cut until then, 20
    # per JLPT level in code point order, so no kanji changes group.
    ("kanjis", "group_index"): (
        "UPDATE kanjis SET group_index = (SELECT (count(*) - 1) / 20 + 1 FROM kanjis k "
        "WHERE k.jlpt_level = kanjis.jlpt_level AND k.id <= kanjis.id)"
    ),
}


def columns(db: sqlite3.Connection, table: str, database: str = "main") -> list[str]:
    return [row[1] for row in db.execute(f"PRAGMA {database}.table_info({table})")]


def main() -> None:
    clean_up()
    try:
        db = sqlite3.connect(WORK_PATH)
        schema.create_tables(db)
        db.execute(f"PRAGMA user_version = {schema.version()}")
        db.execute("ATTACH DATABASE ? AS committed", (schema.DB_PATH,))
        old_version: int = db.execute("PRAGMA committed.user_version").fetchone()[0]

        notes: list[str] = []
        with db:
            tables = [row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )]
            for table in tables:
                old = columns(db, table, "committed")
                if not old:
                    notes.append(f"{table}: new table, empty")
                    continue
                new = columns(db, table)
                shared = [c for c in new if c in old]
                names = ", ".join(shared)
                db.execute(f"INSERT INTO {table} ({names}) SELECT {names} FROM committed.{table}")
                for column in new:
                    if column in old:
                        continue
                    if (table, column) in FILL:
                        db.execute(FILL[(table, column)])
                        notes.append(f"{table}.{column}: new column, filled (migrate.FILL)")
                    else:
                        notes.append(f"{table}.{column}: new column, starts at its default")
                for column in old:
                    if column not in new:
                        notes.append(f"{table}.{column}: dropped")
        db.execute("DETACH DATABASE committed")
        install("migrate", db, Report(f"Schema {old_version} → {schema.version()}", notes))
    finally:
        clean_up()


if __name__ == "__main__":
    main()
