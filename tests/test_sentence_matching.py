"""Sentence-matching regressions. Run with PYTHONPATH=pipeline python -m unittest discover -s tests."""

import json
import sqlite3
import unittest
from unittest.mock import mock_open, patch

import sentence_words
import tatoeba


class SentenceMatchingTest(unittest.TestCase):
    def test_untaught_homograph_counts_when_resolving_index(self) -> None:
        jmdict: str = json.dumps({"words": [
            {
                "id": "1003560",
                "kanji": [{"text": "刻々", "tags": ["rK"]}],
                "kana": [
                    {"text": "ギザギザ", "appliesToKanji": []},
                    {"text": "ぎざぎざ", "appliesToKanji": ["*"]},
                ],
            },
            {
                "id": "1285830",
                "kanji": [{"text": "刻々"}],
                "kana": [{"text": "こっこく", "appliesToKanji": ["*"]}],
            },
        ]})
        db: sqlite3.Connection = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE vocabulary_entries (id, jmdict_id, word, reading, part_of_speech, difficulty)")
        db.execute("INSERT INTO vocabulary_entries VALUES (1, '1003560', 'ギザギザ', 'ギザギザ', 'noun', 0)")
        with patch.object(sentence_words.fetch, "ensure", return_value="jmdict.json"):
            with patch.object(sentence_words, "open", mock_open(read_data=jmdict), create=True):
                lexicon: sentence_words.Lexicon = sentence_words.read_lexicon(db)

        self.assertEqual(sentence_words.from_index([("刻々", None, None, "刻々と")], lexicon), [])
        self.assertEqual(sentence_words.from_index([("刻々", "こっこく", None, "刻々と")], lexicon), [])
        self.assertEqual(sentence_words.from_index([("刻々", None, "1285830", "刻々と")], lexicon), [])
        self.assertEqual(
            sentence_words.from_index([("刻々", "ぎざぎざ", None, "刻々")], lexicon),
            [(sentence_words.Taught(1, "ギザギザ"), "刻々")],
        )

    def test_tokenizer_distinguishes_noun_from_verb_stem(self) -> None:
        texts: dict[int, str] = {
            1: "ドアが開きます。",
            2: "開きが大きい。",
            3: "ドアが開きますが、開きが小さいです。",
        }
        by_form, _, only_verb_stem = tatoeba._index_sentences(texts)
        self.assertEqual(by_form["開き"], {1, 2, 3})
        self.assertEqual(only_verb_stem["開き"], {1})
        self.assertEqual(by_form["開く"], {1, 3})

    def test_index_compound_does_not_count_as_standalone_word(self) -> None:
        tokens: list[sentence_words.Token] = [("申し開き", None, None, "申し開き")]
        self.assertTrue(sentence_words.only_inside_index_tokens("開き", "申し開きをした。", tokens))
        self.assertFalse(sentence_words.only_inside_index_tokens("開き", "申し開き。開きが大きい。", tokens))
