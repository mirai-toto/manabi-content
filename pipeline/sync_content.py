#!/usr/bin/env python3
"""
Re-seed content/characters/kanji_n*.json and content/vocabulary/vocabulary_n*.json
from online sources, downloading and caching raw data to data/.

Sources:
  - Kanji levels:    davidluzgouveia/kanji-data (GitHub) — modern N1–N5 assignment
                     (based on Jonathan Waller's JLPT lists, jlpt_new field)
  - Kanji readings/meanings: KANJIDIC2 (EDRDG)
  - Vocabulary:  JMdict-simplified — the roster is its `common` entries,
                 the difficulty is computed. Bluskyo/JLPT_Vocabulary used to
                 supply both and supplies neither now.

Run from the repo root:
    python3 pipeline/sync_content.py [--force]

Flags:
    --force   Re-download source files even if already cached in data/

Note:
    content/characters/kana.json is static (kana never changes) and is not
    touched by this script.

After running, rebuild the DB:
    python3 pipeline/generate.py --no-sentences
"""

import argparse
import glob
import gzip
import io
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import difficulty
import frequency
import jmdict_roster
from sources import download_url

DATA_DIR   = "data"
CHARS_DIR  = "content/characters"
VOCABULARY_DIR  = "content/vocabulary"

JMDICT_PATH     = os.path.join(DATA_DIR, "jmdict.json")
KANJIDIC2_PATH  = os.path.join(DATA_DIR, "kanjidic2.xml")
KANJI_DATA_PATH = os.path.join(DATA_DIR, "kanji_data.json")
JMDICT_RAW_PATH = os.path.join(DATA_DIR, "jmdict_e.xml.gz")
BCCWJ_PATH      = os.path.join(DATA_DIR, "bccwj_goihyo.zip")

# Every URL comes from the registry, so a source cannot be downloaded without
# being declared there with its licence and the credit it is owed.
JMDICT_API_URL: str = download_url("jmdict", "release_api")
KANJIDIC2_URL: str  = download_url("kanjidic2", "xml_gz")
KANJI_DATA_URL: str = download_url("kanji_data", "json")
JMDICT_RAW_URL: str = download_url("jmdict", "raw_xml")
BCCWJ_URL: str      = download_url("bccwj", "main_goihyo")

# davidluzgouveia/kanji-data jlpt_new: 5=N5, 4=N4, 3=N3, 2=N2, 1=N1
JLPT_NEW_TO_STR: dict[int, str] = {5: "N5", 4: "N4", 3: "N3", 2: "N2", 1: "N1"}

# JMdict ISO 639-2/3 → BCP-47
LANG_MAP: dict[str, str] = {
    "eng": "en",
    "fre": "fr",
    "ger": "de",
    "spa": "es",
    "rus": "ru",
    # JMdict uses the ISO 639-2/B code "dut", not "nld". The map said "nld"
    # from the start, so Dutch glosses were silently discarded on every build.
    "dut": "nl",
    "hun": "hu",
    "slv": "sl",
    "swe": "sv",
    "por": "pt",
}


_POS_MAP: dict[str, str] = {
    "n":       "noun",
    "adj-i":   "i-adjective",
    "adj-na":  "na-adjective",
    "adj-no":  "no-adjective",
    "adv":     "adverb",
    "adv-to":  "adverb",
    "conj":    "conjunction",
    "int":     "interjection",
    "prt":     "particle",
    "pn":      "pronoun",
    "exp":     "expression",
    "num":     "numeral",
    "aux":     "auxiliary",
    "aux-v":   "auxiliary verb",
    "aux-adj": "auxiliary adjective",
    "suf":     "suffix",
    "pref":    "prefix",
    "ctr":     "counter",
}
_VERB_RE = re.compile(r"^v\d|^vi$|^vt$|^vs$|^vk$|^vz$|^vr$|^vn$")


def _normalise_pos(codes: list[str]) -> str:
    for code in codes:
        if code in _POS_MAP:
            return _POS_MAP[code]
        if _VERB_RE.match(code):
            return "verb"
    return codes[0] if codes else ""


# ── Download helpers ──────────────────────────────────────────────────────────

