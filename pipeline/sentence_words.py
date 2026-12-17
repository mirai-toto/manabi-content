#!/usr/bin/env python3
"""Work out the taught words in each example sentence: `sentence_words`.

Run from the repo root (pipeline/sync_sentences.py also runs it last):
    python3 pipeline/sentence_words.py

Sentence detail in the app lists these words, each opening its own page.

- **Tatoeba's jpn_indices first.** People annotated each sentence with its
  dictionary words: `戻る{戻ります}` is 戻る, written 戻ります here;
  `為る(する){した}` is する read する, written した; `が(#2028930)` names the
  JMdict entry outright. About two thirds of our sentences have a line.
- **The tokeniser for the rest** (Janome, as for the furigana): each token's
  dictionary form. Less sure: it cannot tell a noun from a verb stem spelled
  the same way.

Either way a word is matched to the words we teach through JMdict's forms, not
the spelling we show: the index writes する as 為る, and JMdict knows both are
entry 1157170. Words we do not teach are skipped, like untaught kanji, and so
are particles and grammar words (は, です, auxiliaries): they would open every
list and the grammar lessons cover them. Each word is listed once, at its
first place in the sentence, with `surface`, the form the sentence writes.

Rows are keyed on the Tatoeba id: one sentence can illustrate several words,
and so fill several `sentences` rows, but its words are the same.
"""

import json
import re
import sqlite3
import tarfile
from collections import defaultdict
from dataclasses import dataclass

import fetch
import tatoeba
from committed_db import Report, sync_on_copy

# Parts of speech left out of the list: they are grammar, not vocabulary.
HIDDEN_POS: frozenset[str] = frozenset({"particle", "auxiliary", "auxiliary verb", "auxiliary adjective", "cop"})
# One index token: headword, then (reading) or (#JMdict id), [sense], {form as
# written}, and ~ or | marks we do not need.
INDEX_TOKEN = re.compile(r"^(?P<head>[^(\[{~|]+)(?:\((?P<paren>[^)]*)\))?(?:\[\d+\])?(?:\{(?P<form>[^}]*)\})?")
# Janome parts of speech that carry no word of their own.
JANOME_SKIP: tuple[str, ...] = ("助詞", "助動詞", "記号")
# Those an ending (助動詞: ます, た, ない) belongs to, so 食べ + ました stays one surface.
JANOME_INFLECTED: tuple[str, ...] = ("動詞", "形容詞")
KANA = re.compile(r"[\u3040-\u30ff\u30fc]+")


@dataclass(frozen=True)
class Taught:
    vocabulary_id: int
    word: str


@dataclass(frozen=True)
class Form:
    word: Taught
    kana: frozenset[str]
    """The entry's readings."""
    kana_ok: bool
    """Whether the word is written in kana: spelled so, or "usually kana" (uk)."""


@dataclass
class Lexicon:
    """The taught words reachable by any JMdict spelling or reading."""
    by_form: dict[str, list[Form]]
    by_jmdict: dict[str, Taught]

    def match(self, form: str, reading: str | None = None) -> Taught | None:
        """The taught word written `form`. A kana form reaches only words
        written in kana: は is the particle, never 羽 read は."""
        found = self.by_form.get(form, [])
        if KANA.fullmatch(form):
            found = [f for f in found if f.kana_ok or f.word.word == form]
        if reading:
            found = [f for f in found if reading in f.kana] or found
        exact = [f.word for f in found if f.word.word == form]
        return (exact or [f.word for f in found] or [None])[0]

    def match_index(self, form: str, reading: str | None = None) -> Taught | None:
        """Resolve an index token only when its spelling and reading identify one taught word."""
        found: list[Form] = self.by_form.get(form, [])
        if KANA.fullmatch(form):
            found = [f for f in found if f.kana_ok or f.word.word == form]
        if reading is not None:
            found = [f for f in found if reading in f.kana]
        matches: dict[int, Taught] = {f.word.vocabulary_id: f.word for f in found}
        return next(iter(matches.values())) if len(matches) == 1 else None


