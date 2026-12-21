"""Read queries behind the Browse pages: any table, and one page per word,
kanji and sentence gathering everything about it."""

import sqlite3
import unicodedata
from dataclasses import dataclass

from office.state import overrides_for

PAGE_SIZE = 50


def table_names(db: sqlite3.Connection) -> list[str]:
    return [row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    primary_key: bool


def columns(db: sqlite3.Connection, table: str) -> list[Column]:
    return [Column(row[1], row[2], bool(row[5])) for row in db.execute(f"PRAGMA table_info({table})")]


@dataclass(frozen=True)
class TablePage:
    columns: list[Column]
    rows: list[sqlite3.Row]
    total: int
    page: int
    pages: int


def table_page(
    db: sqlite3.Connection, table: str, search: str, column: str, value: str, sort: str, page: int
) -> TablePage:
    """One page of `table`. `search` matches any text column; `column` and
    `value` filter on one column exactly; `sort` is a column, `-column` for
    descending. Names are checked against the schema before use."""
    cols = columns(db, table)
    names = {c.name for c in cols}
    where: list[str] = []
    params: list[object] = []
    if search:
        text = [c.name for c in cols if c.type.upper() == "TEXT"]
        where.append("(" + " OR ".join(f'"{name}" LIKE ?' for name in text) + ")" if text else "0")
        params += [f"%{search}%"] * len(text)
    if column in names and value != "":
        where.append(f'"{column}" = ?')
        params.append(value)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    order = ""
    if sort.lstrip("-") in names:
        order = f' ORDER BY "{sort.lstrip("-")}" {"DESC" if sort.startswith("-") else "ASC"}'
    total: int = db.execute(f"SELECT count(*) FROM {table}{clause}", params).fetchone()[0]
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(max(1, page), pages)
    rows = db.execute(
        f"SELECT * FROM {table}{clause}{order} LIMIT {PAGE_SIZE} OFFSET {(page - 1) * PAGE_SIZE}", params
    ).fetchall()
    return TablePage(cols, rows, total, page, pages)


def word(db: sqlite3.Connection, jmdict_id: str) -> dict | None:
    entry = db.execute("SELECT * FROM vocabulary_entries WHERE jmdict_id = ?", (jmdict_id,)).fetchone()
    if entry is None:
        return None
    senses: dict[str, list[sqlite3.Row]] = {}
    for sense in db.execute(
        "SELECT * FROM vocabulary_senses WHERE vocabulary_id = ? ORDER BY locale <> 'en', locale, position",
        (entry["id"],),
    ):
        senses.setdefault(sense["locale"], []).append(sense)
    spelling: str = entry["word"]
    taught: dict[str, sqlite3.Row] = {
        row["character"]: row for row in db.execute(
            "SELECT character, meaning, jlpt_level FROM kanjis WHERE instr(?, character) > 0", (spelling,)
        )
    }
    kanji: list[dict[str, str | sqlite3.Row | None]] = [
        {"character": character, "detail": taught.get(character)}
        for character in dict.fromkeys(spelling)
        if character in taught or unicodedata.name(character, "").startswith(
            ("CJK UNIFIED IDEOGRAPH-", "CJK COMPATIBILITY IDEOGRAPH-")
        )
    ]
    return {
        "entry": entry,
        "senses": senses,
        "kanji": kanji,
        "sentences": sentences_where(db, "s.vocabulary_id = ?", (entry["id"],)),
        "group": db.execute(
            "SELECT * FROM coverage_groups WHERE vocabulary_level = ? AND group_index = ?",
            (entry["vocabulary_level"], entry["group_index"]),
        ).fetchone(),
        "neighbours": db.execute(
            "SELECT jmdict_id, word FROM vocabulary_entries WHERE vocabulary_level = ? AND group_index = ? "
            "ORDER BY difficulty, word", (entry["vocabulary_level"], entry["group_index"])
        ).fetchall(),
        "overrides": overrides_for("vocabulary", jmdict_id),
    }


def sentences_where(db: sqlite3.Connection, where: str, params: tuple) -> list[dict]:
    """Sentences with their translations, one dict each."""
    found: list[dict] = []
    for row in db.execute(
        f"SELECT s.*, v.jmdict_id, v.word FROM sentences s "
        f"JOIN vocabulary_entries v ON v.id = s.vocabulary_id WHERE {where} ORDER BY s.id", params
    ):
        translations = dict(db.execute(
            "SELECT locale, translation FROM sentence_translations WHERE sentence_id = ? "
            "ORDER BY locale <> 'eng', locale", (row["id"],)
        ).fetchall())
        found.append({"row": row, "translations": translations})
    return found


def kanji(db: sqlite3.Connection, character: str) -> dict | None:
    row = db.execute("SELECT * FROM kanjis WHERE character = ?", (character,)).fetchone()
    if row is None:
        return None
    return {
        "row": row,
        "translations": db.execute(
            "SELECT locale, meaning FROM kanji_translations WHERE kanji_id = ? ORDER BY locale <> 'en', locale",
            (row["id"],),
        ).fetchall(),
        "words": db.execute(
            "SELECT v.jmdict_id, v.word, v.reading, v.meaning, v.vocabulary_level FROM vocabulary_kanji vk "
            "JOIN vocabulary_entries v ON v.id = vk.vocabulary_id WHERE vk.kanji_id = ? "
            "ORDER BY v.vocabulary_level, v.group_index, v.difficulty", (row["id"],)
        ).fetchall(),
        "overrides": overrides_for("kanji", character),
        "level_groups": db.execute("SELECT max(group_index) FROM kanjis WHERE jlpt_level = ?",
                                   (row["jlpt_level"],)).fetchone()[0] or 1,
    }


def sentence(db: sqlite3.Connection, tatoeba_id: int) -> dict | None:
    rows = sentences_where(db, "s.tatoeba_id = ?", (tatoeba_id,))
    if not rows:
        return None
    return {
        "first": rows[0],
        "words": [r["row"] for r in rows],
        "contains": db.execute(
            "SELECT v.jmdict_id, v.word, v.reading, v.meaning, sw.surface FROM sentence_words sw "
            "JOIN vocabulary_entries v ON v.id = sw.vocabulary_id WHERE sw.tatoeba_id = ? ORDER BY sw.position",
            (tatoeba_id,),
        ).fetchall(),
        "overrides": overrides_for("sentences", tatoeba_id),
    }


def search(db: sqlite3.Connection, q: str) -> dict:
    """Words by spelling, reading or English meaning; kanji by character or
    meaning; sentences by text."""
    like = f"%{q}%"
    return {
        "words": db.execute(
            "SELECT jmdict_id, word, reading, meaning, vocabulary_level, group_index FROM vocabulary_entries "
            "WHERE word = ? OR reading = ? OR word LIKE ? OR reading LIKE ? OR meaning LIKE ? "
            "ORDER BY word = ? OR reading = ? DESC, vocabulary_level, difficulty LIMIT 50",
            (q, q, like, like, like, q, q),
        ).fetchall(),
        "kanji": db.execute(
            "SELECT character, meaning, jlpt_level FROM kanjis WHERE instr(?, character) > 0 OR meaning LIKE ? "
            "ORDER BY instr(?, character) = 0, jlpt_level DESC LIMIT 30", (q, like, q)
        ).fetchall(),
        "sentences": db.execute(
            "SELECT DISTINCT tatoeba_id, japanese FROM sentences WHERE japanese LIKE ? LIMIT 30", (like,)
        ).fetchall(),
    }


def link_for(table: str, column: str, value: object) -> str | None:
    """The page a cell points at, if any: a word, a kanji or a sentence."""
    if value is None:
        return None
    if (table, column) == ("vocabulary_entries", "jmdict_id"):
        return f"/words/{value}"
    if (table, column) == ("kanjis", "character"):
        return f"/kanji/{value}"
    if (table, column) == ("sentences", "tatoeba_id"):
        return f"/sentences/{value}"
    if column == "vocabulary_id" or (table, column) == ("vocabulary_entries", "id"):
        return f"/go/word/{value}"
    if column == "kanji_id" or (table, column) == ("kanjis", "id"):
        return f"/go/kanji/{value}"
    if column == "sentence_id" or (table, column) == ("sentences", "id"):
        return f"/go/sentence/{value}"
    return None
