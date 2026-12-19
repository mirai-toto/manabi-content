"""Kana homographs share a written form, not a curriculum or corpus identity."""

import json
import unittest
from unittest.mock import mock_open, patch

import frequency
import sentence_words
import vocabulary_rules


class VocabularyHomographsTest(unittest.TestCase):
    def test_both_candidates_survive_but_only_one_counts_towards_coverage(self) -> None:
        jmdict: str = json.dumps({"words": [
            {
                "id": entry_id,
                "kana": [{"text": "コート", "common": True}],
                "sense": [{"partOfSpeech": ["n"], "gloss": [{"lang": "eng", "text": meaning}]}],
            }
            for entry_id, meaning in (("2842174", "court"), ("1049000", "coat"))
        ]})
        corpus: frequency.Corpus = frequency.Corpus({("コート", "コート", "名詞"): 10})
        with (
            patch.object(vocabulary_rules.fetch, "ensure", return_value="jmdict.json"),
            patch.object(vocabulary_rules, "open", mock_open(read_data=jmdict), create=True),
            patch.object(vocabulary_rules, "load_frequency_bands", return_value={}),
            patch.object(vocabulary_rules, "load_corpus", return_value=corpus),
        ):
            candidates: list[dict] = vocabulary_rules.read_candidates({})
        by_id: dict[str, dict] = {entry["jmdictId"]: entry for entry in candidates}

        self.assertEqual({entry["word"] for entry in candidates}, {"コート"})
        self.assertEqual(by_id["1049000"]["corpusShare"], 1.0)
        self.assertEqual(by_id["2842174"]["corpusShare"], 0.0)
        self.assertEqual(vocabulary_rules.rule_levels(candidates), {"1049000": 1, "2842174": 5})

    def test_only_the_index_can_resolve_homographs_with_the_same_reading(self) -> None:
        coat: sentence_words.Taught = sentence_words.Taught(1, "コート")
        court: sentence_words.Taught = sentence_words.Taught(2, "コート")
        readings: frozenset[str] = frozenset({"コート"})
        lexicon: sentence_words.Lexicon = sentence_words.Lexicon(
            by_form={"コート": [
                sentence_words.Form(coat, readings, True),
                sentence_words.Form(court, readings, True),
            ]},
            by_jmdict={"1049000": coat, "2842174": court},
            index_forms={"コート": [("1049000", readings), ("2842174", readings)]},
            shared_homographs={1, 2},
        )
        self.assertIsNone(lexicon.match("コート"))
        self.assertEqual(sentence_words.from_index([("コート", None, None, "コート")], lexicon), [])
        self.assertEqual(
            sentence_words.from_index([("コート", None, "2842174", "コート")], lexicon),
            [(court, "コート")],
        )
