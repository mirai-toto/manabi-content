"""Tatoeba example sentences: loading, matching words, furigana.

Used by pipeline/sync_sentences.py. Sentences are CC BY 2.0 (tatoeba.org),
fetched and verified by pipeline/fetch.py against sources.lock (~370 MB).
"""

import tarfile
from collections import defaultdict
from dataclasses import dataclass
from typing import Final

from janome.tokenizer import Tokenizer

import fetch

MAX_SENTENCES_PER_WORD = 3
SHORT_SENTENCE_LEN = 40
# At 60 characters the audit found indexed examples for 71 missing words.
# Removing the cap found only 14 more, at the cost of much longer sentences.
MAX_SENTENCE_LEN = 60
TARGET_LANGS = {"eng", "fra", "deu", "spa", "ita", "por", "rus"}
NUMERALS: Final[frozenset[str]] = frozenset("〇一二三四五六七八九十百千万億０１２３４５６７８９0123456789")

_tokenizer = Tokenizer()


def tokenize(text: str) -> list:
    """Janome's tokens for `text`, shared so the dictionary loads once."""
    return list(_tokenizer.tokenize(text))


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


# 何 is read なん before a counter and before だ / です / な / の / て / と, and
# なに on its own. IPADIC carries one reading per entry and offers ナニ, so
# 何ですか came out なにですか. Only the unambiguous positions are corrected:
# 何で is なんで or なにで depending on what is meant, and 何か is なにか, so
# neither is listed. 曜 and 文 stand for 何曜日 and 何文字.
_NAN_COUNTERS: Final[frozenset[str]] = frozenset(
    "人時年月日回個番歳台冊枚度名秒分円階曜文"
)
_NAN_FOLLOWERS: Final[tuple[str, ...]] = ("だ", "です", "でしょ", "な", "の", "て", "と")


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


def _inside_number(word: str, text: str, at: int) -> bool:
    """Whether `word`, found at `at`, is part of a longer number: 二十 in
    二十五, 十 in 二十."""
    before: str = text[at - 1] if at > 0 else ""
    after: str = text[at + len(word)] if at + len(word) < len(text) else ""
    return (word[0] in NUMERALS and before in NUMERALS) or (word[-1] in NUMERALS and after in NUMERALS)


def only_inside_numbers(word: str, text: str) -> bool:
    """Whether every `word` in `text` is part of a longer number, so the
    sentence is not about it: 二十 in 二十五歳. Words of two characters or more
    only: 万 in 一万円 is still about 万."""
    at: int = text.find(word)
    if at < 0 or len(word) < 2:
        return False
    while at >= 0:
        if not _inside_number(word, text, at):
            return False
        at = text.find(word, at + 1)
    return True


