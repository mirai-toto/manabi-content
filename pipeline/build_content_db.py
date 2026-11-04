"""
Generates dist/manabi_do_content.db from the JSON source files.

Run from the repo root:
    python3 pipeline/build_content_db.py

Commit the output file. The app copies it on first install — no runtime
parsing or seeding loop.

To add multilingual translations, run pipeline/gen_translations.py first,
then re-run this script.

Sentence exercises use Tatoeba (CC BY 2.0, tatoeba.org). The script
downloads and caches the required dump files in data/tatoeba/ on first
run (~60 MB total). Pass --no-sentences to skip the sentence step.
"""

import re
import json
import sqlite3
import os
import sys
import tarfile
import urllib.request
from collections import defaultdict
from typing import Final

from janome.tokenizer import Tokenizer
from sources import download_url

SCHEMA_VERSION_PATH = "schema/version.txt"


def _schema_version() -> int:
    """Read the schema version this repo builds against.

    The app owns the schema, because drift generates its code from
    `schema.drift`. This repo vendors a copy under `schema/` and records the
    version beside it. The app refuses a database whose version does not match
    its own, so the two repos fail loudly instead of drifting apart.
    """
    with open(SCHEMA_VERSION_PATH, encoding="utf-8") as f:
        raw = f.read().strip()
    if not raw.isdigit():
        raise SystemExit(f"{SCHEMA_VERSION_PATH} must hold a number, found {raw!r}")
    return int(raw)

_tokenizer = Tokenizer()


def _is_kana(ch: str) -> bool:
    return ("぀" <= ch <= "ゟ") or ("゠" <= ch <= "ヿ")


def _katakana_to_hiragana(ch: str) -> str:
    """Shift a katakana letter to its hiragana twin.

    Only ァ–ヶ have twins. The marks that share the block — ー, ・, ヽ, ヾ —
    do not, and shifting them produces unrelated characters: ー became ゜,
    which then fails reading alignment for every word that holds it.
    """
    return chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch


def _annotate_mixed(orig: str, hira: str) -> str:
    """
    Annotate a mixed kanji+kana morpheme by aligning kana characters in orig
    as anchors against the hiragana reading.

    Examples:
      "彼ら" / "かれら"     → "{彼|かれ}ら"
      "追いつい" / "おいつい" → "{追|お}いつい"
      "飛び込む" / "とびこむ" → "{飛|と}び{込|こ}む"

    Falls back to plain orig if alignment fails (e.g. katakana mismatch).
    This is safe because _splitAnnotation handles plain chars individually,
    so there is no risk of annotation straddling a word boundary.
    """
    result = ""
    hira_pos = 0
    kanji_buf = ""
    i = 0

    while i < len(orig):
        ch = orig[i]
        if _is_kana(ch):
            if kanji_buf:
                ch_h = _katakana_to_hiragana(ch)
                # Search from hira_pos+1 so the pending kanji group gets at
                # least one reading character. Without this, a word like 客引き
                # (reading きゃくひき) would find き at index 0 → empty reading.
                anchor = hira.find(ch_h, hira_pos + 1)
                if anchor == -1:
                    anchor = hira.find(ch_h, hira_pos)
                if anchor == -1:
                    return orig  # alignment failed — fall back
                kanji_reading = hira[hira_pos:anchor]
                result += "{" + kanji_buf + "|" + kanji_reading + "}"
                hira_pos = anchor
                kanji_buf = ""
            # Consume consecutive kana from orig, advancing hira in parallel.
            while i < len(orig) and _is_kana(orig[i]):
                ch_o = orig[i]
                ch_h = _katakana_to_hiragana(ch_o)
                if hira_pos >= len(hira) or hira[hira_pos] != ch_h:
                    return orig  # alignment failed
                result += ch_o
                hira_pos += 1
                i += 1
        else:
            kanji_buf += ch
            i += 1

    # Trailing kanji group (morpheme ends with kanji, e.g. "話し合う" → "は")
    if kanji_buf:
        kanji_reading = hira[hira_pos:]
        if kanji_reading:
            result += "{" + kanji_buf + "|" + kanji_reading + "}"
        else:
            result += kanji_buf

    return result


