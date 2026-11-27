"""Corrections to facts the sources get wrong, re-applied after every sync.

The files live in content/overrides/, one per kind:

    kanji.json       keyed on "character"
    vocabulary.json  keyed on "jmdict_id"
    sentences.json   keyed on "tatoeba_id"

Each entry names one row by its stable key, gives only the fields to replace,
and a "reason". A word's "senses" maps a language to its list of senses, each
either the glosses alone ("to stop; to halt") or an object with the glosses and
optional "labels" (codes from content/sense_labels.json: ["vt", "col"]) and
"note". See docs/01_philosophy.md: an override fixes one value; a
source wrong for a class of values needs a rule fix instead.

A sync applies its file right after writing the facts, in the same
transaction, so tools/check.py sees the corrected result. Applying fails, and
the sync with it, when a key no longer exists, a field is not allowed, a reason
is missing, or a sentence's furigana no longer spells its text. An override the
source now agrees with is reported as redundant.
"""

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

OVERRIDES_DIR = Path("content/overrides")


@dataclass(frozen=True)
class Kind:
    file: str
    key: str
    table: str
    columns: frozenset[str]
    """Plain columns of `table` an override may replace."""
    translations: tuple[str, str, str]
    """(table, foreign key, text column) of the per-language translations."""


KINDS: dict[str, Kind] = {
    "kanji": Kind(
        "kanji.json", "character", "kanjis",
        frozenset({"meaning", "on_reading", "kun_reading"}),
        ("kanji_translations", "kanji_id", "meaning"),
    ),
    "vocabulary": Kind(
        "vocabulary.json", "jmdict_id", "vocabulary_entries",
        frozenset({"word", "reading", "meaning", "part_of_speech"}),
        ("", "", ""),
    ),
    "sentences": Kind(
        "sentences.json", "tatoeba_id", "sentences",
        frozenset({"furigana"}),
        ("sentence_translations", "sentence_id", "translation"),
    ),
}

FURIGANA = re.compile(r"\{([^|}]*)\|[^}]*\}")


class OverrideError(SystemExit):
    pass


def load(kind: str) -> list[dict]:
    """The entries of one override file, validated. Empty if there is none."""
    spec = KINDS[kind]
    path = OVERRIDES_DIR / spec.file
    if not path.exists():
        return []
    entries: list[dict] = json.loads(path.read_text(encoding="utf-8"))
    allowed: set[str] = set(spec.columns) | {spec.key, "reason"}
    allowed.add("senses" if kind == "vocabulary" else "translations")
    for entry in entries:
        name = f"{path}: {entry.get(spec.key)!r}"
        if spec.key not in entry:
            raise OverrideError(f"{path}: an entry has no {spec.key}")
        if not str(entry.get("reason", "")).strip():
            raise OverrideError(f"{name} has no reason")
        unknown = set(entry) - allowed
        if unknown:
            raise OverrideError(f"{name} overrides {', '.join(sorted(unknown))}, which is not allowed")
        if len(entry) == 2:
            raise OverrideError(f"{name} overrides nothing")
    return entries


def _rows(db: sqlite3.Connection, spec: Kind, key: object) -> list[int]:
    if spec.key == "jmdict_id":
        key = str(key)  # stored as text
    return [row[0] for row in db.execute(f"SELECT id FROM {spec.table} WHERE {spec.key} = ?", (key,))]


def _translations(db: sqlite3.Connection, spec: Kind, row_id: int) -> dict[str, str]:
    table, foreign_key, text = spec.translations
    return dict(db.execute(f"SELECT locale, {text} FROM {table} WHERE {foreign_key} = ?", (row_id,)).fetchall())


SENSE_LABELS_PATH = Path("content/sense_labels.json")


def sense_items(senses: list) -> list[dict]:
    """Senses as {glosses, labels, note}, from glosses alone or objects."""
    return [
        {"glosses": s, "labels": [], "note": ""} if isinstance(s, str)
        else {"glosses": s.get("glosses", ""), "labels": list(s.get("labels", [])), "note": s.get("note", "")}
        for s in senses
    ]


def label_codes() -> set[str]:
    """Every code content/sense_labels.json gives a text for."""
    return set(json.loads(SENSE_LABELS_PATH.read_text(encoding="utf-8"))) if SENSE_LABELS_PATH.exists() else set()