def _get_bytes(url: str, desc: str) -> bytes:
    print(f"  ↓ {desc}")
    req = urllib.request.Request(url, headers={"User-Agent": "manabi-do/sync-content"})
    with urllib.request.urlopen(req, timeout=180) as r:
        total = int(r.headers.get("Content-Length", 0))
        buf = io.BytesIO()
        done = 0
        while chunk := r.read(1 << 16):
            buf.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r    {done * 100 // total:3d}%  {done // 1024} KB ", end="", flush=True)
        print()
    return buf.getvalue()


def _ensure(path: str, force: bool, fetch_fn) -> None:
    if os.path.exists(path) and not force:
        print(f"  ✓ {os.path.basename(path)} (cached)")
        return
    fetch_fn(path)


def _fetch_jmdict(dest: str) -> None:
    api = json.loads(_get_bytes(JMDICT_API_URL, "jmdict-simplified release info"))
    url = next(
        (a["browser_download_url"] for a in api.get("assets", [])
         if a.get("name", "").startswith("jmdict-all") and a["name"].endswith(".json.zip")),
        None,
    )
    if url is None:
        raise RuntimeError("Could not find jmdict-all .json.zip in latest release assets")
    zip_bytes = _get_bytes(url, "jmdict-all.json.zip")
    print("  Extracting…", end="", flush=True)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        json_name = next(n for n in zf.namelist() if n.endswith(".json"))
        raw = zf.read(json_name)
    with open(dest, "wb") as f:
        f.write(raw)
    print(f" {len(raw) // 1024} KB")


def _fetch_kanjidic2(dest: str) -> None:
    gz = _get_bytes(KANJIDIC2_URL, "kanjidic2.xml.gz")
    print("  Decompressing…", end="", flush=True)
    xml_bytes = gzip.decompress(gz)
    with open(dest, "wb") as f:
        f.write(xml_bytes)
    print(f" {len(xml_bytes) // 1024} KB")


def _fetch_kanji_data(dest: str) -> None:
    data = _get_bytes(KANJI_DATA_URL, "davidluzgouveia/kanji-data")
    with open(dest, "wb") as f:
        f.write(data)


# ── Kanji ─────────────────────────────────────────────────────────────────────

def _fetch_jmdict_raw(dest: str) -> None:
    data = _get_bytes(JMDICT_RAW_URL, "JMdict (raw, for frequency bands)")
    with open(dest, "wb") as f:
        f.write(data)


def load_frequency_bands(force: bool) -> dict[str, int]:
    """surface form → JMdict frequency band, 1 (most common) to 49.

    JMdict tags a form with `nf01`-`nf48`, bands of about 500 words each from a
    newspaper corpus. A form that is marked common by another list (`ichi1`,
    `news1`, `spec1`, `gai1`) but carries no band gets 49, so it still sorts
    ahead of everything unranked. A form with no priority tag is absent, which
    the caller reads as "no evidence it is common".

    The simplified JMdict export we use for meanings throws all of this away
    and keeps a single boolean, which marks 今日 and 薔薇 alike.
    """
    _ensure(JMDICT_RAW_PATH, force, _fetch_jmdict_raw)

    print("  Reading JMdict frequency bands…", end="", flush=True)
    bands: dict[str, int] = {}
    with gzip.open(JMDICT_RAW_PATH, "rb") as raw:
        context = ET.iterparse(raw, events=("end",))
        for _, element in context:
            if element.tag != "entry":
                continue
            for group, text_tag, pri_tag in (
                ("k_ele", "keb", "ke_pri"),
                ("r_ele", "reb", "re_pri"),
            ):
                for form in element.findall(group):
                    node = form.find(text_tag)
                    if node is None or not node.text:
                        continue
                    best: int | None = None
                    for pri in form.findall(pri_tag):
                        tag = (pri.text or "").strip()
                        if tag.startswith("nf") and tag[2:].isdigit():
                            band = int(tag[2:])
                        elif tag in ("ichi1", "news1", "spec1", "gai1"):
                            band = 49
                        else:
                            continue
                        if best is None or band < best:
                            best = band
                    if best is None:
                        continue
                    current = bands.get(node.text)
                    if current is None or best < current:
                        bands[node.text] = best
            element.clear()
    print(f" {len(bands):,} forms ranked")
    return bands


def _fetch_bccwj(dest: str) -> None:
    data = _get_bytes(BCCWJ_URL, "BCCWJ word frequency list")
    with open(dest, "wb") as f:
        f.write(data)


def load_bccwj_ranks(
    force: bool,
) -> tuple[dict[tuple[str, str], int], dict[str, int]]:
    _ensure(BCCWJ_PATH, force, _fetch_bccwj)
    print("  Reading BCCWJ frequency ranks…", end="", flush=True)
    by_pair, by_lemma = frequency.load_ranks(Path(BCCWJ_PATH))
    print(f" {len(by_lemma):,} lemmas ranked")
    return by_pair, by_lemma


def generate_kanji(force: bool) -> tuple[set[int], dict[int, int | None]]:
    print("\n── Kanji ────────────────────────────────────────────────────")
    _ensure(KANJI_DATA_PATH, force, _fetch_kanji_data)
    _ensure(KANJIDIC2_PATH, force, _fetch_kanjidic2)

    print("  Loading kanji level list…", end="", flush=True)
    with open(KANJI_DATA_PATH, encoding="utf-8") as f:
        kanji_data: dict[str, dict] = json.load(f)
    # character → level string; skip entries with no modern JLPT level
    char_to_level: dict[str, str] = {}
    for char, info in kanji_data.items():
        lvl = JLPT_NEW_TO_STR.get(info.get("jlpt_new"))
        if lvl:
            char_to_level[char] = lvl
    print(f" {len(char_to_level)} kanji with JLPT level")

    print("  Parsing KANJIDIC2…", end="", flush=True)
    root = ET.parse(KANJIDIC2_PATH).getroot()
    kanjidic2_index: dict[str, ET.Element] = {
        ch.findtext("literal") or "": ch for ch in root.findall("character")
    }
    print(f" {len(kanjidic2_index)} entries")

    by_level: dict[str, list[dict]] = {l: [] for l in ["N5", "N4", "N3", "N2", "N1"]}
    kanji_ids: set[int] = set()
    kanji_grades: dict[int, int | None] = {}

    for char, level in char_to_level.items():
        kanji_id = ord(char)
        kanji_ids.add(kanji_id)

        on_readings: list[str] = []
        kun_readings: list[str] = []
        meanings: dict[str, list[str]] = {}

        grade: int | None = None
        freq: int | None = None

        character = kanjidic2_index.get(char)
        if character is not None:
            # Measured difficulty, downloaded since the start and discarded:
            # `grade` is the Ministry of Education school year a kanji is
            # taught in, `freq` its rank in a newspaper corpus, 1-2501.
            grade_node = character.find("misc/grade")
            if grade_node is not None and (grade_node.text or "").isdigit():
                grade = int(grade_node.text)
            freq_node = character.find("misc/freq")
            if freq_node is not None and (freq_node.text or "").isdigit():
                freq = int(freq_node.text)
            for rmgroup in character.findall("reading_meaning/rmgroup"):
                for reading in rmgroup.findall("reading"):
                    r_type = reading.get("r_type", "")
                    text = reading.text or ""
                    if r_type == "ja_on":
                        on_readings.append(text)
                    elif r_type == "ja_kun":
                        kun_readings.append(text)
                for meaning in rmgroup.findall("meaning"):
                    lang_attr = meaning.get("m_lang", "")
                    lang = "en" if lang_attr == "" else LANG_MAP.get(lang_attr, lang_attr)
                    meanings.setdefault(lang, []).append(meaning.text or "")

        kanji_grades[kanji_id] = grade
        by_level[level].append({
            "id": kanji_id,
            "character": char,
            "jlpt": level,
            "grade": grade,
            "freq": freq,
            "on": on_readings,
            "kun": kun_readings,
            "meanings": {lang: ", ".join(texts) for lang, texts in meanings.items()},
        })

    os.makedirs(CHARS_DIR, exist_ok=True)
    for level in ["N5", "N4", "N3", "N2", "N1"]:
        path = os.path.join(CHARS_DIR, f"kanji_{level.lower()}.json")
        entries = sorted(by_level[level], key=lambda e: e["id"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        print(f"  kanji_{level.lower()}.json: {len(entries)} entries")

    return kanji_ids, kanji_grades


# ── Vocabulary ─────────────────────────────────────────────────────────────────────

ROSTER_LIMIT: int = 12_000
"""How many words the app teaches.

JMdict vouches for 22,649. That is 2.7x what shipped and includes
アメリカ合衆国 and シーア派 — common is not the same as worth teaching. The cut
is by computed difficulty, so lowering or raising this number changes where the
list stops, never what the easy end contains. One number to move.
"""

VOCABULARY_PATH: str = os.path.join(VOCABULARY_DIR, "vocabulary.json")
"""One file, not five.

The level used to be the file name — `vocabulary_n5.json` through `_n1.json` —
so a word could not change difficulty without moving between files, could not
have no difficulty, and had nowhere to record why it had the one it did.
Difficulty is a column now, so the roster is one file.
"""


def generate_vocabulary(
    kanji_ids: set[int],
    kanji_grades: dict[int, int | None],
    force: bool,
    bands: dict[str, int],
    rank_by_pair: dict[tuple[str, str], int],
    rank_by_lemma: dict[str, int],
) -> None:
    print("\n── Vocabulary ───────────────────────────────────────────────")
    _ensure(JMDICT_PATH, force, _fetch_jmdict)

    print("  Loading JMdict…", end="", flush=True)
    with open(JMDICT_PATH, encoding="utf-8") as f:
        jmdict = json.load(f)
    print(" done")

    print("  Selecting the roster…", end="", flush=True)
    candidates: list[tuple[int, dict]] = []
    seen: set[tuple[str, str]] = set()
    skipped_no_meaning: int = 0
    skipped_no_form: int = 0

    for word in jmdict.get("words", []):
        if not jmdict_roster.is_common(word):
            continue

        meanings: dict[str, list[str]] = {}
        pos_str: str = ""
        for sense in word.get("sense", []):
            if not pos_str:
                pos_str = _normalise_pos(sense.get("partOfSpeech", []))
            for gloss in sense.get("gloss", []):
                lang = LANG_MAP.get(gloss.get("lang", "eng"))
                if lang is None:
                    continue
                meanings.setdefault(lang, []).append(gloss["text"])
        merged: dict[str, str] = {
            lang: "; ".join(texts) for lang, texts in meanings.items()
        }
        if not merged:
            skipped_no_meaning += 1
            continue

        forms = jmdict_roster.choose_forms(word, pos_str)
        if forms is None:
            skipped_no_form += 1
            continue
        surface, reading = forms

        key: tuple[str, str] = (surface, reading)
        if key in seen:
            continue
        seen.add(key)

        band: int | None = min(
            (b for b in (bands.get(surface), bands.get(reading)) if b is not None),
            default=None,
        )
        rank: int | None = frequency.rank_for(
            surface, reading, rank_by_pair, rank_by_lemma
        )

        grades: list[int | None] = []
        has_unknown_kanji = False
        for ch in dict.fromkeys(surface):
            code = ord(ch)
            if code in kanji_ids:
                grades.append(kanji_grades.get(code))
            elif "\u4e00" <= ch <= "\u9fff":
                has_unknown_kanji = True
        value: int = difficulty.score(band, grades, has_unknown_kanji, rank, pos_str)

        candidates.append((value, {
            "word": surface,
            "reading": reading,
            "pos": pos_str,
            "jmdictId": word["id"],
            "freqBand": band,
            "freqRank": rank,
            "meanings": merged,
        }))

    print(f" {len(candidates):,} candidates")
    if skipped_no_meaning or skipped_no_form:
        print(
            f"    skipped {skipped_no_meaning} with no usable meaning, "
            f"{skipped_no_form} with no usable written form"
        )

    # Cut by difficulty, so the roster grows at the hard end.
    candidates.sort(key=lambda pair: (pair[0], pair[1]["word"]))
    entries: list[dict] = [entry for _, entry in candidates[:ROSTER_LIMIT]]

    os.makedirs(VOCABULARY_DIR, exist_ok=True)
    for stale in glob.glob(os.path.join(VOCABULARY_DIR, "vocabulary_n*.json")):
        os.remove(stale)
        print(f"    removed {os.path.basename(stale)}")
    with open(VOCABULARY_PATH, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    print(f"  vocabulary.json: {len(entries):,} entries of {len(candidates):,}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Re-seed kanji and vocabulary JSON from online sources.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download source files even if already cached in data/",
    )
    args = parser.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)

    kanji_ids, kanji_grades = generate_kanji(args.force)
    bands: dict[str, int] = load_frequency_bands(args.force)
    rank_by_pair, rank_by_lemma = load_bccwj_ranks(args.force)
    generate_vocabulary(
        kanji_ids, kanji_grades, args.force, bands, rank_by_pair, rank_by_lemma
    )

    print("\nDone. Rebuild the DB:")
    print("  python3 pipeline/generate.py --no-sentences")


if __name__ == "__main__":
    main()