# 何 is read なん before a counter and before だ / です / の, and なに on its
# own. IPADIC carries one reading per entry and offers ナニ, so 何ですか came
# out なにですか. Only the unambiguous positions are corrected: 何で is なんで
# or なにで depending on what is meant, and 何か is なにか, so neither is listed.
_NAN_COUNTERS: Final[frozenset[str]] = frozenset(
    "人時年月日回個番歳台冊枚度名秒分円階"
)
_NAN_FOLLOWERS: Final[tuple[str, ...]] = ("だ", "です", "でしょ", "の")


def _nan_before(following: str) -> bool:
    """Whether 何 followed by `following` is read なん rather than なに."""
    if not following:
        return False
    if following[0] in _NAN_COUNTERS:
        return True
    return following.startswith(_NAN_FOLLOWERS)


def _annotate(text: str) -> str:
    """Return text with kanji groups annotated as {kanji|reading}.

    Readings come from the analyser, which reads the sentence rather than
    guessing from the characters. That is the whole difference: 怒ってる is
    おこ and not いか, 君は is きみ and not the suffix くん, 人だ is ひと and not
    the counter にん, and 今一人 stays 今 + 一人 instead of being read as the
    word 今一.
    """
    if not text:
        return ""
    out = ""
    tokens = list(_tokenizer.tokenize(text))
    for index, token in enumerate(tokens):
        orig: str = token.surface
        hira: str = _token_reading(token)
        if orig == "何" and hira == "なに":
            following = tokens[index + 1].surface if index + 1 < len(tokens) else ""
            if _nan_before(following):
                hira = "なん"
        has_kanji = any("一" <= c <= "鿿" for c in orig)
        if not has_kanji or not hira or hira == orig:
            out += orig
            continue
        if any(_is_kana(c) for c in orig):
            # Mixed kanji+kana morpheme: split at kana anchor points so each
            # kanji group gets its own {kanji|reading} annotation. This avoids
            # the old {whole-compound|reading} form that straddled word
            # boundaries in the fill-in-the-blank split.
            out += _annotate_mixed(orig, hira)
        else:
            out += "{" + orig + "|" + hira + "}"
    return out


def _token_reading(token) -> str:
    """A token's reading in hiragana, or "" when the dictionary has none."""
    reading: str = token.reading
    if not reading or reading == "*":
        return ""
    return "".join(_katakana_to_hiragana(c) for c in reading)