def _senses(db: sqlite3.Connection, row_id: int, locale: str) -> list[dict]:
    return [
        {"glosses": glosses, "labels": [c for c in (labels or "").split(",") if c], "note": note or ""}
        for glosses, labels, note in db.execute(
            "SELECT glosses, labels, note FROM vocabulary_senses WHERE vocabulary_id = ? AND locale = ? "
            "ORDER BY position", (row_id, locale),
        )
    ]


def _wanted(entry: dict, fields: list[str]) -> dict:
    """What `entry` sets for `fields`, senses in the form _current reads them."""
    wanted = {f: entry[f] for f in fields}
    if "senses" in wanted:
        wanted["senses"] = {locale: sense_items(senses) for locale, senses in wanted["senses"].items()}
    return wanted


def _current(db: sqlite3.Connection, spec: Kind, row_id: int, entry: dict) -> dict:
    """The row's present values for the fields `entry` overrides."""
    current: dict = {}
    for column in spec.columns & entry.keys():
        current[column] = db.execute(f"SELECT {column} FROM {spec.table} WHERE id = ?", (row_id,)).fetchone()[0]
    if "translations" in entry:
        present = _translations(db, spec, row_id)
        current["translations"] = {locale: present.get(locale) for locale in entry["translations"]}
    if "senses" in entry:
        current["senses"] = {locale: _senses(db, row_id, locale) for locale in entry["senses"]}
    return current


def _write(db: sqlite3.Connection, spec: Kind, row_id: int, entry: dict) -> None:
    for column in spec.columns & entry.keys():
        db.execute(f"UPDATE {spec.table} SET {column} = ? WHERE id = ?", (entry[column], row_id))
    table, foreign_key, text = spec.translations
    for locale, translation in entry.get("translations", {}).items():
        db.execute(
            f"INSERT OR REPLACE INTO {table} ({foreign_key}, locale, {text}) VALUES (?, ?, ?)",
            (row_id, locale, translation),
        )
    for locale, senses in entry.get("senses", {}).items():
        db.execute("DELETE FROM vocabulary_senses WHERE vocabulary_id = ? AND locale = ?", (row_id, locale))
        db.executemany(
            "INSERT INTO vocabulary_senses (vocabulary_id, locale, position, glosses, labels, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(row_id, locale, position, s["glosses"], ",".join(s["labels"]), s["note"])
             for position, s in enumerate(sense_items(senses), start=1)],
        )


def apply(db: sqlite3.Connection, kind: str, keys: set | None = None, after_sync: bool = True) -> list[str]:
    """Apply one override file to `db`, or only the entries for `keys`.

    Returns notes for the report: each override applied, or found redundant.
    Redundancy is only judged `after_sync`, when the row holds the source's
    value; on a database that already holds the override it would always be
    "redundant".
    Raises OverrideError, which stops the sync, on an entry that cannot apply.
    """
    spec = KINDS[kind]
    notes: list[str] = []
    for entry in load(kind):
        key = entry[spec.key]
        if keys is not None and key not in keys:
            continue
        row_ids = _rows(db, spec, key)
        if not row_ids:
            raise OverrideError(
                f"{OVERRIDES_DIR / spec.file}: {key!r} is not in the database any more; delete its override"
            )
        fields = sorted(set(entry) - {spec.key, "reason"})
        for row_id in row_ids:
            if "furigana" in entry:
                text = db.execute("SELECT japanese FROM sentences WHERE id = ?", (row_id,)).fetchone()[0]
                if FURIGANA.sub(r"\1", entry["furigana"]) != text:
                    raise OverrideError(
                        f"{OVERRIDES_DIR / spec.file}: {key!r}'s furigana does not spell the sentence "
                        f"any more ({text}); update or delete the override"
                    )
            redundant = after_sync and _current(db, spec, row_id, entry) == _wanted(entry, fields)
            _write(db, spec, row_id, entry)
        verdict = "redundant, the source agrees now; delete it" if redundant else "applied"
        notes.append(f"override {key} ({', '.join(fields)}): {verdict}")
    return notes


