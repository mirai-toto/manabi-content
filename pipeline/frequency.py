"""Word frequency and corpus coverage from the BCCWJ word list.

JMdict's `nf` bands come from a newspaper corpus, which under-ranks the
vocabulary a learner meets first: 食べる sits in band 25 while 私 is band 1.
BCCWJ counts six registers separately — library books, published books,
magazines, newspapers, Q&A and blogs — so summing them gives a balanced count
instead of a journalistic one.

**Counts stay on the build machine.** What reaches the shipped database is
derived from them: a level, a study group, and a share of the corpus per group
of thirty words. The lists themselves are not republished, and NINJAL is
credited for them. See `ATTRIBUTION.md`.

The join is the hard part
-------------------------
BCCWJ is keyed on UniDic lemmas, which are written in kanji even where nobody
writes them that way: する is filed under 為る, その under 其の, これ under 此れ.
Matching our spelling against the lemma therefore misses the commonest words in
the language. 為る alone is 3.9% of all written Japanese.

Worse, the obvious fix of matching our spelling exactly is a trap. BCCWJ has a
**副詞** (adverb) lemma spelled する with 20 occurrences, so an exact match sends
the verb する to the rare end of the list. That is why `する` shipped in the
hardest difficulty tier while テキ ("beefsteak") shipped in the easiest.

So the join is claim-once and part-of-speech aware:

1. An entry that BCCWJ files under our spelling, our reading **and** our part of
   speech takes that row first, before anything else can claim it.
2. Everything else, commonest claim first, takes the most frequent row still
   unclaimed that is either filed under our spelling, or — when we write the
   word in kana, which is the case UniDic spells in kanji — filed under our
   reading. The part of speech narrows the candidates whenever it can.

No corpus row is ever counted twice, so a coverage figure built from these
counts cannot double-count a lemma, and homophones are never summed together.

What it reaches
---------------
14,509 of 22,595 common JMdict entries match, and they account for 77.8% of the
corpus by token. The 8,086 that do not are mostly phrases UniDic splits into
separate words — お願いします, あっという間に — and compounds like お菓子, counted
as お plus 菓子. Those fall back to JMdict's bands, as before.

That 77.8% is a floor, not a measurement of the language: the unmatched entries
do occur in the corpus, we just cannot attribute their occurrences.
"""

import zipfile
from pathlib import Path
from typing import Final, Sequence

LEMMA_COLUMN: Final[str] = "語彙素"
READING_COLUMN: Final[str] = "語彙素読み"
POS_COLUMN: Final[str] = "品詞_大分類"
COUNT_PREFIX: Final[str] = "度数_"
INNER_PATH: Final[str] = "2_BCCWJ/BCCWJ.txt"

# A BCCWJ row: the lemma, its reading in hiragana, and its coarse part of
# speech. Rows that agree on all three are summed; rows that differ on any of
# them are different words and are claimed separately.
Row = tuple[str, str, str]

# Our normalised part of speech → the BCCWJ 品詞_大分類 classes that can be the
# same word. Used to prefer one candidate row over another, so a part of speech
# missing from this map costs precision, never a match.
#
# Several classes rather than one, because the two schemes do not line up one
# to one. 形状詞 is UniDic's "adjectival noun", and JMdict files those under `n`
# about as often as `adj-na`. With `noun` pinned to 名詞 alone, our よう claimed
# 用 at 620 occurrences and left 様 — 101,178 occurrences, 0.55% of everything
# written in Japanese — unclaimed, because the narrowing threw it away before
# frequency was ever considered.
#
# A tuple, in preference order, and not a set. The first pass walks these in
# order to pick an exact row, and Python randomises the iteration order of a
# set of strings per process, which would have made the build's output differ
# between runs of the same input.
POS_CLASSES: Final[dict[str, tuple[str, ...]]] = {
    "noun": ("名詞", "形状詞"),
    "na-adjective": ("形状詞", "名詞"),
    "numeral": ("名詞",),
    "pronoun": ("代名詞",),
    "verb": ("動詞",),
    "i-adjective": ("形容詞",),
    "adverb": ("副詞",),
    "conjunction": ("接続詞",),
    "interjection": ("感動詞",),
    "particle": ("助詞",),
    "adj-pn": ("連体詞",),
    "prefix": ("接頭辞",),
    "suffix": ("接尾辞",),
    "counter": ("接尾辞",),
    "auxiliary": ("助動詞",),
    "auxiliary verb": ("助動詞",),
}


def _katakana_to_hiragana(text: str) -> str:
    return "".join(
        chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text
    )