def _substring_matches(
    word: str, ranked: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    """Sentences holding `word` as plain text, best first.

    For the words the tokeniser never emits whole. It splits numbers and
    counters — 二十 is 二 plus 十, 一人 is 一 plus 人 — so without this they
    would have no example at all. A substring is sound from two characters up;
    it is the single character that matches a fragment of a larger word, which
    is why the caller does not come here for one.
    """
    found: list[tuple[int, str]] = []
    for sid, text in ranked:
        if word in text:
            found.append((sid, text))
            if len(found) >= MAX_SENTENCES_PER_WORD:
                break
    return found


def _index_sentences(
    jp_sents: dict[int, str],
) -> tuple[dict[str, set[int]], dict[tuple[str, str], set[int]]]:
    """Index sentences by the words they contain, by spelling and by reading.

    A substring test cannot tell a word from a fragment, so 反対投票多数。
    answered to 反, 票 and 数 — none of which occur in it as words. Nor can it
    see past an inflection, so 食べる never matched 食べました. Tokenising each
    sentence once settles both, and turns a 12,000 x 244,064 scan into a
    dictionary lookup.

    The reading index keys on the surface form only. A token's reading belongs
    to the surface it was found as, so 食べ reads たべ; pairing that reading
    with the base form would claim 食べる reads たべ.
    """
    by_form: dict[str, set[int]] = defaultdict(set)
    by_reading: dict[tuple[str, str], set[int]] = defaultdict(set)
    for sid, text in jp_sents.items():
        for token in _tokenizer.tokenize(text):
            surface: str = token.surface
            base: str = token.base_form
            if surface:
                by_form[surface].add(sid)
                reading: str = _token_reading(token)
                if reading:
                    by_reading[(surface, reading)].add(sid)
            if base and base != "*" and base != surface:
                by_form[base].add(sid)
    return by_form, by_reading


TATOEBA_CACHE = "data/tatoeba"
TATOEBA_SENTENCES_URL: str = download_url("tatoeba", "sentences")
TATOEBA_LINKS_URL: str = download_url("tatoeba", "links")
MAX_SENTENCES_PER_WORD = 3
MAX_SENTENCE_LEN = 40
TARGET_LANGS = {"eng", "fra", "deu", "spa", "ita", "por", "rus"}
OUT_PATH: str = "dist/manabi_do_content.db"
VOCABULARY_PATH: str = "content/vocabulary/vocabulary.json"
COVERAGE_PATH: str = "content/vocabulary/coverage.json"
SENSES_PATH: str = "content/vocabulary/senses.json"
GRAMMAR_ROOT = "content/grammar"
SVG_DIR = "content/characters/kanji_svg"
LEVELS = [("n5", "N5"), ("n4", "N4"), ("n3", "N3"), ("n2", "N2"), ("n1", "N1")]


SCHEMA_PATH = "schema/content.drift"


def _to_plain_sql(drift_file: str) -> str:
    """Turn a drift schema file into SQL plain sqlite3 can execute.

    Mirrors `_toPlainSql` in manabi_do/test/schema_test.dart, which asserts the
    two stay in agreement. Only two drift-isms need handling:
      * a trailing `) AS RowName;` naming the generated Dart row class
      * DATETIME / BOOLEAN, which drift stores as INTEGER
    """
    sql = re.sub(r"^\s*--.*$", "", drift_file, flags=re.MULTILINE)
    sql = re.sub(r"\)\s*AS\s+\w+\s*;", ");", sql)
    sql = re.sub(r"\bDATETIME\b", "INTEGER", sql)
    sql = re.sub(r"\bBOOLEAN\b", "INTEGER", sql)
    return sql


def create_tables(db: sqlite3.Connection) -> None:
    """Create the schema from the single source of truth shared with drift."""
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        db.executescript(_to_plain_sql(f.read()))


def insert_kanji(db: sqlite3.Connection, slug: str, jlpt: str) -> int:
    path = f"content/characters/kanji_{slug}.json"
    with open(path, encoding="utf-8") as f:
        entries = json.load(f)

    kanji_rows = []
    tr_rows = []
    for k in entries:
        kanji_id = k["id"]
        meanings = k["meanings"]
        on  = "、".join(k.get("on", []))
        kun = "、".join(k.get("kun", []))
        kanji_rows.append((
            kanji_id, k["character"], meanings.get("en", ""), on, kun, jlpt,
            k.get("grade"), k.get("freq"),
        ))
        for locale, meaning in meanings.items():
            tr_rows.append((kanji_id, locale, meaning))

    db.executemany(
        "INSERT INTO kanjis (id, character, meaning, on_reading, kun_reading, jlpt_level, grade, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        kanji_rows,
    )
    db.executemany(
        "INSERT OR REPLACE INTO kanji_translations VALUES (?, ?, ?)",
        tr_rows,
    )
    return len(entries)


def insert_svgs(db: sqlite3.Connection) -> tuple[int, int]:
    """Embed SVG content from SVG_DIR into kanjis.svg. Returns (inserted, missing)."""
    ids: list[int] = [row[0] for row in db.execute("SELECT id FROM kanjis")]
    inserted = 0
    missing = 0
    for kanji_id in ids:
        path = os.path.join(SVG_DIR, f"{kanji_id:05x}.svg")
        if not os.path.exists(path):
            missing += 1
            continue
        with open(path, encoding="utf-8") as f:
            svg = f.read()
        db.execute("UPDATE kanjis SET svg = ? WHERE id = ?", (svg, kanji_id))
        inserted += 1
    return inserted, missing


def insert_vocabulary(db: sqlite3.Connection, kanji_ids: set[int]) -> int:
    """Insert the whole roster from one file.

    There used to be five files, one per JLPT level, and the level came from
    the file name. A word could not change difficulty without moving between
    files and nothing recorded why it had the level it did. The roster is one
    file now and the difficulty is computed.

    The score, its provenance, the coverage band and the study group are read
    from the roster rather than recomputed here. They used to be recomputed,
    which meant two places held the same formula; worse, the frequency rank
    that feeds the score no longer ships with the roster, so recomputing it
    here would now get a different answer from the one the bands were cut on.

    Nothing here writes a JLPT level. A word has no exam level to write: the
    JLPT publishes no vocabulary list, so every "N5 word" in any dataset is
    somebody's guess. The app shows the coverage band instead.
    """
    with open(VOCABULARY_PATH, encoding="utf-8") as f:
        entries = json.load(f)
    with open(SENSES_PATH, encoding="utf-8") as f:
        senses_by_id: dict[str, list[dict]] = json.load(f)

    inserted = 0
    for v in entries:
        meanings = v["meanings"]

        cur = db.execute(
            "INSERT INTO vocabulary_entries (word, reading, meaning, part_of_speech, freq_band, difficulty, difficulty_source, vocabulary_level, group_index) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                v["word"], v["reading"], meanings.get("en", ""), v["pos"],
                v.get("freqBand"), v["difficulty"], v["difficultySource"],
                v["vocabularyLevel"], v["groupIndex"],
            ),
        )
        vocabulary_id: int = cur.lastrowid
        db.executemany(
            "INSERT OR REPLACE INTO vocabulary_translations VALUES (?, ?, ?)",
            [(vocabulary_id, locale, meaning) for locale, meaning in meanings.items()],
        )
        db.executemany(
            "INSERT OR REPLACE INTO vocabulary_senses "
            "(vocabulary_id, locale, position, glosses, note, kind) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    vocabulary_id,
                    sense["locale"],
                    sense["position"],
                    sense["glosses"],
                    sense["note"],
                    sense["kind"],
                )
                for sense in senses_by_id.get(v["jmdictId"], [])
            ],
        )

        links: dict[int, int] = {}
        for position, ch in enumerate(v["word"]):
            code = ord(ch)
            if code in kanji_ids and code not in links:
                links[code] = position
        if links:
            db.executemany(
                "INSERT OR REPLACE INTO vocabulary_kanji (vocabulary_id, kanji_id, position) VALUES (?, ?, ?)",
                [(vocabulary_id, code, pos) for code, pos in links.items()],
            )
        inserted += 1

    return inserted