def mismatches(db: sqlite3.Connection) -> list[str]:
    """Overrides the database does not hold: a key missing, or a value that
    differs. For tools/check.py."""
    faults: list[str] = []
    for kind, spec in KINDS.items():
        for entry in load(kind):
            key = entry[spec.key]
            row_ids = _rows(db, spec, key)
            if not row_ids:
                faults.append(f"{kind} {key}: not in the database")
            fields = sorted(set(entry) - {spec.key, "reason"})
            for row_id in row_ids:
                if _current(db, spec, row_id, entry) != _wanted(entry, fields):
                    faults.append(f"{kind} {key}: does not hold its override")
                    break
    return faults


def current_values(db: sqlite3.Connection, kind: str, key: object) -> dict | None:
    """What a row holds now, overrides included, for every field an override
    may set: its plain columns, then "translations" (language → text) or
    "senses" (language → [{glosses, labels, note}]). A sentence also gets its
    "japanese", which its furigana must spell. None when the key is not in the
    database."""
    spec = KINDS[kind]
    columns = sorted(spec.columns) + (["japanese"] if kind == "sentences" else [])
    row = db.execute(f"SELECT id, {', '.join(columns)} FROM {spec.table} WHERE {spec.key} = ? LIMIT 1",
                     (str(key) if spec.key == "jmdict_id" else key,)).fetchone()
    if row is None:
        return None
    values: dict = {column: row[i + 1] or "" for i, column in enumerate(columns)}
    if kind == "vocabulary":
        senses: dict[str, list[dict]] = {}
        for locale, glosses, labels, note in db.execute(
            "SELECT locale, glosses, labels, note FROM vocabulary_senses WHERE vocabulary_id = ? "
            "ORDER BY locale <> 'en', locale, position", (row[0],)
        ):
            senses.setdefault(locale, []).append(
                {"glosses": glosses, "labels": [c for c in (labels or "").split(",") if c], "note": note or ""})
        values["senses"] = senses
    else:
        table, foreign_key, text = spec.translations
        values["translations"] = dict(db.execute(
            f"SELECT locale, {text} FROM {table} WHERE {foreign_key} = ? "
            "ORDER BY locale NOT IN ('en', 'eng'), locale", (row[0],)).fetchall())
    return values


def _save(kind: str, entries: list[dict]) -> None:
    spec = KINDS[kind]
    path = OVERRIDES_DIR / spec.file
    if not entries:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = sorted(entries, key=lambda e: str(e[spec.key]))
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def put(kind: str, entry: dict) -> None:
    """Add an override, or replace the one with the same key. Checked the way
    load() checks a file before anything is written."""
    spec = KINDS[kind]
    if spec.key not in entry or not str(entry.get("reason", "")).strip():
        raise ValueError(f"an override needs {spec.key} and a reason")
    allowed = set(spec.columns) | {spec.key, "reason", "senses" if kind == "vocabulary" else "translations"}
    unknown = set(entry) - allowed
    if unknown:
        raise ValueError(f"not allowed: {', '.join(sorted(unknown))}")
    if len(entry) == 2:
        raise ValueError("the override changes nothing")
    if "furigana" in entry and not entry["furigana"].strip():
        raise ValueError("furigana cannot be empty")
    if any(not senses for senses in entry.get("senses", {}).values()):
        raise ValueError("a language's senses cannot be empty")
    if any(not s["glosses"].strip() for senses in entry.get("senses", {}).values() for s in sense_items(senses)):
        raise ValueError("a sense needs its glosses")
    unknown_labels = {code for senses in entry.get("senses", {}).values() for s in sense_items(senses)
                      for code in s["labels"]} - label_codes()
    if unknown_labels:
        raise ValueError(f"no text in {SENSE_LABELS_PATH} for the label {', '.join(sorted(unknown_labels))}")
    if any(not str(text).strip() for text in entry.get("translations", {}).values()):
        raise ValueError("a translation cannot be empty")
    others = [e for e in load(kind) if str(e[spec.key]) != str(entry[spec.key])]
    _save(kind, others + [entry])


def delete(kind: str, key: object) -> None:
    spec = KINDS[kind]
    _save(kind, [e for e in load(kind) if str(e[spec.key]) != str(key)])
