#!/usr/bin/env python3
"""Write the example sentences from the pinned Tatoeba export into the
committed database.

Run from the repo root, after pipeline/sync_vocabulary.py:
    python3 pipeline/sync_sentences.py

Follows the ownership rules in docs/01_philosophy.md:

- **Facts are updated**, per sentence found by its `tatoeba_id`: the Japanese
  text, one translation per language and the furigana.
- **The picks are ours**: a sentence chosen for a word stays chosen, and is
  never swapped for a better one, so a learner keeps seeing the same examples.
- **Empty slots are filled**: a word with fewer than three sentences gets the
  best new matches, which is how a word added with tools/curriculum.py gets
  its examples. Filling a slot changes nothing a learner has already seen.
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
    words: dict[int, tuple[str, str]] = {
        vocabulary_id: (word, reading)
        for vocabulary_id, word, reading in db.execute(
            "SELECT id, word, reading FROM vocabulary_entries ORDER BY difficulty"
        )
    }
    stored: dict[int, dict[str, str]] = {}
    for sentence_id, locale, translation in db.execute(
        "SELECT sentence_id, locale, translation FROM sentence_translations"
    ):
        stored.setdefault(sentence_id, {})[locale] = translation

    picked: dict[int, set[int]] = {vocabulary_id: set() for vocabulary_id in words}
    warnings: list[str] = []
    refreshed = 0
    rows = db.execute("SELECT id, vocabulary_id, japanese, tatoeba_id FROM sentences ORDER BY id").fetchall()
    for sentence_id, vocabulary_id, japanese, tatoeba_id in rows:
        word = words[vocabulary_id][0]
        found = resolve(corpus, tatoeba_id, japanese, stored.get(sentence_id, {}))
        if found is None or found in picked[vocabulary_id]:
            delete(db, sentence_id)
            warnings.append(f"{word}: {japanese} dropped ({'gone from Tatoeba' if found is None else 'duplicate'})")
            continue
        write(db, corpus, sentence_id, found, word)
        picked[vocabulary_id].add(found)
        refreshed += 1

    added = 0
    for vocabulary_id, (word, reading) in words.items():
        have: set[int] = picked[vocabulary_id]
        for tatoeba_id in corpus.matches(word, reading):
            if len(have) >= tatoeba.MAX_SENTENCES_PER_WORD:
                break
            if tatoeba_id in have:
                continue
            new_id = db.execute(
                "INSERT INTO sentences (japanese, target_word, vocabulary_id) VALUES ('', '', ?)",
                (vocabulary_id,),
            ).lastrowid
            write(db, corpus, new_id, tatoeba_id, word)
            have.add(tatoeba_id)
            added += 1

    without: int = sum(1 for have in picked.values() if not have)
    notes: list[str] = overrides.apply(db, "sentences")
    notes.append(sentence_words.write_all(db).summary)
    return Report(
        f"Sentences: {refreshed:,} refreshed, {len(warnings):,} dropped, {added:,} added; "
        f"{without:,} words have none",
        warnings,
        notes=notes,
    )


def main() -> None:
    sync_on_copy("sync_sentences", sync)


if __name__ == "__main__":
    main()
