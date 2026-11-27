#!/usr/bin/env python3
"""What changed between two content databases, in words a person can review.

Run from the repo root:
    python3 tools/diff.py                     # committed db/ (HEAD) against the working copy
    python3 tools/diff.py other.db            # db/manabi_do_content.db against another file
    python3 tools/diff.py old.db new.db       # any two files
    python3 tools/diff.py --all ...           # list every change, not a sample

Rows are matched on stable keys, never on row ids, which move between builds:
a word on its JMdict id, a kanji on its code point, a sentence on its Tatoeba
id and the word it illustrates, a lesson on its path. Without that, one inserted word
would shift every id after it and the whole table would read as changed.

Prints Markdown, so the same output works in a terminal and in a release note.
"""

import argparse
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

DB = "db/manabi_do_content.db"
SAMPLE = 10

Row = tuple


class Report:
    def __init__(self, show_all: bool) -> None:
        self.show_all = show_all
        self.lines: list[str] = []
        self.changes = 0

    def section(self, title: str) -> None:
        self.lines += ["", f"## {title}", ""]

    def items(self, label: str, rows: list[str]) -> None:
        if not rows:
            return
        self.changes += len(rows)
        self.lines.append(f"**{label}: {len(rows):,}**")
        shown = rows if self.show_all else rows[:SAMPLE]
        self.lines += [f"- {r}" for r in shown]
        if len(rows) > len(shown):
            self.lines.append(f"- … and {len(rows) - len(shown):,} more (`--all` lists them)")
        self.lines.append("")

    def text(self, line: str) -> None:
        self.lines.append(line)


def _changed(old: str, new: str, width: int = 50) -> str:
    """`"old" → "new"`, cut to where they differ.

    Cutting both to their first characters hid a gloss added at the end: 思う
    read the same on both sides. The shared start and end are elided instead,
    keeping a little context before the change.
    """
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while suffix < min(len(old), len(new)) - prefix and old[-1 - suffix] == new[-1 - suffix]:
        suffix += 1
    start = max(0, prefix - 15)
    lead = "…" if start else ""
    trail = "…" if suffix else ""

    def cut(text: str) -> str:
        middle = text[start:len(text) - suffix]
        if len(middle) > width:
            return f'"{lead}{middle[:width]}…"'
        return f'"{lead}{middle}{trail}"'

    return f"{cut(old)} → {cut(new)}"


def _q(db: sqlite3.Connection, sql: str) -> list[Row]:
    return db.execute(sql).fetchall()


def _keyed(db: sqlite3.Connection, schema: str, sql: str) -> dict:
    """{key: rest} from a query whose first column is the key."""
    return {r[0]: r[1:] for r in _q(db, sql.format(s=schema))}


def _added_removed(old: dict, new: dict) -> tuple[list, list]:
    return sorted(new.keys() - old.keys()), sorted(old.keys() - new.keys())


