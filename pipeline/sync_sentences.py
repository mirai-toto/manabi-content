#!/usr/bin/env python3
"""Write the example sentences from the pinned Tatoeba export into the
committed database.

Run from the repo root, after pipeline/sync_vocabulary.py:
    python3 pipeline/sync_sentences.py

Follows the ownership rules in docs/philosophy.md:

- **Facts are updated**, per sentence found by its `tatoeba_id`: the Japanese
  text, one translation per language and the furigana.
- **The picks are ours**: a sentence chosen for a word stays chosen, and is
  never swapped for a better one, so a learner keeps seeing the same examples.
  The one exception is a pick that is not about the word at all (`wrong_word`):
  引き picked for 風邪を引きやすい, where 引き is the verb 引く, or 二十 for
  a sentence about 二十五, or an ambiguous index form such as 段々 assigned to
  ギザギザ. It is dropped and the slot refilled.
- **The index first, then the spelling**: sentences where jpn_indices tags
  the word are tried first, then the spelling match (`tatoeba.Corpus.matches`).
  The index cuts words differently from us (自分自身 is one word there,
  満員電車 two), so not being tagged is no reason to refuse a sentence. But an
  indexed form that resolves to a different word makes a spelling match unsafe
  (`wrong_word`).
- **Empty slots are filled**: a word with fewer than three sentences gets the
  best new matches, which is how a word added with tools/curriculum.py gets
  its examples. Filling a slot changes nothing a learner has already seen.
- **Longer examples are a fallback**: one sentence of 41–60 characters is
  allowed when a word has no valid example of at most 40 characters and the
  Tatoeba index identifies the word.
- **Dropped upstream, dropped here**: a sentence Tatoeba deleted, lengthened
  past the limit or left without an English translation is removed, listed in
  the report, and its slot refilled.
- **The words in each sentence** are worked out again at the end
  (pipeline/sentence_words.py).

A sentence without a `tatoeba_id` (a database from before schema 30) is
matched by its exact text, preferring the Tatoeba duplicate whose
translations are the ones stored.
"""

import sqlite3
from collections import defaultdict

import overrides
import sentence_words
import tatoeba
from committed_db import Report, sync_on_copy


def resolve(corpus: tatoeba.Corpus, tatoeba_id: int | None, japanese: str, stored: dict[str, str]) -> int | None:
    """The usable Tatoeba sentence a row stands for, or None if it is gone."""
    if tatoeba_id is not None:
        return tatoeba_id if tatoeba_id in corpus.texts else None
    candidates: list[int] = corpus.ids_by_text.get(japanese, [])
    return next((sid for sid in candidates if corpus.translations[sid] == stored), None) or next(
        iter(candidates), None
    )


def write(db: sqlite3.Connection, corpus: tatoeba.Corpus, sentence_id: int, tatoeba_id: int, word: str) -> None:
    """Write one Tatoeba sentence's facts onto an existing row."""
    text: str = corpus.texts[tatoeba_id]
    db.execute(
        "UPDATE sentences SET japanese = ?, target_word = ?, furigana = ?, tatoeba_id = ? WHERE id = ?",
        (text, word, tatoeba.annotate(text), tatoeba_id, sentence_id),
    )
    db.execute("DELETE FROM sentence_translations WHERE sentence_id = ?", (sentence_id,))
    db.executemany(
        "INSERT INTO sentence_translations (sentence_id, locale, translation) VALUES (?, ?, ?)",
        [(sentence_id, lang, text) for lang, text in corpus.translations[tatoeba_id].items()],
    )


def delete(db: sqlite3.Connection, sentence_id: int) -> None:
    db.execute("DELETE FROM sentence_translations WHERE sentence_id = ?", (sentence_id,))
    db.execute("DELETE FROM sentences WHERE id = ?", (sentence_id,))


