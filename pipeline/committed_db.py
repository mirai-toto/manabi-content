"""Run a sync against the committed database, safely.

The sync works on a copy of db/manabi_do_content.db. The copy is checked with
tools/check.py and only then swapped in, so a sync that breaks a rule leaves
db/ untouched.
"""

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

    def print(self) -> None:
        print(f"\n{self.summary}")
        for warning in self.warnings:
            print(f"  warning: {warning}")
        if self.proposals:
            print(f"\nCurriculum proposals ({len(self.proposals)}), not applied:")
            for proposal in self.proposals:
                print(f"  {proposal}")


def sync_on_copy(name: str, sync: Callable[[sqlite3.Connection], Report]) -> None:
    """Run `sync` in one transaction on a copy of db/, check it, swap it in."""
    db_path = Path(schema.DB_PATH)
    work = db_path.with_suffix(".sync.db")
    shutil.copyfile(db_path, work)
    try:
        db = sqlite3.connect(work)
        with db:
            report = sync(db)
        # A rollback journal instead of WAL, so opening the committed file
        # leaves no -wal/-shm beside it; VACUUM keeps it compact after the
        # rewrite.
        db.execute("PRAGMA journal_mode = DELETE")
        db.execute("VACUUM")
        db.close()
        report.print()

        print("\nChecking…")
        check = subprocess.run([sys.executable, "tools/check.py", str(work)], capture_output=True, text=True)
        if check.returncode != 0:
            print(check.stdout)
            sys.exit(f"{name}: the synced database breaks a rule; {db_path} is unchanged")
        os.replace(work, db_path)
        print("Done. Review with: python3 tools/diff.py")
    finally:
        for leftover in (work, Path(f"{work}-wal"), Path(f"{work}-shm")):
            leftover.unlink(missing_ok=True)
