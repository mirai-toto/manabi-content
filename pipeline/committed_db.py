"""Run a sync against the committed database, safely.

The sync works on a copy of db/manabi_do_content.db. The copy is checked with
tools/check.py and only then swapped in, so a sync that breaks a rule leaves
db/ untouched. A copy with the same content as db/ is not swapped in either:
VACUUM lays the pages out differently from one rebuild to the next, and the
file would show as changed in git with nothing changed in it.
"""

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import schema


@dataclass
class Report:
    summary: str
    warnings: list[str] = field(default_factory=list)
    proposals: list[str] = field(default_factory=list)
    """Curriculum changes the sources suggest. Printed, never applied."""
    notes: list[str] = field(default_factory=list)

    def print(self) -> None:
        print(f"\n{self.summary}")
        for note in self.notes:
            print(f"  {note}")
        for warning in self.warnings:
            print(f"  warning: {warning}")
        if self.proposals:
            print(f"\nCurriculum proposals ({len(self.proposals)}), not applied:")
            for proposal in self.proposals:
                print(f"  {proposal}")


WORK_PATH = Path(schema.DB_PATH).with_suffix(".sync.db")


def content_hash(path: str | Path) -> str:
    """A checksum of the database's content: its schema, user_version and
    every row, independent of how the pages lie in the file."""
    h = hashlib.sha256()
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        h.update(str(db.execute("PRAGMA user_version").fetchone()[0]).encode())
        for name, sql in db.execute(
            "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall():
            h.update(f"{name}\0{sql}\0".encode())
            if sql and sql.startswith("CREATE TABLE"):
                width = len(db.execute(f"SELECT * FROM {name} LIMIT 0").description)
                order = ", ".join(str(i) for i in range(1, width + 1))
                for row in db.execute(f"SELECT * FROM {name} ORDER BY {order}"):
                    h.update(repr(row).encode())
    finally:
        db.close()
    return h.hexdigest()


def install(name: str, db: sqlite3.Connection, report: Report) -> None:
    """Compact the work copy `db`, check it, and swap it in for db/.

    Leaves db/ untouched when tools/check.py fails.
    """
    # A rollback journal instead of WAL, so opening the committed file leaves
    # no -wal/-shm beside it; VACUUM keeps it compact after the rewrite.
    db.execute("PRAGMA journal_mode = DELETE")
    db.execute("VACUUM")
    db.close()
    report.print()

    print("\nChecking…")
    check = subprocess.run([sys.executable, "tools/check.py", str(WORK_PATH)], capture_output=True, text=True)
    if check.returncode != 0:
        print(check.stdout)
        sys.exit(f"{name}: the new database breaks a rule; {schema.DB_PATH} is unchanged")
    if content_hash(WORK_PATH) == content_hash(schema.DB_PATH):
        print(f"Done. No content changed; {schema.DB_PATH} is left as it is.")
        return
    os.replace(WORK_PATH, schema.DB_PATH)
    print("Done. Review with: python3 tools/diff.py")


def clean_up() -> None:
    for leftover in (WORK_PATH, Path(f"{WORK_PATH}-wal"), Path(f"{WORK_PATH}-shm")):
        leftover.unlink(missing_ok=True)


def sync_on_copy(name: str, sync: Callable[[sqlite3.Connection], Report]) -> None:
    """Run `sync` in one transaction on a copy of db/, check it, swap it in."""
    shutil.copyfile(schema.DB_PATH, WORK_PATH)
    try:
        db = sqlite3.connect(WORK_PATH)
        with db:
            report = sync(db)
        install(name, db, report)
    finally:
        clean_up()
