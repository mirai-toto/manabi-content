"""How hard a word is, computed rather than looked up.

Until now the level came from one downloaded JSON file, which filed こんにちは
under N1 and disagreed with itself. This replaces that with a score built from
measurements the pipeline already downloads:

- **Word frequency.** JMdict's `nf01`-`nf48` bands, about 500 words each, from
  a newspaper corpus. The strongest single signal, and the reason the raw
  JMdict is downloaded alongside the simplified export, which keeps only a
  boolean.
- **Kanji school grade.** KANJIDIC2's `grade`, the Ministry of Education year a
  kanji is taught in. A word is as hard as its hardest kanji.
- **Length.** A long word is harder to hold than a short one, mildly.

Frequency is weighted heaviest, because a learner meets common words whatever
they are written with. The kanji grade matters second and is not merely
cosmetic: a newspaper corpus under-ranks everyday verbs, so 食べる lands in
band 25 while 私 is band 1, and the grade of 食 is what pulls it back.

Length is weighted lightest on purpose. The app renders furigana, so a hard
kanji costs a learner far less than it looks.
"""

from typing import Final

SCORE_MAX: Final[int] = 1000

# Frequency: half the score. Two sources, preferred in order.
_FREQ_WEIGHT: Final[int] = 500

# BCCWJ rank, when the word is in it. Squared so the commonest few thousand
# words stay close together — a learner should not feel a cliff between rank 20
# and rank 200 — while the long tail spreads out.
_RANK_HORIZON: Final[int] = 60_000

# JMdict's newspaper bands, the fallback for the 15% BCCWJ does not cover.
_FREQ_BANDS: Final[int] = 48

# A word on another of JMdict's common lists (ichi1, news1, spec1, gai1) but
# with no newspaper band. Membership is strong evidence of commonness, so this
# sits low. Treating it as the worst band put こんにちは above 食べる.
_FREQ_COMMON_UNRANKED: Final[int] = 170

# No priority tag at all. Absence from a 24,000-word corpus is itself evidence.
_FREQ_UNRANKED: Final[int] = 560

# Kanji: a third. Keyed on the hardest kanji in the word.
_GRADE_SCORE: Final[dict[int, int]] = {
    1: 20,
    2: 55,
    3: 90,
    4: 125,
    5: 160,
    6: 195,
    8: 250,  # secondary school
    9: 290,  # jinmeiyō, names
    10: 300,
}
_KANA_ONLY: Final[int] = 0
_NON_JOYO: Final[int] = 330
_UNKNOWN_KANJI: Final[int] = 350

# Length: the remainder, counted in kanji rather than characters. A five-kana
# word is easy to read however long it looks, so counting characters punished
# こんにちは for being five syllables. Capped so a long compound of easy kanji
# does not outrank a short word of rare ones.
_PER_EXTRA_KANJI: Final[int] = 25
_LENGTH_CAP: Final[int] = 120

# Cumulative share of the roster in each tier. Graduated, because a learner's
# first tier should be small enough to finish.
TIER_CUTS: Final[tuple[float, ...]] = (0.10, 0.25, 0.45, 0.70, 1.00)


# Parts of speech that are frequent without being standalone words worth
# learning early. さん ranks 23rd in the corpus as a name suffix, which made it
# one of the ten easiest "words" in the app. A learner meets these inside other
# words, not as flashcards.
_NOT_STANDALONE: Final[frozenset[str]] = frozenset({
    "suffix", "prefix", "n-suf", "n-pref", "particle", "auxiliary", "counter",
    "unc",
})
_NOT_STANDALONE_PENALTY: Final[int] = 220


def part_of_speech_component(pos: str) -> int:
    return _NOT_STANDALONE_PENALTY if pos in _NOT_STANDALONE else 0


def rank_component(rank: int) -> int:
    from math import log

    ratio = min(log(max(rank, 1)) / log(_RANK_HORIZON), 1.0)
    return round(_FREQ_WEIGHT * ratio * ratio)


def frequency_component(band: int | None) -> int:
    if band is None:
        return _FREQ_UNRANKED
    if band > _FREQ_BANDS:
        return _FREQ_COMMON_UNRANKED
    clamped = max(1, band)
    return round((clamped - 1) / (_FREQ_BANDS - 1) * _FREQ_WEIGHT)


def kanji_component(grades: list[int | None], has_unknown_kanji: bool) -> int:
    """`grades` is one entry per kanji in the word; None means non-jōyō."""
    if has_unknown_kanji:
        return _UNKNOWN_KANJI
    if not grades:
        return _KANA_ONLY
    return max(
        _NON_JOYO if g is None else _GRADE_SCORE.get(g, _NON_JOYO) for g in grades
    )


def length_component(kanji_count: int) -> int:
    if kanji_count <= 1:
        return 0
    return min((kanji_count - 1) * _PER_EXTRA_KANJI, _LENGTH_CAP)


def score(
    band: int | None,
    grades: list[int | None],
    has_unknown_kanji: bool,
    rank: int | None = None,
    pos: str = "",
) -> int:
    """0 is easiest. Capped at [SCORE_MAX] so the column has a known range."""
    frequency = (
        rank_component(rank) if rank is not None else frequency_component(band)
    )
    total = (
        frequency
        + kanji_component(grades, has_unknown_kanji)
        + length_component(len(grades))
        + part_of_speech_component(pos)
    )
    return min(total, SCORE_MAX)


def source_of(
    band: int | None,
    grades: list[int | None],
    rank: int | None = None,
    pos: str = "",
) -> str:
    """What fed a score, so a wrong one can be traced without guessing."""
    parts: list[str] = []
    if rank is not None:
        parts.append("bccwj_rank")
    elif band is not None:
        parts.append("jmdict_freq")
    if grades:
        parts.append("kanjidic_grade")
    if pos in _NOT_STANDALONE:
        parts.append("not_standalone")
    parts.append("length")
    return "+".join(parts)


def assign_tiers(scores: list[int]) -> dict[int, int]:
    """Map each distinct score to a tier, 1 (easiest) to 5.

    Banded by share of the roster rather than by fixed score thresholds, so the
    tiers keep their shape when the word list grows.
    """
    if not scores:
        return {}
    ordered = sorted(scores)
    total = len(ordered)
    boundaries: list[int] = [
        ordered[min(int(cut * total), total - 1)] for cut in TIER_CUTS
    ]
    tier_of: dict[int, int] = {}
    for value in set(ordered):
        tier = next(
            (i + 1 for i, edge in enumerate(boundaries) if value <= edge),
            len(TIER_CUTS),
        )
        tier_of[value] = tier
    return tier_of