def read_lexicon(db: sqlite3.Connection, hidden: frozenset[str] = HIDDEN_POS) -> Lexicon:
    """The taught words, leaving out those whose part of speech is in `hidden`."""
    taught: dict[str, Taught] = {
        jmdict_id: Taught(vocabulary_id, word)
        for vocabulary_id, jmdict_id, word, pos in db.execute(
            "SELECT id, jmdict_id, word, part_of_speech FROM vocabulary_entries ORDER BY difficulty"
        )
        if pos not in hidden
    }
    with open(fetch.ensure("jmdict/json"), encoding="utf-8") as f:
        jmdict: dict = json.load(f)
    by_form: dict[str, list[Form]] = defaultdict(list)
    for entry in jmdict.get("words", []):
        word = taught.get(entry["id"])
        if word is None:
            continue
        kana = frozenset(k["text"] for k in entry.get("kana", []))
        usually_kana = any("uk" in sense.get("misc", []) for sense in entry.get("sense", []))
        details = Form(word, kana, usually_kana or bool(KANA.fullmatch(word.word)))
        for form in {k["text"] for k in entry.get("kanji", [])} | kana | {word.word}:
            by_form[form].append(details)
    return Lexicon(dict(by_form), taught)


Token = tuple[str, str | None, str | None, str]
"""An index token: headword, reading, JMdict id, form as written."""


def read_indices() -> dict[int, list[list[Token]]]:
    """jpn_indices by Tatoeba sentence id. A sentence can have several lines,
    some annotating a variant of its text."""
    indices: dict[int, list[list[Token]]] = defaultdict(list)
    with tarfile.open(fetch.ensure("tatoeba/jpn_indices")) as archive:
        member = next(m for m in archive.getmembers() if m.name.endswith(".csv"))
        for line in archive.extractfile(member).read().decode("utf-8").splitlines():
            sentence_id, _, annotation = line.split("\t")
            tokens = []
            for token in annotation.split():
                found = INDEX_TOKEN.match(token)
                if not found:
                    continue
                paren = found["paren"] or ""
                hint = paren[1:] if paren.startswith("#") else None
                reading = None if hint or not paren else paren
                tokens.append((found["head"], reading, hint, found["form"] or found["head"]))
            indices[int(sentence_id)].append(tokens)
    return dict(indices)


def fitting(text: str, lines: list[list[Token]]) -> list[Token] | None:
    """The line whose written forms all appear in `text`, in order."""
    for tokens in lines:
        at = 0
        for _, _, _, form in tokens:
            at = text.find(form, at)
            if at < 0:
                break
            at += len(form)
        else:
            return tokens
    return None


def from_index(tokens: list[Token], lexicon: Lexicon) -> list[tuple[Taught, str]]:
    found: list[tuple[Taught, str]] = []
    for head, reading, hint, form in tokens:
        # A JMdict id names the entry; one we do not teach, or a particle, is skipped.
        word: Taught | None
        if hint:
            word = lexicon.by_jmdict.get(hint)
        else:
            word = lexicon.match_index(head, reading)
            if word is None and form != head:
                word = lexicon.match_index(form, reading)
        if word:
            found.append((word, form))
    return found


def index_mismatches(tokens: list[Token], lexicon: Lexicon) -> set[int]:
    """Words the permissive lookup assigns when the written form resolves elsewhere."""
    mismatches: set[int] = set()
    for head, reading, hint, form in tokens:
        if hint:
            continue
        permissive: Taught | None = lexicon.match(head, reading)
        strict: Taught | None = lexicon.match_index(head, reading)
        if strict is None and form != head:
            strict = lexicon.match_index(form, reading)
        if permissive and strict and permissive != strict:
            mismatches.add(permissive.vocabulary_id)
    return mismatches


