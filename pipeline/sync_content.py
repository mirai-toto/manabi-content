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
from collections import defaultdict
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
    """surface form → JMdict frequency band, 1 (most common) to 50.

    JMdict tags a form with `nf01`-`nf48`, bands of about 500 words each from a
    newspaper corpus. A form marked common by `ichi1`, `news1` or `spec1` with
    no band gets 49, so it still sorts ahead of everything unranked. A form
    marked only by `gai1` — the common *loanword* list — gets 50, behind the
    rest: that a loanword is well known is weak evidence that a learner needs
    it, and scoring ジュエリー like すみません filled the roster with imports. A
    form with no priority tag is absent, which the caller reads as "no evidence
    it is common".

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
                        elif tag in ("ichi1", "news1", "spec1"):
                            band = difficulty.BAND_COMMON_UNBANDED
                        elif tag == "gai1":
                            band = difficulty.BAND_LOANWORD_UNBANDED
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


def load_corpus(force: bool) -> frequency.Corpus:
    _ensure(BCCWJ_PATH, force, _fetch_bccwj)
    print("  Reading BCCWJ word counts…", end="", flush=True)
    corpus: frequency.Corpus = frequency.load(Path(BCCWJ_PATH))
    print(f" {corpus.total:,} tokens")
    return corpus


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

GROUP_SIZE: int = 30
"""Words per study group.

The groups are the unit the app studies and the finest grain any corpus figure
is published at: `coverage.json` gives a share of running Japanese per group,
never per word: a per-word count or rank never leaves this repository, and a
share of thirty words together cannot be turned back into one. NINJAL is
credited for the lists the figures come from."""

COVERAGE_PATH: str = os.path.join(VOCABULARY_DIR, "coverage.json")
"""What each study group buys, in share of running Japanese."""

SENSES_PATH: str = os.path.join(VOCABULARY_DIR, "senses.json")
"""Each word's meanings, one entry per sense per language.

A file of its own, keyed by JMdict id, rather than a field inside
`vocabulary.json`. That file is already 11 MB and every build rewrites it, so
folding another nine megabytes of glosses into it would double the churn on a
tracked file for no gain. `coverage.json` set the precedent."""

VOCABULARY_PATH: str = os.path.join(VOCABULARY_DIR, "vocabulary.json")
"""One file, not five.

