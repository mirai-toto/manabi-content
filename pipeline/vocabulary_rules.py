"""The vocabulary rules: how JMdict and BCCWJ turn into words, scores and levels.

Used by pipeline/sync_vocabulary.py for two different jobs:

- **Facts**: each word's spelling, meanings, senses, frequency band and
  difficulty, recomputed from the pinned sources on every sync.
- **Proposals**: which words the rules would teach, and at which level. The
  rules chose the current curriculum once; now they only suggest changes to
  it, and docs/01_philosophy.md says why.

BCCWJ counts are NINJAL's (see pipeline/frequency.py): a per-word count or rank
never leaves this module's callers. Only the difficulty and the share of a
group of thirty words reach the database.

BCCWJ can be paused (content/sources.json). Then it is not read at all: every
word has no corpus rank, so its score and its level come from JMdict's bands,
and its corpus share is None, for the caller to keep what the database holds.
"""

import gzip
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import difficulty
import fetch
import frequency
import jmdict_roster
import sources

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


def load_frequency_bands() -> dict[str, int]:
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
    jmdict_raw: str = fetch.ensure("jmdict/raw_xml")

    print("  Reading JMdict frequency bands…", end="", flush=True)
    bands: dict[str, int] = {}
    with gzip.open(jmdict_raw, "rb") as raw:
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


def load_corpus() -> frequency.Corpus | None:
    """BCCWJ's counts, or None while it is paused."""
    if sources.is_paused("bccwj"):
        print("  BCCWJ is paused (content/sources.json): scoring from JMdict's bands")
        return None
    bccwj: str = fetch.ensure("bccwj/main_goihyo")
    print("  Reading BCCWJ word counts…", end="", flush=True)
    corpus: frequency.Corpus = frequency.load(Path(bccwj))
    print(f" {corpus.total:,} tokens")
    return corpus


def kanji_grades(db: sqlite3.Connection) -> dict[int, int | None]:
    """The kanji the app teaches, by code point, and each one's school grade.

    A word links to, and is scored by, only these.
    """
    return dict(db.execute("SELECT id, grade FROM kanjis").fetchall())


ROSTER_LIMIT: int = 12_000
"""How many words the rules would teach.

JMdict vouches for 22,649. That is 2.7x what shipped and includes
アメリカ合衆国 and シーア派 — common is not the same as worth teaching. The
proposals compare our words with the first ROSTER_LIMIT in frequency order.
"""

GROUP_SIZE: int = 30
"""Words per study group: the unit the app studies, and the finest grain a
corpus share is published at, so no per-word count can be read back from it."""


