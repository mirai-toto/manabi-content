#!/usr/bin/env python3
"""Write the kanji facts from the pinned sources into the committed database.

Run from the repo root:
    python3 pipeline/sync_kanji.py

Follows the ownership rules in docs/01_philosophy.md:

- **Facts are updated**: meanings in every language, on and kun readings,
  school grade and newspaper frequency from KANJIDIC2, stroke drawings from
  KanjiVG. All at the versions pinned in sources.lock.
- **The curriculum is left alone**: which kanji exist and their JLPT level are
  ours. kanji-data seeded them once; when it disagrees now, the difference is
  printed as a proposal and nothing changes.

The database is changed on a copy, checked with tools/check.py, and only then
swapped in, so a sync that breaks a rule leaves db/ untouched.
"""

import json
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

import fetch
import overrides
import proposals
from proposals import KanjiProposal
from committed_db import Report, sync_on_copy

# kanji-data's `jlpt_new`: 5 is N5, 1 is N1.
JLPT_NEW: dict[int, str] = {5: "N5", 4: "N4", 3: "N3", 2: "N2", 1: "N1"}


@dataclass(frozen=True)
class KanjiFacts:
    meanings: dict[str, str]
    """Locale to meanings joined with ", ". English is "en"."""
    on: str
    kun: str
    grade: int | None
    freq: int | None


def read_kanjidic2(path: str) -> dict[str, KanjiFacts]:
    """Every character in KANJIDIC2, with what the database takes from it.

    `grade` is the Ministry of Education school year a kanji is taught in,
    `freq` its rank in a newspaper corpus, 1-2501; both are absent for a kanji
    neither list ranks. A meaning without `m_lang` is English.
    """
    facts: dict[str, KanjiFacts] = {}
    for character in ET.parse(path).getroot().findall("character"):
        literal = character.findtext("literal") or ""
        grade_text = character.findtext("misc/grade") or ""
        freq_text = character.findtext("misc/freq") or ""
        on: list[str] = []
        kun: list[str] = []
        meanings: dict[str, list[str]] = {}
        for rmgroup in character.findall("reading_meaning/rmgroup"):
            for reading in rmgroup.findall("reading"):
                if reading.get("r_type") == "ja_on":
                    on.append(reading.text or "")
                elif reading.get("r_type") == "ja_kun":
                    kun.append(reading.text or "")
            for meaning in rmgroup.findall("meaning"):
                meanings.setdefault(meaning.get("m_lang") or "en", []).append(meaning.text or "")
        facts[literal] = KanjiFacts(
            meanings={lang: ", ".join(texts) for lang, texts in meanings.items()},
            on="、".join(on),
            kun="、".join(kun),
            grade=int(grade_text) if grade_text.isdigit() else None,
            freq=int(freq_text) if freq_text.isdigit() else None,
        )
    return facts


def read_kanji_data_levels(path: str) -> dict[str, str]:
    """kanji-data's JLPT level per character, for the kanji that have one."""
    with open(path, encoding="utf-8") as f:
        data: dict[str, dict] = json.load(f)
    return {
        char: JLPT_NEW[info["jlpt_new"]]
        for char, info in data.items()
        if info.get("jlpt_new") in JLPT_NEW
    }


def sync(db: sqlite3.Connection) -> Report:
    """Update the facts of every kanji in `db`."""
    kanjidic2 = read_kanjidic2(fetch.ensure("kanjidic2/xml_gz"))
    drawings = zipfile.ZipFile(fetch.ensure("kanjivg/main_zip"))
    drawing_names = set(drawings.namelist())
    levels = read_kanji_data_levels(fetch.ensure("kanji_data/json"))

    rows: list[tuple[int, str, str]] = db.execute(
        "SELECT id, character, jlpt_level FROM kanjis ORDER BY id"
    ).fetchall()
    warnings: list[str] = []
    found: list[KanjiProposal] = []

    for kanji_id, character, jlpt_level in rows:
        facts = kanjidic2.get(character)
        if facts is None or "en" not in facts.meanings:
            warnings.append(f"{character}: not in KANJIDIC2 with an English meaning, facts kept as they were")
        else:
            db.execute(
                "UPDATE kanjis SET meaning = ?, on_reading = ?, kun_reading = ?, grade = ?, freq = ? WHERE id = ?",
                (facts.meanings["en"], facts.on, facts.kun, facts.grade, facts.freq, kanji_id),
            )
            db.execute("DELETE FROM kanji_translations WHERE kanji_id = ?", (kanji_id,))
            db.executemany(
                "INSERT INTO kanji_translations (kanji_id, locale, meaning) VALUES (?, ?, ?)",
                [(kanji_id, locale, text) for locale, text in facts.meanings.items()],
            )

        name = f"kanji/{kanji_id:05x}.svg"
        if name in drawing_names:
            db.execute(
                "UPDATE kanjis SET svg = ? WHERE id = ?",
                (drawings.read(name).decode("utf-8"), kanji_id),
            )
        else:
            warnings.append(f"{character}: no KanjiVG drawing, the old one is kept")

        meaning = facts.meanings["en"] if facts and "en" in facts.meanings else ""
        source_level = levels.get(character)
        if source_level is None:
            found.append(KanjiProposal("remove", character, f"kanji-data no longer lists it (we have {jlpt_level})",
                                       current_level=jlpt_level, meaning=meaning))
        elif source_level != jlpt_level:
            found.append(KanjiProposal("move", character, f"kanji-data says {source_level}, we have {jlpt_level}",
                                       source_level, jlpt_level, meaning))

    ours = {character for _, character, _ in rows}
    for character in sorted(levels.keys() - ours):
        found.append(KanjiProposal("add", character, f"kanji-data lists it as {levels[character]}, we do not teach it",
                                   levels[character], meaning=kanjidic2[character].meanings.get("en", "")
                                   if character in kanjidic2 else ""))

    notes: list[str] = overrides.apply(db, "kanji")
    rejected = proposals.rejections()
    shown = [p for p in found if p.key not in rejected]
    proposals.save("kanji", found)
    if len(shown) < len(found):
        notes.append(f"{len(found) - len(shown)} proposals hidden: rejected in {proposals.DECISIONS_PATH}")
    return Report(f"Kanji: facts updated for {len(rows):,}", warnings, [str(p) for p in shown], notes)


def main() -> None:
    sync_on_copy("sync_kanji", sync)


if __name__ == "__main__":
    main()