def index_lines(texts: dict[int, str]) -> dict[int, list[Token]]:
    """The jpn_indices line of every sentence it covers, by Tatoeba id: the
    line that fits the sentence's text."""
    indices: dict[int, list[list[Token]]] = read_indices()
    lines: dict[int, list[Token]] = {}
    for tatoeba_id, text in texts.items():
        line = fitting(text, indices.get(tatoeba_id, []))
        if line is not None:
            lines[tatoeba_id] = line
    return lines


VERB_ENDINGS: frozenset[str] = frozenset("うくぐすつぬぶむる")


def verb_stem(word: str, tokens: list[Token]) -> bool:
    """Whether the index writes `word` as part of a verb's inflection: 引き in
    引きやすい is the verb 引く, 思い in 思います is 思う. For a noun spelled like
    a verb's stem, such a sentence holds the verb, not the noun.

    The headword must be a verb (it ends in an u-row kana) whose stem (引, 思)
    `word` extends and the written form starts with. A compound holding the
    word (気を失う), a headword spelled in other characters (お負けに written
    おまけに) and a noun made from an adjective (強さ, tagged 強い) are no
    conflict. The caller asks only when the index did not find the word itself.
    """
    for head, _, _, form in tokens:
        stem: str = head[:-1]
        if (
            head[-1] in VERB_ENDINGS
            and stem
            and len(word) > len(stem)
            and word.startswith(stem)
            and form.startswith(word)
        ):
            return True
    return False


def from_tokeniser(text: str, lexicon: Lexicon) -> list[tuple[Taught, str]]:
    """Each token's dictionary form; an inflected verb keeps the endings that
    follow it in its surface (食べ + ました)."""
    found: list[tuple[Taught | None, str]] = []
    inflected = False
    for token in tatoeba.tokenize(text):
        pos: str = token.part_of_speech.split(",")[0]
        if pos == "助動詞" and inflected and found[-1][0]:
            found[-1] = (found[-1][0], found[-1][1] + token.surface)
            continue
        inflected = pos in JANOME_INFLECTED
        if pos in JANOME_SKIP:
            found.append((None, ""))  # an end to the previous word's surface
            continue
        base: str = token.base_form if token.base_form not in ("", "*") else token.surface
        word = lexicon.match(base)
        found.append((word, token.surface) if word else (None, ""))
    return [(word, surface) for word, surface in found if word]


def write_all(db: sqlite3.Connection) -> Report:
    lexicon = read_lexicon(db)
    indices = read_indices()
    db.execute("DELETE FROM sentence_words")
    sentences = db.execute(
        "SELECT DISTINCT tatoeba_id, japanese FROM sentences WHERE tatoeba_id IS NOT NULL ORDER BY tatoeba_id"
    ).fetchall()
    by_index = links = 0
    for tatoeba_id, japanese in sentences:
        line = fitting(japanese, indices.get(tatoeba_id, []))
        if line is not None:
            words = from_index(line, lexicon)
            by_index += 1
        else:
            words = from_tokeniser(japanese, lexicon)
        seen: set[int] = set()
        rows: list[tuple[int, int, int, str]] = []
        for word, surface in words:
            if word.vocabulary_id in seen:
                continue
            seen.add(word.vocabulary_id)
            rows.append((tatoeba_id, len(rows), word.vocabulary_id, surface))
        db.executemany(
            "INSERT INTO sentence_words (tatoeba_id, position, vocabulary_id, surface) VALUES (?, ?, ?, ?)", rows
        )
        links += len(rows)
    return Report(
        f"Sentence words: {links:,} for {len(sentences):,} sentences, "
        f"{by_index:,} from jpn_indices and {len(sentences) - by_index:,} from the tokeniser"
    )


def main() -> None:
    sync_on_copy("sentence_words", write_all)


if __name__ == "__main__":
    main()
