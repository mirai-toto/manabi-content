#!/usr/bin/env python3
"""Describe a built database, for the body of a release.

Row counts are the cheapest check that a build went right. Seeing
`vocabulary_entries 8,013 -> 22,610` in a release note catches a bad build
before anyone downloads it.

Run from the repo root:
    python3 pipeline/release_notes.py dist/manabi_do_content.db
    python3 pipeline/release_notes.py dist/new.db --against dist/previous.db
"""

import argparse
import sqlite3
from pathlib import Path

SKIP_PREFIXES: tuple[str, ...] = ("sqlite_",)
"""Internal tables nobody needs to read about."""

USER_TABLES: frozenset[str] = frozenset(
    {
        "srs_cards",
        "progress_entries",
        "grammar_lesson_progress",
        "grammar_lesson_starts",
        "grammar_chapter_unlocks",
    }
)
"""Always empty in a shipped build. Listed only when they are not."""


def counts(db_path: Path) -> dict[str, int]:
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        names: list[str] = [
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            if not row[0].startswith(SKIP_PREFIXES)
        ]
        return {n: db.execute(f"SELECT count(*) FROM '{n}'").fetchone()[0] for n in names}
    finally:
        db.close()


def schema_version(db_path: Path) -> int:
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return int(db.execute("PRAGMA user_version").fetchone()[0])
    finally:
        db.close()


def render(db_path: Path, previous: Path | None) -> str:
    now: dict[str, int] = counts(db_path)
    before: dict[str, int] = counts(previous) if previous else {}
    size_mb: float = db_path.stat().st_size / 1_048_576

    lines: list[str] = []
    lines.append(f"Schema version {schema_version(db_path)} · {size_mb:.1f} MB")
    lines.append("")
    lines.append("| Table | Rows | Change |" if before else "| Table | Rows |")
    lines.append("| --- | ---: | ---: |" if before else "| --- | ---: |")

    warnings: list[str] = []
    for name in sorted(set(now) | set(before)):
        new: int = now.get(name, 0)
        old: int = before.get(name, 0)
        if name in USER_TABLES and new == 0 and old == 0:
            continue
        if name in USER_TABLES and new > 0:
            warnings.append(f"`{name}` holds {new:,} rows. A shipped build must be empty here.")
        if before:
            delta: int = new - old
            mark: str = "new" if name not in before else ("gone" if name not in now else f"{delta:+,}")
            if delta == 0 and name in before:
                mark = "-"
            lines.append(f"| {name} | {new:,} | {mark} |")
        else:
            lines.append(f"| {name} | {new:,} |")

    if warnings:
        lines.append("")
        lines.append("**Check before publishing**")
        lines.extend(f"- {w}" for w in warnings)

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render release notes for a built database.")
    parser.add_argument("database", type=Path)
    parser.add_argument("--against", type=Path, default=None, help="Previous database to compare")
    args = parser.parse_args()

    if not args.database.exists():
        raise SystemExit(f"no database at {args.database}")
    previous: Path | None = args.against if args.against and args.against.exists() else None
    print(render(args.database, previous))


if __name__ == "__main__":
    main()