class Corpus:
    """BCCWJ counts, and the claim-once join onto our own word list."""

    def __init__(self, rows: dict[Row, int]) -> None:
        self._rows: dict[Row, int] = rows
        self.total: int = sum(rows.values())

        self._by_lemma: dict[str, list[Row]] = {}
        self._by_reading: dict[str, list[Row]] = {}
        for row in rows:
            self._by_lemma.setdefault(row[0], []).append(row)
            self._by_reading.setdefault(row[1], []).append(row)
        for index in (self._by_lemma, self._by_reading):
            for candidates in index.values():
                candidates.sort(key=lambda r: -rows[r])

    def lemma_count(self, lemma: str) -> int:
        """Everything BCCWJ files under this lemma, across readings and parts
        of speech.

        Used to settle which of two words that want the same written form is
        the one a reader meets: 居る is 326,882 occurrences against 要る's
        1,592, so いる belongs to "to be" and "to need" is the one that has to
        be written 要る.
        """
        return sum(self._rows[row] for row in self._by_lemma.get(lemma, []))

    def _candidates(self, word: str, reading: str, pos: str) -> list[Row]:
        # A kana spelling means UniDic almost certainly writes the word in
        # kanji, so every lemma with this reading is a candidate. A kanji
        # spelling matches its own lemma, whatever reading BCCWJ files it under:
        # 得る is read both える and うる.
        if word == reading:
            candidates: list[Row] = self._by_reading.get(reading, [])
        else:
            candidates = self._by_lemma.get(word, [])

        wanted: tuple[str, ...] | None = POS_CLASSES.get(pos)
        if wanted is not None:
            narrowed: list[Row] = [r for r in candidates if r[2] in wanted]
            if narrowed:
                return narrowed
        return candidates

    def match(
        self, entries: Sequence[tuple[str, str, str]]
    ) -> dict[tuple[str, str], int]:
        """(word, reading) → occurrences, for the entries BCCWJ covers.

        `entries` is (word, reading, part of speech). An entry absent from the
        result is one the corpus has nothing for.

        A count may add up several corpus rows, but only ever rows of the same
        written word in the same part of speech — see the third pass. No row is
        given to more than one entry either way, so a total built from these
        counts cannot double-count anything.
        """
        claimed: set[Row] = set()
        counts: dict[tuple[str, str], int] = {}

        for word, reading, pos in entries:
            for cls in POS_CLASSES.get(pos, ()):
                row: Row = (word, reading, cls)
                if row in self._rows and row not in claimed:
                    claimed.add(row)
                    counts[(word, reading)] = self._rows[row]
                    break

        # Commonest claim first, so the result does not depend on JMdict's entry
        # order and the frequent words are served before their rare homophones.
        def best_available(entry: tuple[str, str, str]) -> int:
            candidates: list[Row] = self._candidates(*entry)
            return -next(
                (self._rows[r] for r in candidates if r not in claimed), 0
            )

        rest: list[tuple[str, str, str]] = sorted(
            (e for e in entries if (e[0], e[1]) not in counts), key=best_available
        )
        for word, reading, pos in rest:
            for row in self._candidates(word, reading, pos):
                if row not in claimed:
                    claimed.add(row)
                    counts[(word, reading)] = self._rows[row]
                    break

        # Third pass: a word also takes the corpus's other readings of its own
        # written form. The corpus counts 私 read わたし and 私 read わたくし as
        # two rows; they are one dictionary entry, and leaving the second
        # unclaimed understated 私 by 59,375 occurrences.
        #
        # Gated on the part of speech, which is what keeps 羽 read はね, a noun,
        # off 羽 read わ, a counter. Those are different words that happen to
        # share a spelling.
        for word, reading, pos in entries:
            if (word, reading) not in counts:
                continue
            wanted = POS_CLASSES.get(pos)
            if wanted is None:
                continue
            for row in self._by_lemma.get(word, []):
                if row[2] in wanted and row not in claimed:
                    claimed.add(row)
                    counts[(word, reading)] += self._rows[row]

        return counts


def load(archive: Path) -> Corpus:
    with zipfile.ZipFile(archive) as bundle:
        text: str = bundle.read(INNER_PATH).decode("utf-16")

    lines: list[str] = text.splitlines()
    header: list[str] = lines[0].split("\t")
    lemma_at: int = header.index(LEMMA_COLUMN)
    reading_at: int = header.index(READING_COLUMN)
    pos_at: int = header.index(POS_COLUMN)
    count_at: list[int] = [
        i for i, name in enumerate(header) if name.startswith(COUNT_PREFIX)
    ]

    rows: dict[Row, int] = {}
    for line in lines[1:]:
        parts: list[str] = line.split("\t")
        if len(parts) <= max(count_at):
            continue
        total: int = sum(int(parts[i]) for i in count_at if parts[i].isdigit())
        if total == 0:
            continue
        row: Row = (
            parts[lemma_at],
            _katakana_to_hiragana(parts[reading_at]),
            parts[pos_at],
        )
        rows[row] = rows.get(row, 0) + total

    return Corpus(rows)


def ranks_from(counts: dict[tuple[str, str], int]) -> dict[tuple[str, str], int]:
    """(word, reading) → rank, 1 being the commonest."""
    ordered: list[tuple[str, str]] = sorted(counts, key=lambda k: -counts[k])
    return {key: position for position, key in enumerate(ordered, start=1)}
