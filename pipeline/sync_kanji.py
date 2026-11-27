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

kanji-data's N levels (`jlpt_new`) come from Jonathan Waller's unofficial
lists, as the JLPT publishes none, and its scrape of them lost a few kanji:
分 has old level 4 but no N level. A kanji with an old level and no N level
is proposed at the matching N level instead (old 4 → N5, 3 → N4, 1 → N1;
old 2 was split into N2 and N3, so a frequent one goes to N3).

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
# Its `jlpt_old`, the four levels before 2010, for a kanji without an N level.
JLPT_OLD: dict[int, str] = {4: "N5", 3: "N4", 1: "N1"}
# Old level 2 became N2 and N3; a kanji in the newspaper top 1,000 goes to N3.
OLD_2_N3_FREQ = 1000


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


def read_kanji_data_levels(path: str) -> tuple[dict[str, str], set[str]]:
    """kanji-data's JLPT level per character, for the kanji that have one, and
    which of those levels come from the old level because the N level is
    missing."""
    with open(path, encoding="utf-8") as f:
        data: dict[str, dict] = json.load(f)
    levels: dict[str, str] = {}
    from_old: set[str] = set()
    for char, info in data.items():
        if info.get("jlpt_new") in JLPT_NEW:
            levels[char] = JLPT_NEW[info["jlpt_new"]]
        elif info.get("jlpt_old") == 2:
            levels[char] = "N3" if (info.get("freq") or OLD_2_N3_FREQ + 1) <= OLD_2_N3_FREQ else "N2"
            from_old.add(char)
        elif info.get("jlpt_old") in JLPT_OLD:
            levels[char] = JLPT_OLD[info["jlpt_old"]]
            from_old.add(char)
    return levels, from_old


@dataclass(frozen=True)
class Sources:
    kanjidic2: dict[str, KanjiFacts]
    drawings: zipfile.ZipFile
    drawing_names: set[str]


def read_sources() -> Sources:
    drawings = zipfile.ZipFile(fetch.ensure("kanjivg/main_zip"))
    return Sources(read_kanjidic2(fetch.ensure("kanjidic2/xml_gz")), drawings, set(drawings.namelist()))


def write_facts(db: sqlite3.Connection, kanji_id: int, character: str, sources: Sources) -> list[str]:
    """Write one kanji's facts and drawing; the warnings for what is missing."""
    warnings: list[str] = []
    facts = sources.kanjidic2.get(character)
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
    if name in sources.drawing_names:
        db.execute("UPDATE kanjis SET svg = ? WHERE id = ?", (sources.drawings.read(name).decode("utf-8"), kanji_id))
    else:
        warnings.append(f"{character}: no KanjiVG drawing, the old one is kept")
    return warnings


def sync(db: sqlite3.Connection) -> Report:
    """Update the facts of every kanji in `db`."""
    sources = read_sources()
    kanjidic2 = sources.kanjidic2
    levels, from_old = read_kanji_data_levels(fetch.ensure("kanji_data/json"))

    rows: list[tuple[int, str, str]] = db.execute(
        "SELECT id, character, jlpt_level FROM kanjis ORDER BY id"
    ).fetchall()
    warnings: list[str] = []
    found: list[KanjiProposal] = []

    for kanji_id, character, jlpt_level in rows:
        warnings += write_facts(db, kanji_id, character, sources)
        facts = kanjidic2.get(character)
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
        why = (f"kanji-data gives no N level; its old JLPT level makes it {levels[character]}, we do not teach it"
               if character in from_old else f"kanji-data lists it as {levels[character]}, we do not teach it")
        found.append(KanjiProposal("add", character, why,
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
