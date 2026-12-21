"""Use one longer example only for a word without a valid short one."""

import sqlite3
import unittest
from unittest.mock import patch

import sentence_words
import sync_sentences
import tatoeba
from committed_db import Report


class SentenceFallbackTest(unittest.TestCase):
    def test_longer_fallback_yields_to_short_examples_and_keeps_its_id(self) -> None:
        db: sqlite3.Connection = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE vocabulary_entries
                (id INTEGER PRIMARY KEY, word TEXT, reading TEXT, part_of_speech TEXT, difficulty INTEGER);
            CREATE TABLE sentences
                (id INTEGER PRIMARY KEY, vocabulary_id INTEGER, tatoeba_id INTEGER,
                 japanese TEXT, target_word TEXT, furigana TEXT);
            CREATE TABLE sentence_translations (sentence_id INTEGER, locale TEXT, translation TEXT);
            INSERT INTO vocabulary_entries VALUES
                (1, '猫', 'ねこ', 'noun', 1), (2, '鳥', 'とり', 'noun', 2),
                (3, '犬', 'いぬ', 'noun', 3), (4, '魚', 'さかな', 'noun', 4),
                (5, '狐', 'きつね', 'noun', 5);
        """)
        texts: dict[int, str] = {
            11: "猫が来た。",
            12: "猫" + "が歩いた" * 10,
            21: "鳥" + "が飛んだ" * 10,
            22: "鳥" + "が飛んだ" * 11,
            31: "犬" + "が走った" * 10,
            32: "犬が来た。",
            41: "魚" + "が泳いだ" * 10,
            51: "狐" + "が走った" * 10,
        }
        db.executemany(
            "INSERT INTO sentences (id, vocabulary_id, tatoeba_id, japanese) VALUES (?, ?, ?, ?)",
            [(1, 1, 11, texts[11]), (2, 3, 31, texts[31]), (3, 4, 41, texts[41])],
        )
        corpus: tatoeba.Corpus = tatoeba.Corpus(
            texts=texts,
            translations={sid: {"eng": "Example translation."} for sid in texts},
            short_ranked=[(11, texts[11]), (32, texts[32])],
            position={sid: position for position, sid in enumerate(texts)},
            ids_by_text={text: [sid] for sid, text in texts.items()},
            by_form={"猫": {11, 12}, "鳥": {21, 22}, "犬": {31, 32}, "魚": {41}, "狐": {51}},
            # A longer exact-reading match must not hide a valid short spelling match.
            by_reading={("犬", "いぬ"): {31}},
            only_verb_stem={},
        )
        taught: dict[str, sentence_words.Taught] = {
            str(vocabulary_id): sentence_words.Taught(vocabulary_id, word)
            for vocabulary_id, word in enumerate(("猫", "鳥", "犬", "魚"), start=1)
        }
        lexicon: sentence_words.Lexicon = sentence_words.Lexicon({}, taught, {}, set())
        lines: dict[int, list[sentence_words.Token]] = {
            sid: [(taught[jmdict_id].word, None, jmdict_id, taught[jmdict_id].word)]
            for sid, jmdict_id in ((12, "1"), (21, "2"), (22, "2"), (31, "3"), (41, "4"))
        }
        with (
            patch.object(tatoeba, "load", return_value=corpus),
            patch.object(sentence_words, "read_lexicon", return_value=lexicon),
            patch.object(sentence_words, "index_lines", return_value=lines),
            patch.object(sentence_words, "write_all", return_value=Report("Skipped in fixture.")),
            patch.object(sync_sentences.overrides, "apply", return_value=[]),
        ):
            for _ in range(2):
                sync_sentences.sync(db)
                self.assertEqual(
                    db.execute("SELECT vocabulary_id, tatoeba_id FROM sentences ORDER BY vocabulary_id").fetchall(),
                    [(1, 11), (2, 21), (3, 32), (4, 41)],
                )
                self.assertEqual(db.execute("SELECT id FROM sentences WHERE tatoeba_id = 41").fetchone(), (3,))