def _substring_matches(
    word: str, ranked: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    """Sentences holding `word` as plain text, best first.

    For the words the tokeniser never emits whole. It splits numbers and
    counters — 二十 is 二 plus 十, 一人 is 一 plus 人 — so without this they
    would have no example at all. A substring is sound from two characters up;
    it is the single character that matches a fragment of a larger word, which
    is why the caller does not come here for one. A number word found inside a
    longer number does not count: 二十五 is not about 二十.
    """
    found: list[tuple[int, str]] = []
    for sid, text in ranked:
        if word in text and not only_inside_numbers(word, text):
            found.append((sid, text))
            if len(found) >= MAX_SENTENCES_PER_WORD:
                break
    return found


def _index_sentences(
    jp_sents: dict[int, str],
) -> tuple[dict[str, set[int]], dict[tuple[str, str], set[int]], dict[str, set[int]]]:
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
    only_verb_stem: dict[str, set[int]] = defaultdict(set)
    for sid, text in jp_sents.items():
        verb_stems: set[str] = set()
        other_surfaces: set[str] = set()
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
            if base not in ("", "*", surface) and token.part_of_speech.startswith("動詞,"):
                verb_stems.add(surface)
            else:
                other_surfaces.add(surface)
        for stem in verb_stems - other_surfaces:
            only_verb_stem[stem].add(sid)
    return by_form, by_reading, only_verb_stem


def _load_sentences() -> tuple[dict[int, str], dict[str, dict[int, str]]]:
    """Returns (jp_id→text, lang→{id→text}) for eligible JP sentences and all TARGET_LANGS."""
    path = fetch.ensure("tatoeba/sentences")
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
    path = fetch.ensure("tatoeba/links")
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


@dataclass
class Corpus:
    """The usable Japanese sentences, best first, with their translations.

    Usable means at most MAX_SENTENCE_LEN characters with an English
    translation. `translations` holds one translation per language, the first
    linked one. `ranked` orders every usable sentence by how many of our
    languages it is translated into, then by length: picking the shortest
    match left a French reader reading English (する was shown するな！, which
    exists only in English, while 1,551 of its 10,365 candidates had French).
    """
    texts: dict[int, str]
    translations: dict[int, dict[str, str]]
    short_ranked: list[tuple[int, str]]
    position: dict[int, int]
    """Sentence id to its place in `ranked`."""
    ids_by_text: dict[str, list[int]]
    """Japanese text to every sentence id with that exact text, best first.
    Tatoeba holds duplicates, often with different translations."""
    by_form: dict[str, set[int]]
    by_reading: dict[tuple[str, str], set[int]]
    only_verb_stem: dict[str, set[int]]
    """Surface form to sentences where every token with that surface is an inflected verb."""

    def is_long(self, tatoeba_id: int) -> bool:
        return len(self.texts[tatoeba_id]) > SHORT_SENTENCE_LEN

    def matches(self, word: str, reading: str) -> list[int]:
        """Find short examples for (word, reading), best first.

        Reading first, so 数 as かず and 数 as すう collect different sentences.
        Spelling alone is the fallback, and the only route to an inflected
        form, whose reading belongs to its surface not its lemma. Words of two
        or more characters the tokeniser never emits whole fall back to a
        substring search.
        """
        ids: list[int] = [
            sid for sid in self.by_reading.get((word, reading), set()) if not self.is_long(sid)
        ] or [
            sid for sid in self.by_form.get(word, set()) if not self.is_long(sid)
        ]
        if ids:
            return sorted(ids, key=self.position.__getitem__)
        if len(word) >= 2:
            return [sid for sid, _ in _substring_matches(word, self.short_ranked)]
        return []


def load() -> Corpus:
    print("  Loading Tatoeba sentences…", flush=True)
    jp_sents, lang_sents = _load_sentences()
    trans_lang: dict[int, str] = {
        sid: lang for lang, sents in lang_sents.items() for sid in sents
    }
    print("  Loading Tatoeba links…", flush=True)
    links = _load_links(set(jp_sents), set(trans_lang))

    translations: dict[int, dict[str, str]] = {}
    for sid, text in jp_sents.items():
        found: dict[str, str] = {}
        for tid in links.get(sid, []):
            lang = trans_lang.get(tid)
            if lang and lang not in found:
                translated = lang_sents[lang].get(tid)
                if translated:
                    found[lang] = translated
        if "eng" in found:
            translations[sid] = found
    texts: dict[int, str] = {sid: jp_sents[sid] for sid in translations}

    ranked: list[tuple[int, str]] = sorted(
        texts.items(), key=lambda p: (-len(translations[p[0]]), len(p[1]))
    )
    ids_by_text: dict[str, list[int]] = defaultdict(list)
    for sid, text in ranked:
        ids_by_text[text].append(sid)

    print(f"  Tokenising {len(texts):,} sentences…", flush=True)
    by_form, by_reading, only_verb_stem = _index_sentences(texts)
    return Corpus(
        texts=texts,
        translations=translations,
        short_ranked=[(sid, text) for sid, text in ranked if len(text) <= SHORT_SENTENCE_LEN],
        position={sid: i for i, (sid, _) in enumerate(ranked)},
        ids_by_text=ids_by_text,
        by_form=by_form,
        by_reading=by_reading,
        only_verb_stem=only_verb_stem,
    )


def annotate(text: str) -> str:
    """The sentence with furigana markup, `{kanji|reading}`."""
    return _annotate(text)
