"""Browse by content, the way the app shows it: kana in their rows, kanji by
JLPT level in their stored groups (any size), words by level in groups of 30,
grammar by level and chapter."""

import json
import sqlite3
from dataclasses import dataclass

JLPT: list[str] = ["N5", "N4", "N3", "N2", "N1"]
GRAMMAR_LEVELS: list[tuple[str, str]] = [
    ("basics", "Basics"), ("N5", "N5"), ("N4", "N4"), ("N3", "N3"), ("N2", "N2"), ("N1", "N1"),
]


def counts(db: sqlite3.Connection) -> dict[str, int]:
    def one(sql: str) -> int:
        return db.execute(sql).fetchone()[0]
    return {
        "kana": one("SELECT count(*) FROM kanas"),
        "kanji": one("SELECT count(*) FROM kanjis"),
        "vocabulary": one("SELECT count(*) FROM vocabulary_entries"),
        "grammar": one("SELECT count(*) FROM grammar_lessons WHERE locale = 'en'"),
        "sentences": one("SELECT count(*) FROM sentences"),
    }


def kana(db: sqlite3.Connection) -> dict[str, dict[str, list[list[sqlite3.Row | None]]]]:
    """Script → gojuuon or dakuten → rows of five slots, a gap as None."""
    found: dict[str, dict[str, dict[str, list[sqlite3.Row | None]]]] = {}
    for row in db.execute("SELECT * FROM kanas ORDER BY id"):
        rows = found.setdefault(row["type"], {}).setdefault(row["kana_group"], {})
        slots = rows.setdefault(row["row"], [None] * 5)
        if row["slot"] < 5:
            slots[row["slot"]] = row
        else:
            slots.append(row)
    return {script: {group: list(rows.values()) for group, rows in groups.items()}
            for script, groups in found.items()}


def kanji_level(db: sqlite3.Connection, level: str) -> list[list[sqlite3.Row]]:
    """The level's kanji in the app's order, by stored group, then code point."""
    groups: dict[int, list[sqlite3.Row]] = {}
    for row in db.execute(
        "SELECT character, meaning, on_reading, kun_reading, group_index FROM kanjis WHERE jlpt_level = ? "
        "ORDER BY group_index, id", (level,)
    ):
        groups.setdefault(row["group_index"], []).append(row)
    return list(groups.values())


def kanji_levels(db: sqlite3.Connection) -> dict[str, int]:
    found = dict(db.execute("SELECT jlpt_level, count(*) FROM kanjis GROUP BY 1").fetchall())
    return {level: found.get(level, 0) for level in JLPT}


def vocabulary_levels(db: sqlite3.Connection) -> dict[int, int]:
    return dict(db.execute("SELECT vocabulary_level, count(*) FROM vocabulary_entries GROUP BY 1 ORDER BY 1"))


def vocabulary_groups(db: sqlite3.Connection, level: int) -> list[dict]:
    """The level's groups, each with its share and a peek at its first words."""
    groups: list[dict] = []
    for g in db.execute(
        "SELECT group_index, word_count, corpus_share FROM coverage_groups WHERE vocabulary_level = ? ORDER BY 1",
        (level,),
    ):
        words = [r[0] for r in db.execute(
            "SELECT word FROM vocabulary_entries WHERE vocabulary_level = ? AND group_index = ? "
            "ORDER BY difficulty, word LIMIT 6", (level, g["group_index"]))]
        groups.append({"index": g["group_index"], "count": g["word_count"], "share": g["corpus_share"],
                       "peek": words})
    return groups


def vocabulary_group(db: sqlite3.Connection, level: int, group: int) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT jmdict_id, word, reading, meaning, part_of_speech, difficulty, "
        "(SELECT count(*) FROM sentences s WHERE s.vocabulary_id = v.id) AS sentences "
        "FROM vocabulary_entries v WHERE vocabulary_level = ? AND group_index = ? ORDER BY difficulty, word",
        (level, group),
    ).fetchall()


@dataclass
class Chapter:
    name: str
    lessons: list[sqlite3.Row]


@dataclass
class Theme:
    name: str
    chapters: list[Chapter]


def grammar_level(db: sqlite3.Connection, level: str) -> list[Theme]:
    """The level's themes, chapters and lessons in the app's order."""
    themes: list[Theme] = []
    exercises = dict(db.execute("SELECT lesson_path, count(*) FROM grammar_exercises GROUP BY 1").fetchall())
    for row in db.execute(
        "SELECT path, theme_name, chapter, title, "
        "(SELECT group_concat(locale, ' ') FROM grammar_lessons o WHERE o.path = g.path) AS locales "
        "FROM grammar_lessons g WHERE locale = 'en' AND level = ? ORDER BY id", (level,)
    ):
        if not themes or themes[-1].name != row["theme_name"]:
            themes.append(Theme(row["theme_name"], []))
        chapters = themes[-1].chapters
        if not chapters or chapters[-1].name != row["chapter"]:
            chapters.append(Chapter(row["chapter"], []))
        chapters[-1].lessons.append({**dict(row), "exercises": exercises.get(row["path"], 0)})
    return themes


def grammar_level_counts(db: sqlite3.Connection) -> dict[str, int]:
    found = dict(db.execute("SELECT level, count(*) FROM grammar_lessons WHERE locale = 'en' GROUP BY 1").fetchall())
    return {key: found.get(key, 0) for key, _ in GRAMMAR_LEVELS}


def lesson(db: sqlite3.Connection, path: str, locale: str) -> dict | None:
    row = db.execute("SELECT * FROM grammar_lessons WHERE path = ? AND locale = ?", (path, locale)).fetchone()
    if row is None:
        return None
    locales = [r[0] for r in db.execute(
        "SELECT locale FROM grammar_lessons WHERE path = ? ORDER BY locale <> 'en', locale", (path,))]
    siblings = [r[0] for r in db.execute(
        "SELECT path FROM grammar_lessons WHERE locale = 'en' AND level = ? ORDER BY id", (row["level"],))]
    at = siblings.index(path) if path in siblings else -1
    exercises = [json.loads(r[0]) for r in db.execute(
        "SELECT data_json FROM grammar_exercises WHERE lesson_path = ? ORDER BY order_index", (path,))]
    return {
        "row": row, "blocks": json.loads(row["blocks_json"]), "locales": locales, "exercises": exercises,
        "previous": siblings[at - 1] if at > 0 else None,
        "next": siblings[at + 1] if 0 <= at < len(siblings) - 1 else None,
    }