def insert_coverage_groups(db: sqlite3.Connection) -> int:
    """What each study group buys, as a share of running Japanese.

    Computed by the roster build, which is the only step that sees the corpus.
    """
    with open(COVERAGE_PATH, encoding="utf-8") as f:
        groups = json.load(f)
    db.executemany(
        "INSERT OR REPLACE INTO coverage_groups (vocabulary_level, group_index, word_count, corpus_share) VALUES (?, ?, ?, ?)",
        [(g["level"], g["group"], g["words"], g["share"]) for g in groups],
    )
    return len(groups)


def _is_kanji(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def insert_kana(db: sqlite3.Connection) -> int:
    path = "content/characters/kana.json"
    with open(path, encoding="utf-8") as f:
        d = json.load(f)

    rows = []
    for type_ in ("hiragana", "katakana"):
        for kana_row in d[type_]:
            label = kana_row["label"]
            group = kana_row["group"]
            for slot, entry in enumerate(kana_row["entries"]):
                if entry is None:
                    continue
                rows.append((entry["kana"], entry["romaji"], type_, label, group, slot))

    db.executemany(
        "INSERT INTO kanas (character, romaji, type, row, kana_group, slot) VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def _locale_str(value: str | dict, locale: str) -> str:
    """Resolve a plain string or locale-map {"en": ..., "fr": ...} to a string."""
    if isinstance(value, dict):
        return value.get(locale, value["en"])
    return value


def _open_lesson(path: str, locale: str):
    """Open a locale-specific lesson file. Returns None for non-'en' locales with no translation."""
    locale_file = os.path.join(GRAMMAR_ROOT, f"{path}.{locale}.json")
    if os.path.exists(locale_file):
        return open(locale_file, encoding="utf-8")
    if locale == "en":
        return open(os.path.join(GRAMMAR_ROOT, f"{path}.en.json"), encoding="utf-8")
    return None


def _walk_grammar_index(
    index_path: str, locale: str = "en"
) -> list[tuple[str, str, str, str, str, str, int, int]]:
    """Recursively walk grammar index files.

    Returns (theme_name, theme_description, chapter_title, lesson_path, lesson_title, blocks_json, order_index, difficulty)
    for every lesson reachable from index_path.
    """
    results: list[tuple[str, str, str, str, str, str, int, int]] = []

    def _walk_lessons(path: str, theme: str, theme_desc: str, chapter: str) -> None:
        with open(os.path.join(GRAMMAR_ROOT, path), encoding="utf-8") as f:
            node = json.load(f)
        for i, item in enumerate(node["items"]):
            f = _open_lesson(item["path"], locale)
            if f is None:
                continue
            with f:
                lesson = json.load(f)
            blocks_json = json.dumps(lesson["blocks"], ensure_ascii=False)
            difficulty = int(item.get("difficulty", 1))
            results.append((theme, theme_desc, chapter, item["path"], lesson["title"], blocks_json, i, difficulty))

    with open(os.path.join(GRAMMAR_ROOT, index_path), encoding="utf-8") as f:
        root = json.load(f)

    if root["type"] == "themes":
        for theme_item in root["items"]:
            theme = _locale_str(theme_item["title"], locale)
            theme_desc = _locale_str(theme_item.get("description", ""), locale)
            for chapter_item in theme_item["chapters"]:
                chapter = _locale_str(chapter_item["title"], locale)
                _walk_lessons(chapter_item["path"], theme, theme_desc, chapter)
    else:
        # Flat chapters format — no theme
        for chapter_item in root["items"]:
            chapter = _locale_str(chapter_item["title"], locale)
            _walk_lessons(chapter_item["path"], "", "", chapter)

    return results


def discover_grammar_locales() -> list[str]:
    """Locales that have at least one translated lesson file, 'en' first."""
    locales: set[str] = set()
    for _dirpath, _dirs, filenames in os.walk(GRAMMAR_ROOT):
        for name in filenames:
            parts = name.split(".")
            # lesson files are <stem>.<locale>.json; skip index.json and *.exercises.json
            if len(parts) == 3 and parts[2] == "json" and parts[1] != "exercises":
                locales.add(parts[1])
    return ["en"] + sorted(locales - {"en"})


def insert_grammar(db: sqlite3.Connection, locale: str = "en") -> int:
    with open(os.path.join(GRAMMAR_ROOT, "levels.json"), encoding="utf-8") as f:
        levels = json.load(f)

    total = 0
    for level in levels:
        for theme, theme_desc, chapter, path, title, blocks_json, order_index, difficulty in _walk_grammar_index(
            level["path"], locale
        ):
            db.execute(
                "INSERT INTO grammar_lessons (locale, level, path, theme_name, theme_description, chapter, title, blocks_json, order_index, difficulty)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (locale, level["id"], path, theme, theme_desc, chapter, title, blocks_json, order_index, difficulty),
            )
            total += 1
    return total


def insert_grammar_exercises(db: sqlite3.Connection) -> int:
    """Walk all *.exercises.json files under GRAMMAR_ROOT (excluding basics/) and insert rows."""
    total = 0
    for dirpath, _dirs, filenames in os.walk(GRAMMAR_ROOT):
        # Skip basics — no exercises for reference-level content
        rel_dir = os.path.relpath(dirpath, GRAMMAR_ROOT)
        if rel_dir == "basics" or rel_dir.startswith("basics" + os.sep):
            continue
        for filename in sorted(filenames):
            if not filename.endswith(".exercises.json"):
                continue
            filepath = os.path.join(dirpath, filename)
            with open(filepath, encoding="utf-8") as f:
                data = json.load(f)
            # Derive lesson_path: strip GRAMMAR_ROOT prefix and .exercises.json suffix
            rel_path = os.path.relpath(filepath, GRAMMAR_ROOT)
            lesson_path = rel_path[: -len(".exercises.json")].replace(os.sep, "/")
            for order_index, exercise in enumerate(data.get("exercises", [])):
                db.execute(
                    "INSERT INTO grammar_exercises (lesson_path, order_index, type, data_json)"
                    " VALUES (?, ?, ?, ?)",
                    (
                        lesson_path,
                        order_index,
                        exercise["type"],
                        json.dumps(exercise, ensure_ascii=False),
                    ),
                )
                total += 1
    return total


def _download(url: str, dest: str) -> None:
    print(f"  Downloading {os.path.basename(dest)} …", end="", flush=True)
    urllib.request.urlretrieve(url, dest)
    size_mb = os.path.getsize(dest) / 1024 / 1024
    print(f" {size_mb:.0f} MB")


def _ensure_tatoeba() -> None:
    os.makedirs(TATOEBA_CACHE, exist_ok=True)
    sentences_path = os.path.join(TATOEBA_CACHE, "sentences.tar.bz2")
    links_path = os.path.join(TATOEBA_CACHE, "links.tar.bz2")
    if not os.path.exists(sentences_path):
        _download(TATOEBA_SENTENCES_URL, sentences_path)
    if not os.path.exists(links_path):
        _download(TATOEBA_LINKS_URL, links_path)


def _load_sentences() -> tuple[dict[int, str], dict[str, dict[int, str]]]:
    """Returns (jp_id→text, lang→{id→text}) for short JP sentences and all TARGET_LANGS."""
    path = os.path.join(TATOEBA_CACHE, "sentences.tar.bz2")
    jp: dict[int, str] = {}
    langs: dict[str, dict[int, str]] = {lang: {} for lang in TARGET_LANGS}
    with tarfile.open(path, "r:bz2") as tar:
        member = tar.getmember("sentences.csv")
        f = tar.extractfile(member)
        assert f is not None
        for raw in f:
            line = raw.decode("utf-8", errors="replace").rstrip("\n")
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            sid, lang, text = int(parts[0]), parts[1], parts[2]
            if lang == "jpn" and len(text) <= MAX_SENTENCE_LEN:
                jp[sid] = text
            elif lang in TARGET_LANGS:
                langs[lang][sid] = text
    return jp, langs


def _load_links(jp_ids: set[int], trans_ids: set[int]) -> dict[int, list[int]]:
    """Returns jp_id → [trans_id, …] for known jp/translation sentence ID pairs."""
    path = os.path.join(TATOEBA_CACHE, "links.tar.bz2")
    result: dict[int, list[int]] = defaultdict(list)
    with tarfile.open(path, "r:bz2") as tar:
        member = tar.getmember("links.csv")
        f = tar.extractfile(member)
        assert f is not None
        for raw in f:
            parts = raw.decode("utf-8", errors="replace").rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            a, b = int(parts[0]), int(parts[1])
            if a in jp_ids and b in trans_ids:
                result[a].append(b)
    return result


def populate_sentences(db: sqlite3.Connection) -> int:
    _ensure_tatoeba()

    print("  Loading Tatoeba sentences…", flush=True)
    jp_sents, lang_sents = _load_sentences()
    jp_ids = set(jp_sents.keys())
    all_trans_ids: set[int] = set()
    for sents in lang_sents.values():
        all_trans_ids.update(sents.keys())

    # Build reverse lookup: translation sentence ID → language code
    trans_lang: dict[int, str] = {}
    for lang, sents in lang_sents.items():
        for sid in sents:
            trans_lang[sid] = lang

    print("  Loading Tatoeba links…", flush=True)
    links = _load_links(jp_ids, all_trans_ids)

    # Only a sentence with an English translation can be used, so only those
    # are worth the tokeniser's time.
    usable: dict[int, str] = {
        sid: text
        for sid, text in jp_sents.items()
        if any(trans_lang.get(tid) == "eng" for tid in links.get(sid, []))
    }
    print(f"  Tokenising {len(usable):,} sentences…", flush=True)
    by_form, by_reading = _index_sentences(usable)

    # How many of our languages a sentence is translated into. Picking the
    # shortest match left a French reader reading English: する was shown
    # するな！, which exists only in English, while 1,551 of its 10,365
    # candidates had French. Only 17.9% of Tatoeba's short Japanese sentences
    # carry French at all, and the shortest carry the least — a four-character
    # fragment is nobody's idea of a sentence worth translating.
    languages: dict[int, int] = {
        sid: len({trans_lang[tid] for tid in links.get(sid, []) if tid in trans_lang})
        for sid in usable
    }
    # Best-translated first, shortest to break a tie. This also retires the
    # examples that were too short to teach anything.
    def rank(sid: int) -> tuple[int, int]:
        return (-languages[sid], len(usable[sid]))

    ranked: list[tuple[int, str]] = sorted(
        usable.items(), key=lambda p: rank(p[0])
    )

    vocabulary_rows = db.execute(
        "SELECT id, word, reading FROM vocabulary_entries ORDER BY difficulty"
    ).fetchall()

    total = 0
    for vocabulary_id, word, reading in vocabulary_rows:
        count = 0
        # Reading first, so 数 as かず and 数 as すう collect different
        # sentences. Spelling alone is the fallback, and the only route to an
        # inflected form, whose reading belongs to its surface not its lemma.
        ids: set[int] = by_reading.get((word, reading)) or by_form.get(word, set())
        matched: list[tuple[int, str]]
        if ids:
            matched = sorted(((sid, usable[sid]) for sid in ids), key=lambda p: rank(p[0]))
        elif len(word) >= 2:
            matched = _substring_matches(word, ranked)
        else:
            matched = []
        for sid, jp_text in matched:
            if count >= MAX_SENTENCES_PER_WORD:
                break
            linked_ids = links.get(sid, [])
            if not linked_ids:
                continue

            # Collect one translation per language from linked sentence IDs
            translations: dict[str, str] = {}
            for tid in linked_ids:
                lang = trans_lang.get(tid)
                if lang and lang not in translations:
                    text = lang_sents[lang].get(tid)
                    if text:
                        translations[lang] = text

            # Require at least an English translation
            if "eng" not in translations:
                continue

            furigana = _annotate(jp_text)
            cur = db.execute(
                "INSERT INTO sentences (japanese, target_word, vocabulary_id, furigana) VALUES (?, ?, ?, ?)",
                (jp_text, word, vocabulary_id, furigana),
            )
            sentence_id = cur.lastrowid
            db.executemany(
                "INSERT INTO sentence_translations (sentence_id, locale, translation) VALUES (?, ?, ?)",
                [(sentence_id, lang, text) for lang, text in translations.items()],
            )
            total += 1
            count += 1

    return total


def main() -> None:
    # dist/ is gitignored, so a clean checkout does not have it and
    # sqlite3.connect fails with "unable to open database file".
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    if os.path.exists(OUT_PATH):
        os.remove(OUT_PATH)

    db = sqlite3.connect(OUT_PATH)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")

    create_tables(db)
    db.execute(f"PRAGMA user_version = {_schema_version()}")

    for slug, jlpt in LEVELS:
        print(f"Inserting {jlpt} kanji… ", end="", flush=True)
        n = insert_kanji(db, slug, jlpt)
        print(f"{n} entries")

    print("Embedding kanji SVGs… ", end="", flush=True)
    inserted, missing = insert_svgs(db)
    print(f"{inserted} embedded, {missing} missing")
    if missing:
        print(f"  (run python3 pipeline/download_kanjivg.py to fetch missing SVGs)")

    known_kanji: set[int] = {
        row[0] for row in db.execute("SELECT id FROM kanjis")
    }
    print("Inserting vocabulary… ", end="", flush=True)
    n = insert_vocabulary(db, known_kanji)
    print(f"{n} entries")

    print("Inserting coverage groups… ", end="", flush=True)
    n = insert_coverage_groups(db)
    print(f"{n} groups")

    print("Inserting kana… ", end="", flush=True)
    n = insert_kana(db)
    print(f"{n} entries")

    for locale in discover_grammar_locales():
        print(f"Inserting grammar lessons ({locale})… ", end="", flush=True)
        n = insert_grammar(db, locale)
        print(f"{n} lessons")

    print("Inserting grammar exercises… ", end="", flush=True)
    n = insert_grammar_exercises(db)
    print(f"{n} exercises")

    if "--no-sentences" not in sys.argv:
        print("Inserting sentences (Tatoeba)…")
        n = populate_sentences(db)
        print(f"  {n} sentences total")
    else:
        print("Skipping sentences (--no-sentences)")

    db.commit()
    db.close()

    size_kb = os.path.getsize(OUT_PATH) // 1024
    print(f"\nBuilt {OUT_PATH} ({size_kb} KB)")


if __name__ == "__main__":
    main()
