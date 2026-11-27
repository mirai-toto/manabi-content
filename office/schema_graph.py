"""The schema as table cards grouped by domain, read from schema/content.drift.

The Tables page draws the links between the cards: a column that REFERENCES
another table, or one of the joins below that the code relies on without the
schema declaring it.
"""

import re
from dataclasses import dataclass, field

from office.state import ROOT, USER_TABLES

# Joins the schema does not declare as REFERENCES, but the code relies on:
# (table, its columns, the table they point to).
LOGICAL: list[tuple[str, tuple[str, ...], str]] = [
    ("vocabulary_entries", ("vocabulary_level", "group_index"), "coverage_groups"),
    ("grammar_exercises", ("lesson_path",), "grammar_lessons"),
    ("sentence_words", ("tatoeba_id",), "sentences"),
]

# Lanes, left to right; a table in none of them lands in "Other".
DOMAINS: list[tuple[str, list[str]]] = [
    ("Kanji", ["kanjis", "kanji_translations"]),
    ("Vocabulary", ["vocabulary_kanji", "vocabulary_entries", "vocabulary_senses", "coverage_groups"]),
    ("Sentences", ["sentences", "sentence_translations", "sentence_words"]),
    ("Grammar", ["grammar_lessons", "grammar_exercises"]),
    ("Kana", ["kanas"]),
]


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    primary: bool
    references: str = ""
    """The table this column points to, by REFERENCES or a logical join."""
    logical: bool = False


@dataclass
class Card:
    name: str
    rows: int
    description: str
    columns: list[Column] = field(default_factory=list)


@dataclass
class Lane:
    name: str
    cards: list[Card]


def _parse() -> tuple[dict[str, list[tuple[str, str, bool]]], dict[tuple[str, str], str]]:
    """Table to its (column, type, primary) list, and (table, column) to the
    table it REFERENCES."""
    columns: dict[str, list[tuple[str, str, bool]]] = {}
    refs: dict[tuple[str, str], str] = {}
    current: str | None = None
    for line in (ROOT / "schema" / "content.drift").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        created = re.match(r"CREATE TABLE (\w+)", stripped)
        if created:
            current = created.group(1)
            columns[current] = []
        elif current and stripped.startswith(")"):
            current = None
        elif current:
            column = re.match(r'"?(\w+)"?\s+([A-Z]+)', stripped)
            if column and column.group(1).upper() not in ("PRIMARY", "UNIQUE", "FOREIGN"):
                columns[current].append((column.group(1), column.group(2), "PRIMARY KEY" in stripped))
                ref = re.search(r"REFERENCES (\w+)", stripped)
                if ref:
                    refs[(current, column.group(1))] = ref.group(1)
            for key in re.findall(r"PRIMARY KEY \(([^)]*)\)", stripped):
                names = {k.strip() for k in key.split(",")}
                columns[current] = [(n, t, p or n in names) for n, t, p in columns[current]]
    return columns, refs


def _first_sentence(text: str) -> str:
    match = re.match(r"(.+?\.)(\s|$)", text)
    return match.group(1) if match else text


def lanes(rows: dict[str, int], docs: dict) -> tuple[list[Lane], list[Card]]:
    """The content tables by domain, and the learner tables apart."""
    columns, refs = _parse()
    logical: dict[tuple[str, str], str] = {
        (table, column): target for table, cols, target in LOGICAL for column in cols
    }

    def card(name: str) -> Card:
        doc = docs.get(name)
        text: str = ((doc.model or doc.schema) if doc else "") or ""
        return Card(name, rows.get(name, 0), _first_sentence(text), [
            Column(column, kind, primary,
                   refs.get((name, column)) or logical.get((name, column), ""),
                   (name, column) in logical)
            for column, kind, primary in columns[name]
        ])

    placed = {name for _, names in DOMAINS for name in names}
    result = [Lane(lane, [card(n) for n in names if n in columns]) for lane, names in DOMAINS]
    other = [n for n in columns if n not in placed and n not in USER_TABLES]
    if other:
        result.append(Lane("Other", [card(n) for n in other]))
    return [lane for lane in result if lane.cards], [card(n) for n in columns if n in USER_TABLES]