def sync(db: sqlite3.Connection) -> Report:
    corpus: tatoeba.Corpus = tatoeba.load()
    words: dict[int, tuple[str, str]] = {}
    nouns: set[int] = set()
    for vocabulary_id, word, reading, pos in db.execute(
        "SELECT id, word, reading, part_of_speech FROM vocabulary_entries ORDER BY difficulty"
    ):
        words[vocabulary_id] = (word, reading)
        if pos == "noun":
            nouns.add(vocabulary_id)
    stored: dict[int, dict[str, str]] = {}
    for sentence_id, locale, translation in db.execute(
        "SELECT sentence_id, locale, translation FROM sentence_translations"
    ):
        stored.setdefault(sentence_id, {})[locale] = translation

    # Every word, grammar words included: they get example sentences too.
    lexicon: sentence_words.Lexicon = sentence_words.read_lexicon(db, hidden=frozenset())
    lines: dict[int, list[sentence_words.Token]] = sentence_words.index_lines(corpus.texts)
    found_in: dict[int, set[int]] = {
        tatoeba_id: {word.vocabulary_id for word, _ in sentence_words.from_index(line, lexicon)}
        for tatoeba_id, line in lines.items()
    }
    index_mismatches: dict[int, set[int]] = {
        tatoeba_id: sentence_words.index_mismatches(line, lexicon) for tatoeba_id, line in lines.items()
    }
    short_index: dict[int, list[int]] = defaultdict(list)
    long_index: dict[int, list[int]] = defaultdict(list)
    for tatoeba_id in sorted(found_in, key=corpus.position.__getitem__):
        index: dict[int, list[int]] = long_index if corpus.is_long(tatoeba_id) else short_index
        for vocabulary_id in found_in[tatoeba_id]:
            index[vocabulary_id].append(tatoeba_id)

    def wrong_word(vocabulary_id: int, word: str, tatoeba_id: int) -> str | None:
        """Why a sentence is not about a word, or None if it may be."""
        text: str = corpus.texts[tatoeba_id]
        if tatoeba.only_inside_numbers(word, text):
            return "only inside a longer number"
        if vocabulary_id in found_in.get(tatoeba_id, set()):
            return None
        if corpus.is_long(tatoeba_id):
            return "longer example has no matching index entry"
        if vocabulary_id in lexicon.shared_homographs:
            return "shared spelling without a matching index entry"
        if vocabulary_id in index_mismatches.get(tatoeba_id, set()):
            return "index reading or entry does not match"
        line = lines.get(tatoeba_id)
        if vocabulary_id in nouns:
            if line and sentence_words.verb_stem(word, line):
                return "a verb's stem, per jpn_indices"
            verb_stem_sentences: set[int] = corpus.only_verb_stem.get(word, set())
            if tatoeba_id in verb_stem_sentences:
                return "only a verb's stem, per Janome"
            if (
                len(word) >= 2
                and verb_stem_sentences
                and line
                and sentence_words.only_inside_index_tokens(word, text, line)
            ):
                return "only inside a different indexed word"
        if word not in text and tatoeba_id not in corpus.by_form.get(word, set()):
            return "no matching spelling, base form or index entry"
        return None

    def add_example(vocabulary_id: int, word: str, tatoeba_id: int) -> None:
        new_id: int | None = db.execute(
            "INSERT INTO sentences (japanese, target_word, vocabulary_id) VALUES ('', '', ?)",
            (vocabulary_id,),
        ).lastrowid
        assert new_id is not None
        write(db, corpus, new_id, tatoeba_id, word)

    picked: dict[int, set[int]] = {vocabulary_id: set() for vocabulary_id in words}
    stored_long: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
    warnings: list[str] = []
    refreshed = 0
    rows = db.execute("SELECT id, vocabulary_id, japanese, tatoeba_id FROM sentences ORDER BY id").fetchall()
    for sentence_id, vocabulary_id, japanese, tatoeba_id in rows:
        word = words[vocabulary_id][0]
        found = resolve(corpus, tatoeba_id, japanese, stored.get(sentence_id, {}))
        reason: str | None
        if found is None:
            reason = "gone from Tatoeba"
        elif found in picked[vocabulary_id]:
            reason = "duplicate"
        else:
            reason = wrong_word(vocabulary_id, word, found)
        if reason:
            delete(db, sentence_id)
            warnings.append(f"{word}: {japanese} dropped ({reason})")
            continue
        if corpus.is_long(found):
            stored_long[vocabulary_id].append((sentence_id, found, japanese))
            continue
        write(db, corpus, sentence_id, found, word)
        picked[vocabulary_id].add(found)
        refreshed += 1

    added = long_count = 0
    for vocabulary_id, (word, reading) in words.items():
        have: set[int] = picked[vocabulary_id]
        for tatoeba_id in short_index[vocabulary_id] + corpus.matches(word, reading):
            if len(have) >= tatoeba.MAX_SENTENCES_PER_WORD:
                break
            if tatoeba_id in have or wrong_word(vocabulary_id, word, tatoeba_id):
                continue
            add_example(vocabulary_id, word, tatoeba_id)
            have.add(tatoeba_id)
            added += 1
        old_long: list[tuple[int, int, str]] = stored_long[vocabulary_id]
        if not have:
            if old_long:
                sentence_id, tatoeba_id, _ = old_long.pop(0)
                write(db, corpus, sentence_id, tatoeba_id, word)
                have.add(tatoeba_id)
                refreshed += 1
            else:
                for tatoeba_id in long_index[vocabulary_id]:
                    if not wrong_word(vocabulary_id, word, tatoeba_id):
                        add_example(vocabulary_id, word, tatoeba_id)
                        have.add(tatoeba_id)
                        added += 1
                        break
            long_count += bool(have)
        for sentence_id, _, japanese in old_long:
            delete(db, sentence_id)
            warnings.append(f"{word}: {japanese} dropped (only one fallback allowed and short examples take priority)")

    without: int = sum(1 for have in picked.values() if not have)
    notes: list[str] = overrides.apply(db, "sentences")
    notes.append(sentence_words.write_all(db).summary)
    return Report(
        f"Sentences: {refreshed:,} refreshed, {len(warnings):,} dropped, {added:,} added; "
        f"{without:,} words have none; {long_count:,} use a longer fallback",
        warnings,
        notes=notes,
    )


def main() -> None:
    sync_on_copy("sync_sentences", sync)


if __name__ == "__main__":
    main()
