#!/usr/bin/env python3
"""Load the authored content (kana, grammar and sense labels) from content/ into
the committed database.

Run from the repo root:
    python3 pipeline/load_authored.py

These tables are ours entirely: kana.json, the grammar lesson files and
sense_labels.json are edited by hand and reviewed in pull requests. Each run replaces the tables
from the files. Ids restart at 1 in file order, as they did when a build
created them, so an unchanged file gives the same rows.
"""

import json
import os
import sqlite3

from committed_db import Report, sync_on_copy

GRAMMAR_ROOT = "content/grammar"
TABLES: list[str] = ["kanas", "grammar_lessons", "grammar_exercises", "sense_labels"]
SENSE_LABELS_PATH = "content/sense_labels.json"
LABEL_LOCALES: tuple[str, ...] = ("en", "fr", "de")
"""The app's languages. Every label has a text in each."""


def read_sense_labels() -> dict[str, dict]:
    """content/sense_labels.json: code → {group, en, fr, de}, each language
    {short, long}: the pill's abbreviation and the name a press shows."""
    with open(SENSE_LABELS_PATH, encoding="utf-8") as f:
        return json.load(f)


def insert_sense_labels(db: sqlite3.Connection) -> int:
    rows = [
        (code, locale, texts[locale]["long"], texts[locale]["short"])
        for code, texts in read_sense_labels().items()
        for locale in LABEL_LOCALES
        if locale in texts
    ]
    db.executemany("INSERT INTO sense_labels (code, locale, label, short) VALUES (?, ?, ?, ?)", rows)
    return len({row[0] for row in rows})