def summary(db: sqlite3.Connection, r: Report) -> None:
    r.section("Summary")
    v_old = _q(db, "PRAGMA old.user_version")[0][0]
    v_new = _q(db, "PRAGMA new.user_version")[0][0]
    if v_old != v_new:
        r.text(f"**Schema {v_old} → {v_new}**")
        r.text("")
    tables = sorted(
        {t for (t,) in _q(db, "SELECT name FROM old.sqlite_master WHERE type='table'")}
        | {t for (t,) in _q(db, "SELECT name FROM new.sqlite_master WHERE type='table'")}
    )
    r.text("| Table | Before | After | Change |")
    r.text("| --- | ---: | ---: | ---: |")
    for t in tables:
        if t.startswith("sqlite_"):
            continue
        counts = []
        for schema in ("old", "new"):
            exists = _q(db, f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='{t}'")
            counts.append(_q(db, f'SELECT count(*) FROM {schema}."{t}"')[0][0] if exists else 0)
        before, after = counts
        if before == after == 0:
            continue
        delta = after - before
        r.text(f"| {t} | {before:,} | {after:,} | {f'{delta:+,}' if delta else '-'} |")


def words(db: sqlite3.Connection, r: Report) -> None:
    sql = (
        "SELECT jmdict_id, word, reading, vocabulary_level, group_index, meaning, part_of_speech "
        "FROM {s}.vocabulary_entries"
    )
    old, new = _keyed(db, "old", sql), _keyed(db, "new", sql)
    added, removed = _added_removed(old, new)
    both = sorted(old.keys() & new.keys(), key=lambda k: (new[k][2], new[k][3]))

    r.section("Words")
    r.items("Added", [f"{new[k][0]} 【{new[k][1]}】 level {new[k][2]} group {new[k][3]}: {new[k][4][:60]}" for k in added])
    r.items("Removed", [f"{old[k][0]} 【{old[k][1]}】 was level {old[k][2]} group {old[k][3]}" for k in removed])
    r.items("Spelling changed", [
        f"{old[k][0]} 【{old[k][1]}】 → {new[k][0]} 【{new[k][1]}】"
        for k in both if old[k][:2] != new[k][:2]
    ])
    r.items("Moved level", [
        f"{new[k][0]}: level {old[k][2]} → {new[k][2]}" for k in both if old[k][2] != new[k][2]
    ])
    r.items("Moved group within its level", [
        f"{new[k][0]}: level {new[k][2]} group {old[k][3]} → {new[k][3]}"
        for k in both if old[k][2] == new[k][2] and old[k][3] != new[k][3]
    ])
    r.items("English meaning changed", [
        f"{new[k][0]}: {_changed(old[k][4], new[k][4])}" for k in both if old[k][4] != new[k][4]
    ])
    r.items("Part of speech changed", [
        f"{new[k][0]}: {old[k][5]} → {new[k][5]}" for k in both if old[k][5] != new[k][5]
    ])

    def sense_sql(schema: str) -> str:
        # Schema 31 renamed `kind` (vt or vi) to `labels`; a diff across the
        # change compares one against the other, so vt and vi stay unchanged.
        columns = {r[1] for r in _q(db, f"PRAGMA {schema}.table_info(vocabulary_senses)")}
        labels = "labels" if "labels" in columns else "kind"
        return (
            f"SELECT v.jmdict_id || ' ' || s.locale, group_concat(s.glosses || '|' || s.note || '|' || s.{labels}, ' / ') "
            "FROM (SELECT * FROM {s}.vocabulary_senses ORDER BY vocabulary_id, locale, position) s "
            "JOIN {s}.vocabulary_entries v ON v.id = s.vocabulary_id GROUP BY 1"
        )

    s_old, s_new = _keyed(db, "old", sense_sql("old")), _keyed(db, "new", sense_sql("new"))
    changed: dict[str, list[str]] = {}
    for key in sorted(s_old.keys() | s_new.keys()):
        if s_old.get(key) != s_new.get(key):
            jmdict_id, locale = key.split(" ")
            changed.setdefault(jmdict_id, []).append(locale)
    shared = [k for k in changed if k in old and k in new]
    r.items("Senses changed", [f"{new[k][0]}: {', '.join(changed[k])}" for k in shared])


def kanji(db: sqlite3.Connection, r: Report) -> None:
    sql = "SELECT id, character, jlpt_level, meaning, on_reading, kun_reading, grade, freq, svg FROM {s}.kanjis"
    old, new = _keyed(db, "old", sql), _keyed(db, "new", sql)
    added, removed = _added_removed(old, new)
    both = sorted(old.keys() & new.keys())

    r.section("Kanji")
    r.items("Added", [f"{new[k][0]} {new[k][1]}: {new[k][2][:50]}" for k in added])
    r.items("Removed", [f"{old[k][0]} was {old[k][1]}" for k in removed])
    r.items("JLPT level changed", [f"{new[k][0]}: {old[k][1]} → {new[k][1]}" for k in both if old[k][1] != new[k][1]])
    r.items("Meaning changed", [
        f"{new[k][0]}: {_changed(old[k][2], new[k][2])}" for k in both if old[k][2] != new[k][2]
    ])
    r.items("Readings changed", [
        f"{new[k][0]}: {old[k][3]} / {old[k][4]} → {new[k][3]} / {new[k][4]}"
        for k in both if old[k][3:5] != new[k][3:5]
    ])
    r.items("Grade or frequency changed", [
        f"{new[k][0]}: grade {old[k][5]} → {new[k][5]}, freq {old[k][6]} → {new[k][6]}"
        for k in both if old[k][5:7] != new[k][5:7]
    ])
    r.items("Stroke drawing changed", [new[k][0] for k in both if old[k][7] != new[k][7]])


def _has_tatoeba_ids(db: sqlite3.Connection, schema: str) -> bool:
    """Whether every sentence in `schema` carries its Tatoeba id (schema 30 on,
    once synced)."""
    if "tatoeba_id" not in [row[1] for row in _q(db, f"PRAGMA {schema}.table_info(sentences)")]:
        return False
    return _q(db, f"SELECT count(*) FROM {schema}.sentences WHERE tatoeba_id IS NULL")[0][0] == 0


def sentences(db: sqlite3.Connection, r: Report) -> None:
    # A sentence is its Tatoeba id plus the word it illustrates. A database
    # from before schema 30 has no id, so then both sides fall back to the text.
    by_id = _has_tatoeba_ids(db, "old") and _has_tatoeba_ids(db, "new")
    key = "s.tatoeba_id" if by_id else "s.japanese"
    sql = (
        f"SELECT v.jmdict_id || ' ' || {key}, v.word, s.japanese, s.furigana, "
        "(SELECT group_concat(t.locale || ':' || t.translation, ' | ') FROM "
        " (SELECT * FROM {s}.sentence_translations ORDER BY locale) t WHERE t.sentence_id = s.id) "
        "FROM {s}.sentences s JOIN {s}.vocabulary_entries v ON v.id = s.vocabulary_id"
    )
    old, new = _keyed(db, "old", sql), _keyed(db, "new", sql)
    added, removed = _added_removed(old, new)
    both = sorted(old.keys() & new.keys())

    r.section("Sentences")
    r.items("Added", [f"{new[k][0]}: {new[k][1]}" for k in added])
    r.items("Removed", [f"{old[k][0]}: {old[k][1]}" for k in removed])
    r.items("Text changed", [
        f"{new[k][0]}: {_changed(old[k][1], new[k][1])}" for k in both if old[k][1] != new[k][1]
    ])
    r.items("Furigana changed", [f"{new[k][1]}: {old[k][2]} → {new[k][2]}" for k in both if old[k][2] != new[k][2]])
    r.items("Translations changed", [f"{new[k][1]}" for k in both if old[k][3] != new[k][3]])


def grammar(db: sqlite3.Connection, r: Report) -> None:
    sql = "SELECT path || ' (' || locale || ')', title, blocks_json, chapter, order_index FROM {s}.grammar_lessons"
    old, new = _keyed(db, "old", sql), _keyed(db, "new", sql)
    added, removed = _added_removed(old, new)
    both = sorted(old.keys() & new.keys())

    r.section("Grammar")
    r.items("Lessons added", [f"{k}: {new[k][0]}" for k in added])
    r.items("Lessons removed", [f"{k}: {old[k][0]}" for k in removed])
    r.items("Lessons changed", [f"{k}" for k in both if old[k] != new[k]])

    ex_sql = "SELECT lesson_path || ' #' || order_index, type, data_json FROM {s}.grammar_exercises"
    e_old, e_new = _keyed(db, "old", ex_sql), _keyed(db, "new", ex_sql)
    e_added, e_removed = _added_removed(e_old, e_new)
    r.items("Exercises added", e_added)
    r.items("Exercises removed", e_removed)
    r.items("Exercises changed", [k for k in sorted(e_old.keys() & e_new.keys()) if e_old[k] != e_new[k]])


def kana(db: sqlite3.Connection, r: Report) -> None:
    sql = "SELECT character, romaji, type, \"row\", kana_group, slot FROM {s}.kanas"
    old, new = _keyed(db, "old", sql), _keyed(db, "new", sql)
    added, removed = _added_removed(old, new)
    r.section("Kana")
    r.items("Added", added)
    r.items("Removed", removed)
    r.items("Changed", [k for k in sorted(old.keys() & new.keys()) if old[k] != new[k]])


def coverage(db: sqlite3.Connection, r: Report) -> None:
    sql = "SELECT vocabulary_level || '/' || group_index, word_count, corpus_share FROM {s}.coverage_groups"
    old, new = _keyed(db, "old", sql), _keyed(db, "new", sql)
    added, removed = _added_removed(old, new)
    r.section("Coverage")
    r.items("Groups added (level/group)", added)
    r.items("Groups removed (level/group)", removed)
    r.items("Share changed", [
        f"level/group {k}: {old[k][1]:.4%} → {new[k][1]:.4%}"
        for k in sorted(old.keys() & new.keys()) if abs(old[k][1] - new[k][1]) > 1e-9
    ])


def report(old_path: str, new_path: str, show_all: bool) -> str:
    # URI mode, so the attached files open read-only.
    db = sqlite3.connect("file::memory:", uri=True)
    db.execute("ATTACH DATABASE ? AS old", (f"file:{old_path}?mode=ro",))
    db.execute("ATTACH DATABASE ? AS new", (f"file:{new_path}?mode=ro",))
    r = Report(show_all)
    r.text(f"# Content changes\n\n`{old_path}` → `{new_path}`")
    summary(db, r)
    for part in (words, kanji, sentences, grammar, kana, coverage):
        before = r.changes
        part(db, r)
        if r.changes == before:
            r.text("No changes.")
    return "\n".join(r.lines).strip() + "\n"


def _committed_copy(tmp: Path) -> str:
    """The database as committed at HEAD, written to a temporary file."""
    out = tmp / "head.db"
    blob = subprocess.run(["git", "show", f"HEAD:{DB}"], capture_output=True, check=True).stdout
    out.write_bytes(blob)
    return str(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare two content databases.")
    parser.add_argument("files", nargs="*", help="none: HEAD vs working db/; one: db/ vs it; two: old new")
    parser.add_argument("--all", action="store_true", help="list every change instead of a sample")
    args = parser.parse_args()

    if len(args.files) > 2:
        sys.exit("diff: give at most two databases")
    for f in args.files:
        if not Path(f).exists():
            sys.exit(f"diff: {f} does not exist")

    with tempfile.TemporaryDirectory() as tmp:
        if len(args.files) == 2:
            old, new = args.files
        elif len(args.files) == 1:
            old, new = DB, args.files[0]
        else:
            old, new = _committed_copy(Path(tmp)), DB
        print(report(old, new, args.all), end="")


if __name__ == "__main__":
    main()