def _separate_homographs(
    candidates: list[dict], corpus: frequency.Corpus | None, spellings: dict[str, str]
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

    Without BCCWJ (paused), the word that has the plain spelling in the
    database keeps it, so a pause changes no spelling: `spellings` is each
    taught word's spelling by JMdict id.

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
        if corpus is not None:
            group.sort(key=lambda e: -corpus.lemma_count(e["_measureAs"]))
        else:
            group.sort(key=lambda e: (spellings.get(e["jmdictId"]) != e["word"], int(e["jmdictId"])))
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



def _entry_label(word: dict) -> str:
    """A JMdict entry as a reader finds it: its first written form, its id."""
    forms: list[dict] = word.get("kanji", []) + word.get("kana", [])
    return f"{forms[0]['text'] if forms else '?'} ({word['id']})"


def _sample(labels: list[str], size: int = 5) -> str:
    """A few of the entries a rule skipped, so a large count can be judged."""
    if not labels:
        return ""
    more = f", … {len(labels) - size} more" if len(labels) > size else ""
    return ": " + ", ".join(labels[:size]) + more


def read_candidates(kanji: dict[int, int | None], spellings: dict[str, str] | None = None) -> list[dict]:
    """Every common JMdict entry, with its facts and its scores.

    Each candidate holds `word`, `reading`, `pos`, `jmdictId`, `meanings`
    (locale to glosses), `senses`, `freqBand`, `difficulty` and
    `difficultySource`, plus `freqRank` and `corpusShare`, which are NINJAL's
    and stay off the database. `kanji` is `kanji_grades()`; `spellings`, the
    taught words' spellings by JMdict id, settles homographs while BCCWJ is
    paused, when `freqRank` is None and `corpusShare` None for every entry.
    """
    jmdict_path: str = fetch.ensure("jmdict/json")
    bands: dict[str, int] = load_frequency_bands()
    corpus: frequency.Corpus | None = load_corpus()

    print("  Loading JMdict…", end="", flush=True)
    with open(jmdict_path, encoding="utf-8") as f:
        jmdict = json.load(f)
    print(" done")

    # Pass one: every usable entry, with everything that does not depend on the
    # corpus. The corpus join has to see the whole list at once — it gives each
    # BCCWJ row to a single word — so it cannot happen inside this loop.
    print("  Reading JMdict entries…", end="", flush=True)
    candidates: list[dict] = []
    skipped_no_meaning: list[str] = []
    skipped_no_form: list[str] = []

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

            # JMdict's own usage note, verbatim: "as 〜にする,〜とする" is the
            # editors' text, and the most teachable part of an entry.
            note: str = "; ".join(sense.get("info", []))
            # The sense's own labels, in this order: transitivity off its part
            # of speech, then its usage, subject and dialect tags. Every one
            # needs a text in content/sense_labels.json (tools/check.py).
            labels: list[str] = [p for p in sense.get("partOfSpeech", []) if p in ("vt", "vi")]
            labels += sense.get("misc", []) + sense.get("field", []) + sense.get("dialect", [])
            for lang, texts in per_language.items():
                position[lang] = position.get(lang, 0) + 1
                senses.append({
                    "locale": lang,
                    "position": position[lang],
                    "glosses": "; ".join(texts),
                    "note": note,
                    "labels": ",".join(dict.fromkeys(labels)),
                })

        merged: dict[str, str] = {
            lang: "; ".join(texts) for lang, texts in meanings.items()
        }
        if not merged:
            skipped_no_meaning.append(_entry_label(word))
            continue

        forms = jmdict_roster.choose_forms(word)
        if forms is None:
            skipped_no_form.append(_entry_label(word))
            continue
        surface, reading = forms

        candidates.append({
            "word": surface,
            "reading": reading,
            "pos": pos_str,
            "jmdictId": word["id"],
            "meanings": merged,
            "senses": senses,
            "_kanjiForm": jmdict_roster.kanji_form(word),
            "_measureAs": jmdict_roster.any_kanji(word) or surface,
        })

    print(f" {len(candidates):,} candidates")
    if skipped_no_meaning or skipped_no_form:
        print(f"    skipped {len(skipped_no_meaning)} with no usable meaning{_sample(skipped_no_meaning)}")
        print(f"    skipped {len(skipped_no_form)} with no usable written form{_sample(skipped_no_form)}")

    separated, collided = _separate_homographs(candidates, corpus, spellings or {})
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
            if code in kanji:
                grades.append(kanji[code])
            elif "一" <= ch <= "鿿":
                has_unknown_kanji = True
        entry["_grades"] = grades
        entry["_unknownKanji"] = has_unknown_kanji

    # Pass two: the corpus join, then the score it feeds.
    counts: dict[tuple[str, str], int] = {}
    ranks: dict[tuple[str, str], int] = {}
    if corpus is not None:
        print("  Matching against the corpus…", end="", flush=True)
        counts = corpus.match([(c["word"], c["reading"], c["pos"]) for c in candidates])
        ranks = frequency.ranks_from(counts)
        print(
            f" {len(counts):,} of {len(candidates):,} matched, "
            f"{sum(counts.values()) / corpus.total:.1%} of the corpus"
        )

    for entry in candidates:
        key = (entry["word"], entry["reading"])
        entry["freqRank"] = ranks.get(key)
        entry["corpusShare"] = counts.get(key, 0) / corpus.total if corpus is not None else None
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
    return candidates


def implied_rank(entry: dict) -> int:
    """Where a word sits in one frequency order, measured or not."""
    rank: int | None = entry["freqRank"]
    return rank if rank is not None else difficulty.equivalent_rank(entry["freqBand"])


def study_order(entry: dict) -> tuple[int, int, str]:
    """Commonest first. The score breaks ties, not the spelling."""
    return implied_rank(entry), entry["difficulty"], entry["word"]


def has_position(entry: dict) -> bool:
    """A word has a real position when the corpus measured it or JMdict bands
    it. Common-list membership alone gives every such word the same implied
    rank, so it is not a position and those words go to the last level."""
    band: int | None = entry["freqBand"]
    return entry["freqRank"] is not None or (
        band is not None and band <= difficulty.FREQ_BANDS
    )


def rule_levels(candidates: list[dict]) -> dict[str, int]:
    """The words the rules would teach, by JMdict id, with the level they would
    give each.

    The roster is cut by frequency evidence, with the difficulty score breaking
    ties. Cutting by the score was wrong: its kanji term is worth up to 350 of
    1000, so a kana-only loanword (ジュエリー, メソポタミア) outscored thousands of
    words the corpus had measured. The score decides how hard a word is to
    learn; whether it belongs in the app is a question about frequency alone.

    Levels are cut on one frequency order over the whole roster: a measured
    word uses its corpus rank, an unmeasured one the rank its JMdict band
    implies. Sorting the unmeasured ones to the end instead put 一つ, 四月 and
    日本人, which UniDic counts in pieces, in the rarest level.
    """
    roster: list[dict] = sorted(candidates, key=study_order)[:ROSTER_LIMIT]
    ranked: list[dict] = [c for c in roster if has_position(c)]
    unranked: list[dict] = [c for c in roster if not has_position(c)]
    by_form: dict[tuple[str, str], int] = difficulty.assign_levels(
        [(c["word"], c["reading"]) for c in ranked],
        [(c["word"], c["reading"]) for c in unranked],
    )
    return {c["jmdictId"]: by_form[(c["word"], c["reading"])] for c in roster}
