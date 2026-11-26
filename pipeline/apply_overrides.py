#!/usr/bin/env python3
"""Apply content/overrides/ to the committed database, without a sync.

Run from the repo root:
    python3 pipeline/apply_overrides.py

For a correction just written: the syncs apply the same files after every
run, but a sentence sync takes minutes. This applies all three files in
seconds, on a copy checked by tools/check.py like any sync. Deleting an
override needs the owning sync instead, which writes the source's value back.
"""

import sqlite3

import overrides
import sync_vocabulary
import vocabulary_rules
from committed_db import Report, sync_on_copy


def apply(db: sqlite3.Connection) -> Report:
    notes: list[str] = overrides.apply(db, "kanji", after_sync=False)
    taught: set[int] = set(vocabulary_rules.kanji_grades(db))
    notes += sync_vocabulary.apply_overrides(db, taught, after_sync=False)
    notes += overrides.apply(db, "sentences", after_sync=False)
    return Report(f"Overrides: {len(notes)} applied", notes=notes)


def main() -> None:
    sync_on_copy("apply_overrides", apply)


if __name__ == "__main__":
    main()