def insert_kana(db: sqlite3.Connection) -> int:
    path = "content/characters/kana.json"
    with open(path, encoding="utf-8") as f:
        d = json.load(f)

    rows = []
    for type_ in ("hiragana", "katakana"):
        for kana_row in d[type_]:
            label = kana_row["label"]
            group = kana_row["group"]
            for slot, entry in enumerate(kana_row["entries"]):
                if entry is None:
                    continue
                rows.append((entry["kana"], entry["romaji"], type_, label, group, slot))

    db.executemany(
        "INSERT INTO kanas (character, romaji, type, row, kana_group, slot) VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def _locale_str(value: str | dict, locale: str) -> str:
    """Resolve a plain string or locale-map {"en": ..., "fr": ...} to a string."""
    if isinstance(value, dict):
        return value.get(locale, value["en"])
    return value


def _open_lesson(path: str, locale: str):
    """Open a locale-specific lesson file. Returns None for non-'en' locales with no translation."""
    locale_file = os.path.join(GRAMMAR_ROOT, f"{path}.{locale}.json")
    if os.path.exists(locale_file):
        return open(locale_file, encoding="utf-8")
    if locale == "en":
        return open(os.path.join(GRAMMAR_ROOT, f"{path}.en.json"), encoding="utf-8")
    return None


def _walk_grammar_index(
    index_path: str, locale: str = "en"
) -> list[tuple[str, str, str, str, str, str, int, int]]:
    """Recursively walk grammar index files.

    Returns (theme_name, theme_description, chapter_title, lesson_path, lesson_title, blocks_json, order_index, difficulty)
    for every lesson reachable from index_path.
    """
    results: list[tuple[str, str, str, str, str, str, int, int]] = []

    def _walk_lessons(path: str, theme: str, theme_desc: str, chapter: str) -> None:
        with open(os.path.join(GRAMMAR_ROOT, path), encoding="utf-8") as f:
            node = json.load(f)
        for i, item in enumerate(node["items"]):
            f = _open_lesson(item["path"], locale)
            if f is None:
                continue
            with f:
                lesson = json.load(f)
            blocks_json = json.dumps(lesson["blocks"], ensure_ascii=False)
            difficulty = int(item.get("difficulty", 1))
            results.append((theme, theme_desc, chapter, item["path"], lesson["title"], blocks_json, i, difficulty))

    with open(os.path.join(GRAMMAR_ROOT, index_path), encoding="utf-8") as f:
        root = json.load(f)

    if root["type"] == "themes":
        for theme_item in root["items"]:
            theme = _locale_str(theme_item["title"], locale)
            theme_desc = _locale_str(theme_item.get("description", ""), locale)
            for chapter_item in theme_item["chapters"]:
                chapter = _locale_str(chapter_item["title"], locale)
                _walk_lessons(chapter_item["path"], theme, theme_desc, chapter)
    else:
        # Flat chapters format — no theme
        for chapter_item in root["items"]:
            chapter = _locale_str(chapter_item["title"], locale)
            _walk_lessons(chapter_item["path"], "", "", chapter)

    return results


def discover_grammar_locales() -> list[str]:
    """Locales that have at least one translated lesson file, 'en' first."""
    locales: set[str] = set()
    for _dirpath, _dirs, filenames in os.walk(GRAMMAR_ROOT):
        for name in filenames:
            parts = name.split(".")
            # lesson files are <stem>.<locale>.json; skip index.json and *.exercises.json
            if len(parts) == 3 and parts[2] == "json" and parts[1] != "exercises":
                locales.add(parts[1])
    return ["en"] + sorted(locales - {"en"})


def insert_grammar(db: sqlite3.Connection, locale: str = "en") -> int:
    with open(os.path.join(GRAMMAR_ROOT, "levels.json"), encoding="utf-8") as f:
        levels = json.load(f)

    total = 0
    for level in levels:
        for theme, theme_desc, chapter, path, title, blocks_json, order_index, difficulty in _walk_grammar_index(
            level["path"], locale
        ):
            db.execute(
                "INSERT INTO grammar_lessons (locale, level, path, theme_name, theme_description, chapter, title, blocks_json, order_index, difficulty)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (locale, level["id"], path, theme, theme_desc, chapter, title, blocks_json, order_index, difficulty),
            )
            total += 1
    return total


def insert_grammar_exercises(db: sqlite3.Connection) -> int:
    """Walk all *.exercises.json files under GRAMMAR_ROOT (excluding basics/) and insert rows."""
    total = 0
    for dirpath, _dirs, filenames in os.walk(GRAMMAR_ROOT):
        # Skip basics — no exercises for reference-level content
        rel_dir = os.path.relpath(dirpath, GRAMMAR_ROOT)
        if rel_dir == "basics" or rel_dir.startswith("basics" + os.sep):
            continue
        for filename in sorted(filenames):
            if not filename.endswith(".exercises.json"):
                continue
            filepath = os.path.join(dirpath, filename)
            with open(filepath, encoding="utf-8") as f:
                data = json.load(f)
            # Derive lesson_path: strip GRAMMAR_ROOT prefix and .exercises.json suffix
            rel_path = os.path.relpath(filepath, GRAMMAR_ROOT)
            lesson_path = rel_path[: -len(".exercises.json")].replace(os.sep, "/")
            for order_index, exercise in enumerate(data.get("exercises", [])):
                db.execute(
                    "INSERT INTO grammar_exercises (lesson_path, order_index, type, data_json)"
                    " VALUES (?, ?, ?, ?)",
                    (
                        lesson_path,
                        order_index,
                        exercise["type"],
                        json.dumps(exercise, ensure_ascii=False),
                    ),
                )
                total += 1
    return total


def load(db: sqlite3.Connection) -> Report:
    for table in TABLES:
        db.execute(f"DELETE FROM {table}")
    db.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({', '.join('?' * len(TABLES))})", TABLES)

    kana = insert_kana(db)
    lessons = {locale: insert_grammar(db, locale) for locale in discover_grammar_locales()}
    exercises = insert_grammar_exercises(db)
    labels = insert_sense_labels(db)
    per_locale = ", ".join(f"{count} {locale}" for locale, count in lessons.items())
    return Report(f"Authored: {kana} kana, grammar lessons {per_locale}, {exercises} exercises, {labels} sense labels")


def main() -> None:
    sync_on_copy("load_authored", load)


if __name__ == "__main__":
    main()
