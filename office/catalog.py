"""Browse by content, the way the app shows it: kana in their rows, kanji by
JLPT level in their stored groups (any size), words by level in groups of 30,
grammar by level and chapter."""

import json
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from levels import JLPT  # noqa: E402

GRAMMAR_LEVELS: list[tuple[str, str]] = [
    ("basics", "Basics"), *((level, level) for level in JLPT),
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


def kana(db: sqlite3.Connection) -> dict[str, dict[str, list[tuple[str, list[sqlite3.Row | None]]]]]:
    """Script → gojuuon or dakuten → (row label, its five slots), a gap as None."""
    found: dict[str, dict[str, dict[str, list[sqlite3.Row | None]]]] = {}
    for row in db.execute("SELECT * FROM kanas ORDER BY id"):
        rows = found.setdefault(row["type"], {}).setdefault(row["kana_group"], {})
        slots = rows.setdefault(row["row"], [None] * 5)
        if row["slot"] < 5:
            slots[row["slot"]] = row
        else:
            slots.append(row)
    return {script: {group: list(rows.items()) for group, rows in groups.items()}
            for script, groups in found.items()}


def kana_one(db: sqlite3.Connection, character: str) -> dict | None:
    """A kana, and its twin: the other script's kana in the same place."""
    row = db.execute("SELECT * FROM kanas WHERE character = ?", (character,)).fetchone()
    if row is None:
        return None
    twin = db.execute(
        "SELECT * FROM kanas WHERE type <> ? AND kana_group = ? AND row = ? AND slot = ?",
        (row["type"], row["kana_group"], row["row"], row["slot"])).fetchone()
    neighbours = db.execute("SELECT * FROM kanas WHERE type = ? AND kana_group = ? AND row = ? ORDER BY slot",
                            (row["type"], row["kana_group"], row["row"])).fetchall()
    return {"row": row, "twin": twin, "neighbours": neighbours}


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


def sentence_levels(db: sqlite3.Connection) -> dict[int, int]:
    """Distinct sentences per vocabulary level, by the level of the word they
    illustrate."""
    return dict(db.execute(
        "SELECT v.vocabulary_level, count(DISTINCT s.tatoeba_id) FROM sentences s "
        "JOIN vocabulary_entries v ON v.id = s.vocabulary_id GROUP BY 1 ORDER BY 1"
    ))


def sentence_groups(db: sqlite3.Connection, level: int) -> list[dict]:
    """The level's word groups, each with its sentence count and how many of its
    words have none."""
    return [
        {"index": index, "sentences": sentences, "words": words, "without": without}
        for index, sentences, words, without in db.execute(
            "SELECT v.group_index, count(DISTINCT s.tatoeba_id), count(DISTINCT v.id), "
            "count(DISTINCT v.id) - count(DISTINCT s.vocabulary_id) "
            "FROM vocabulary_entries v LEFT JOIN sentences s ON s.vocabulary_id = v.id "
            "WHERE v.vocabulary_level = ? GROUP BY 1 ORDER BY 1", (level,))
    ]


def sentence_group(db: sqlite3.Connection, level: int, group: int, corrected: set[int]) -> list[dict]:
    """Each word of the group, in study order, with its sentences."""
    words: list[dict] = []
    for word in db.execute(
        "SELECT id, jmdict_id, word, reading FROM vocabulary_entries WHERE vocabulary_level = ? AND group_index = ? "
        "ORDER BY difficulty, word", (level, group)
    ):
        sentences = [
            {"tatoeba_id": tatoeba_id, "furigana": furigana, "english": english, "corrected": tatoeba_id in corrected}
            for tatoeba_id, furigana, english in db.execute(
                "SELECT s.tatoeba_id, s.furigana, t.translation FROM sentences s "
                "LEFT JOIN sentence_translations t ON t.sentence_id = s.id AND t.locale = 'eng' "
                "WHERE s.vocabulary_id = ? ORDER BY s.id", (word["id"],))
        ]
        words.append({"word": word, "sentences": sentences})
    return words


# Ways to review sentences across levels: name, title, the query for their
# Tatoeba ids (None: the corrected ones, which live in content/overrides/).
SENTENCE_FILTERS: dict[str, tuple[str, str | None]] = {
    "corrected": ("Corrected", None),
    "no-french": ("No French translation", "SELECT DISTINCT tatoeba_id FROM sentences s WHERE NOT EXISTS "
                  "(SELECT 1 FROM sentence_translations t WHERE t.sentence_id = s.id AND t.locale = 'fra')"),
    "no-german": ("No German translation", "SELECT DISTINCT tatoeba_id FROM sentences s WHERE NOT EXISTS "
                  "(SELECT 1 FROM sentence_translations t WHERE t.sentence_id = s.id AND t.locale = 'deu')"),
    "no-words": ("No taught word found", "SELECT DISTINCT tatoeba_id FROM sentences WHERE tatoeba_id NOT IN "
                 "(SELECT tatoeba_id FROM sentence_words)"),
}


def sentence_filter_ids(db: sqlite3.Connection, name: str, corrected: set[int]) -> list[int]:
    query = SENTENCE_FILTERS[name][1]
    if query is None:
        return sorted(corrected)
    return [tatoeba_id for (tatoeba_id,) in db.execute(query + " ORDER BY 1")]


def sentence_rows(db: sqlite3.Connection, tatoeba_ids: list[int], corrected: set[int]) -> list[dict]:
    """Sentences by Tatoeba id, with the word each illustrates and its English."""
    found: list[dict] = []
    for tatoeba_id in tatoeba_ids:
        row = db.execute(
            "SELECT s.furigana, t.translation, v.word, v.jmdict_id FROM sentences s "
            "JOIN vocabulary_entries v ON v.id = s.vocabulary_id "
            "LEFT JOIN sentence_translations t ON t.sentence_id = s.id AND t.locale = 'eng' "
            "WHERE s.tatoeba_id = ? LIMIT 1", (tatoeba_id,)).fetchone()
        if row:
            found.append({"tatoeba_id": tatoeba_id, "furigana": row[0], "english": row[1], "word": row[2],
                          "jmdict_id": row[3], "corrected": tatoeba_id in corrected})
    return found


@dataclass
class Chapter:
    name: str
    lessons: list[sqlite3.Row]


@dataclass
class Theme:
    name: str
    chapters: list[Chapter]
    description: str = ""


def grammar_level(db: sqlite3.Connection, level: str) -> list[Theme]:
    """The level's themes, chapters and lessons in the app's order."""
    themes: list[Theme] = []
    exercises = dict(db.execute("SELECT lesson_path, count(*) FROM grammar_exercises GROUP BY 1").fetchall())
    for row in db.execute(
        "SELECT path, theme_name, theme_description, chapter, title, difficulty, "
        "(SELECT group_concat(locale, ' ') FROM grammar_lessons o WHERE o.path = g.path) AS locales "
        "FROM grammar_lessons g WHERE locale = 'en' AND level = ? ORDER BY id", (level,)
    ):
        if not themes or themes[-1].name != row["theme_name"]:
            themes.append(Theme(row["theme_name"], [], row["theme_description"] or ""))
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
