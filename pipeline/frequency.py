"""Word frequency from the BCCWJ word list.

JMdict's `nf` bands come from a newspaper corpus, which under-ranks the
vocabulary a learner meets first: 食べる sits in band 25 while 私 is band 1.
BCCWJ counts six registers separately — library books, published books,
magazines, newspapers, Q&A and blogs — so summing them gives a balanced count
instead of a journalistic one. 食べる has 16,452 occurrences there.

**Only the derived rank leaves this module, and only the final difficulty score
reaches the shipped database.** NINJAL publishes the list for research and
education and handles other use case by case, so the counts stay on the build
machine. See `ATTRIBUTION.md`.

The list is keyed on UniDic lemmas, so the join to our words is on
(lemma, reading) with a lemma-only fallback. That reaches about 85%; the rest
fall back to JMdict's bands.
"""

import zipfile
from pathlib import Path
from typing import Final

LEMMA_COLUMN: Final[str] = "語彙素"
READING_COLUMN: Final[str] = "語彙素読み"
COUNT_PREFIX: Final[str] = "度数_"
INNER_PATH: Final[str] = "2_BCCWJ/BCCWJ.txt"


def _katakana_to_hiragana(text: str) -> str:
    return "".join(
        chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text
    )


def load_ranks(archive: Path) -> tuple[dict[tuple[str, str], int], dict[str, int]]:
    """Return (rank by (lemma, reading), rank by lemma). Rank 1 is commonest.

    A rank rather than a count, because a rank is what the score needs and
    because it carries less of the source with it.
    """
    with zipfile.ZipFile(archive) as bundle:
        text = bundle.read(INNER_PATH).decode("utf-16")

    lines = text.splitlines()
    header = lines[0].split("\t")
    lemma_at = header.index(LEMMA_COLUMN)
    reading_at = header.index(READING_COLUMN)
    count_at = [i for i, name in enumerate(header) if name.startswith(COUNT_PREFIX)]

    pair_counts: dict[tuple[str, str], int] = {}
    lemma_counts: dict[str, int] = {}
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) <= max(count_at):
            continue
        total = sum(int(parts[i]) for i in count_at if parts[i].isdigit())
        if total == 0:
            continue
        lemma = parts[lemma_at]
        reading = _katakana_to_hiragana(parts[reading_at])
        key = (lemma, reading)
        pair_counts[key] = pair_counts.get(key, 0) + total
        lemma_counts[lemma] = lemma_counts.get(lemma, 0) + total

    return _to_ranks(pair_counts), _to_ranks(lemma_counts)


def _to_ranks[K](counts: dict[K, int]) -> dict[K, int]:
    ordered = sorted(counts.items(), key=lambda kv: -kv[1])
    return {key: position for position, (key, _) in enumerate(ordered, start=1)}


def rank_for(
    word: str,
    reading: str,
    by_pair: dict[tuple[str, str], int],
    by_lemma: dict[str, int],
) -> int | None:
    """The best rank available for a word, or None when the list has neither."""
    exact = by_pair.get((word, reading))
    if exact is not None:
        return exact
    return by_lemma.get(word)