The level used to be the file name — `vocabulary_n5.json` through `_n1.json` —
so a word could not change difficulty without moving between files, could not
have no difficulty, and had nowhere to record why it had the one it did.
Difficulty is a column now, so the roster is one file.
"""


def _separate_homographs(
    candidates: list[dict], corpus: frequency.Corpus
) -> tuple[int, int]:
    """Write colliding entries in kanji, and drop the ones kanji cannot part.

    Two different words can want the same written form. 居る "to be" and 要る
    "to need" are both tagged `uk`, so both ask to be written いる. The roster
    holds one row per written form, and the rule used to be that whichever
    JMdict id came first kept it — which handed いる to 要る and left the app
    with no word for "to be" at all.

    A word that collides is written in its kanji instead, which is what a
    dictionary does. Of 54 collisions, 24 separate this way. The rest are kana
    on both sides — コート is both "coat" and "court" — and Japanese really
    does write those the same, so one of each pair still has to go. The lowest
    JMdict id keeps the form there, not because it deserves it but because a
    rebuild has to land in the same place twice.

    Returns (entries rewritten in kanji, entries dropped).
    """
    by_form: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for entry in candidates:
        by_form[(entry["word"], entry["reading"])].append(entry)

    separated = 0
    for group in by_form.values():
        if len(group) < 2:
            continue
        # The commonest of them keeps the plain spelling and the rest are
        # written out. Rewriting all of them would be worse than the problem:
        # ある is written ある, and forcing it to 有る to keep it apart from
        # 或る teaches a spelling almost nobody uses.
        group.sort(key=lambda e: -corpus.lemma_count(e["_measureAs"]))
        for entry in group[1:]:
            kanji = entry["_kanjiForm"]
            if kanji and kanji != entry["word"]:
                entry["word"] = kanji
                separated += 1

    taken: set[tuple[str, str]] = set()
    doomed: set[int] = set()
    for entry in sorted(candidates, key=lambda e: int(e["jmdictId"])):
        key = (entry["word"], entry["reading"])
        if key in taken:
            doomed.add(id(entry))
            continue
        taken.add(key)

    if doomed:
        # Filtered in place, in the original order: the corpus join reads this
        # list positionally and a reshuffle here would be invisible until the
        # ranks came out wrong.
        candidates[:] = [e for e in candidates if id(e) not in doomed]
    return separated, len(doomed)


def generate_vocabulary(
    kanji_ids: set[int],
    kanji_grades: dict[int, int | None],
    force: bool,
    bands: dict[str, int],
    corpus: frequency.Corpus,
) -> None:
    print("\n── Vocabulary ───────────────────────────────────────────────")
    _ensure(JMDICT_PATH, force, _fetch_jmdict)

    print("  Loading JMdict…", end="", flush=True)
    with open(JMDICT_PATH, encoding="utf-8") as f:
        jmdict = json.load(f)
    print(" done")

    # Pass one: every usable entry, with everything that does not depend on the
    # corpus. The corpus join has to see the whole list at once — it gives each
    # BCCWJ row to a single word — so it cannot happen inside this loop.
    print("  Reading JMdict entries…", end="", flush=True)
    candidates: list[dict] = []
    skipped_no_meaning: int = 0
    skipped_no_form: int = 0

    for word in jmdict.get("words", []):
        if not jmdict_roster.is_common(word):
            continue

        meanings: dict[str, list[str]] = {}
        pos_str: str = ""
        senses: list[dict] = []
        position: dict[str, int] = {}
        for sense in word.get("sense", []):
            if not pos_str:
                pos_str = _normalise_pos(sense.get("partOfSpeech", []))

            # A sense's glosses, kept apart per language. jmdict-all merges
            # every language's own sense list into one array, so a sense often
            # carries glosses in one language and nothing in the others; its
            # position has to be counted per language or English sense 7 would
            # be numbered 23 on screen.
            per_language: dict[str, list[str]] = {}
            for gloss in sense.get("gloss", []):
                lang = LANG_MAP.get(gloss.get("lang", "eng"))
                if lang is None:
                    continue
                per_language.setdefault(lang, []).append(gloss["text"])
                meanings.setdefault(lang, []).append(gloss["text"])

            # JMdict's own usage note, verbatim. "as 〜にする,〜とする" is the
            # editors' text, not something inferred here, and it is the most
            # teachable part of an entry: 1,713 of them across the roster were
            # read and thrown away on every build until now.
            note: str = "; ".join(sense.get("info", []))
            kinds: list[str] = [
                p for p in sense.get("partOfSpeech", []) if p in ("vt", "vi")
            ]
            for lang, texts in per_language.items():
                position[lang] = position.get(lang, 0) + 1
                senses.append({
                    "locale": lang,
                    "position": position[lang],
                    "glosses": "; ".join(texts),
                    "note": note,
                    "kind": kinds[0] if kinds else "",
                })

        merged: dict[str, str] = {
            lang: "; ".join(texts) for lang, texts in meanings.items()
        }
        if not merged:
            skipped_no_meaning += 1
            continue

        forms = jmdict_roster.choose_forms(word)
        if forms is None:
            skipped_no_form += 1
            continue
        surface, reading = forms

        candidates.append({
            "word": surface,
            "reading": reading,
            "pos": pos_str,
            "jmdictId": word["id"],
            "meanings": merged,
            "_senses": senses,
            "_kanjiForm": jmdict_roster.kanji_form(word),
            "_measureAs": jmdict_roster.any_kanji(word) or surface,
        })

    print(f" {len(candidates):,} candidates")
    if skipped_no_meaning or skipped_no_form:
        print(
            f"    skipped {skipped_no_meaning} with no usable meaning, "
            f"{skipped_no_form} with no usable written form"
        )

    separated, collided = _separate_homographs(candidates, corpus)
    if separated or collided:
        print(
            f"    {separated} written in kanji to tell them apart, "
            f"{collided} dropped as indistinguishable"
        )

    for entry in candidates:
        surface, reading = entry["word"], entry["reading"]
        entry["freqBand"] = min(
            (b for b in (bands.get(surface), bands.get(reading)) if b is not None),
            default=None,
        )
        grades: list[int | None] = []
        has_unknown_kanji = False
        for ch in dict.fromkeys(surface):
            code = ord(ch)
            if code in kanji_ids:
                grades.append(kanji_grades.get(code))
            elif "\u4e00" <= ch <= "\u9fff":
                has_unknown_kanji = True
        entry["_grades"] = grades
        entry["_unknownKanji"] = has_unknown_kanji

    # Pass two: the corpus join, then the score it feeds.
    print("  Matching against the corpus…", end="", flush=True)
    counts: dict[tuple[str, str], int] = corpus.match(
        [(c["word"], c["reading"], c["pos"]) for c in candidates]
    )
    ranks: dict[tuple[str, str], int] = frequency.ranks_from(counts)
    print(
        f" {len(counts):,} of {len(candidates):,} matched, "
        f"{sum(counts.values()) / corpus.total:.1%} of the corpus"
    )

    for entry in candidates:
        key = (entry["word"], entry["reading"])
        entry["freqRank"] = ranks.get(key)
        entry["corpusShare"] = counts.get(key, 0) / corpus.total
        entry["difficulty"] = difficulty.score(
            entry["freqBand"],
            entry["_grades"],
            entry["_unknownKanji"],
            entry["freqRank"],
            entry["pos"],
        )
        entry["difficultySource"] = difficulty.source_of(
            entry["freqBand"], entry["_grades"], entry["freqRank"], entry["pos"]
        )

    def implied_rank(entry: dict) -> int:
        """Where a word sits in one frequency order, measured or not."""
        rank: int | None = entry["freqRank"]
        return rank if rank is not None else difficulty.equivalent_rank(
            entry["freqBand"]
        )

    # Cut by frequency evidence, with the difficulty score breaking ties.
    #
    # Cutting by the difficulty score was wrong, and wrong in a way that was
    # hard to see. That score blends frequency with the school grade of each
    # kanji, and the kanji term is worth up to 350 of 1000 — comparable to the
    # whole frequency range. A kana-only loanword has no kanji to pay for, so
    # ジュエリー and メソポタミア outscored 7,919 words the corpus had measured,
    # and took their place in the roster.
    #
    # The score still decides how hard a word is to learn, and still orders the
    # dictionary. It is the wrong question for "does this word belong in the
    # app at all", which is a question about frequency alone.
    candidates.sort(key=lambda c: (implied_rank(c), c["difficulty"], c["word"]))
    entries: list[dict] = candidates[:ROSTER_LIMIT]

    # Levels are cut on the frequency order of the roster, not on the difficulty
    # order, because a level claims a share of running Japanese.
    #
    # One frequency order covers the whole roster. A measured word uses its
    # corpus rank; a word the corpus cannot attribute uses the rank its JMdict
    # list implies, on the same scale. Sorting the unmeasured ones to the end
    # instead looks tidier and is wrong: it put 一つ, 四月 and 日本人, which
    # UniDic counts in pieces, in the rarest level.
    def study_order(entry: dict) -> tuple[int, int, str]:
        """Commonest first. The score breaks ties, not the spelling."""
        return implied_rank(entry), entry["difficulty"], entry["word"]

    # A word has a real position when the corpus measured it or JMdict bands
    # it. Common-list membership alone gives every such word the same implied
    # rank, so it is not a position and those words go to the last level.
    def has_position(entry: dict) -> bool:
        band: int | None = entry["freqBand"]
        return entry["freqRank"] is not None or (
            band is not None and band <= difficulty.FREQ_BANDS
        )

    ranked: list[dict] = sorted(
        (c for c in entries if has_position(c)), key=study_order
    )
    unranked: list[dict] = sorted(
        (c for c in entries if not has_position(c)), key=study_order
    )
    by_frequency: list[dict] = ranked + unranked
    level_of: dict[tuple[str, str], int] = difficulty.assign_levels(
        [(c["word"], c["reading"]) for c in ranked],
        [(c["word"], c["reading"]) for c in unranked],
    )

    for entry in entries:
        entry["vocabularyLevel"] = level_of[(entry["word"], entry["reading"])]

    # Groups of thirty, cut in the same frequency order, numbered from one
    # inside each level. This is the finest grain the shipped database sees.
    groups: list[dict] = []
    for level in range(1, difficulty.LEVEL_COUNT + 1):
        in_level: list[dict] = [
            c for c in by_frequency if c["vocabularyLevel"] == level
        ]
        for offset in range(0, len(in_level), GROUP_SIZE):
            chunk: list[dict] = in_level[offset:offset + GROUP_SIZE]
            number: int = offset // GROUP_SIZE + 1
            for entry in chunk:
                entry["groupIndex"] = number
            groups.append({
                "level": level,
                "group": number,
                "words": len(chunk),
                "share": sum(c["corpusShare"] for c in chunk),
            })

    reached: float = sum(c["corpusShare"] for c in entries)
    measured: int = sum(1 for c in entries if c["corpusShare"] > 0)
    print(
        f"  Roster covers at least {reached:.1%} of the corpus "
        f"({measured:,} of {len(entries):,} words measured)"
    )
    running: float = 0.0
    for level in range(1, difficulty.LEVEL_COUNT + 1):
        in_level = [c for c in entries if c["vocabularyLevel"] == level]
        share: float = sum(c["corpusShare"] for c in in_level)
        running += share
        count: int = sum(1 for g in groups if g["level"] == level)
        print(
            f"    level {level}: {len(in_level):>6,} words  {count:>4} groups  "
            f"+{share:>5.1%}  reaches {running:.1%}"
        )

    # The senses travel in their own file, keyed by JMdict id.
    senses_by_id: dict[str, list[dict]] = {
        entry["jmdictId"]: entry["_senses"]
        for entry in entries
        if entry["_senses"]
    }

    # Per-word corpus figures stop here. They are what the licence asks us not
    # to republish, and the group shares above carry everything the app shows.
    # Per-word corpus figures stop here, and so does every working field.
    # Anything named with a leading underscore was scaffolding for the build;
    # `_kanjiForm` and `_measureAs` rode out into the committed file once and
    # this is what stops the next one doing the same.
    for entry in entries:
        del entry["corpusShare"]
        del entry["freqRank"]
        for key in [k for k in entry if k.startswith("_")]:
            del entry[key]

    os.makedirs(VOCABULARY_DIR, exist_ok=True)
    for stale in glob.glob(os.path.join(VOCABULARY_DIR, "vocabulary_n*.json")):
        os.remove(stale)
        print(f"    removed {os.path.basename(stale)}")
    with open(VOCABULARY_PATH, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    print(f"  vocabulary.json: {len(entries):,} entries of {len(candidates):,}")
    with open(COVERAGE_PATH, "w", encoding="utf-8") as f:
        json.dump(groups, f, ensure_ascii=False, indent=2)
    print(f"  coverage.json: {len(groups):,} groups")
    with open(SENSES_PATH, "w", encoding="utf-8") as f:
        json.dump(senses_by_id, f, ensure_ascii=False)
    rows: int = sum(len(v) for v in senses_by_id.values())
    notes: int = sum(1 for v in senses_by_id.values() for x in v if x["note"])
    print(
        f"  senses.json: {rows:,} senses over {len(senses_by_id):,} words, "
        f"{notes:,} with a usage note"
    )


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
    corpus: frequency.Corpus = load_corpus(args.force)
    generate_vocabulary(kanji_ids, kanji_grades, args.force, bands, corpus)

    print("\nDone. Rebuild the DB:")
    print("  python3 pipeline/generate.py --no-sentences")


if __name__ == "__main__":
    main()
