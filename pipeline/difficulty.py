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

from typing import Final, Iterable, Sequence

SCORE_MAX: Final[int] = 1000

# Frequency: half the score. Two sources, preferred in order.
_FREQ_WEIGHT: Final[int] = 500

# Frequency is scored from **one** scale: a position in a frequency-ordered
# list, run through [rank_component]. Every source is converted to that scale
# first.
#
# Keeping two scales was a real bug. The BCCWJ rank went through a squared
# curve while a JMdict band went through a flat one, so a newspaper band of 10
# — about the 5,000th commonest word — scored 96 while BCCWJ rank 5,000 scored
# 390. Words the corpus could not measure therefore beat words it could, and
# the roster filled with them: 7,498 of 12,000 words had no measured coverage
# at all, which left the last two vocabulary levels worth 0.2% between them.
_RANK_HORIZON: Final[int] = 60_000

# JMdict's `nf01`-`nf48`, bands of about 500 words each. A band is converted to
# the rank at its middle.
FREQ_BANDS: Final[int] = 48
_BAND_WIDTH: Final[int] = 500

# Sentinel bands for the two kinds of "common, but with no newspaper band".
BAND_COMMON_UNBANDED: Final[int] = 49
BAND_LOANWORD_UNBANDED: Final[int] = 50

# A word on JMdict's `ichi1`, `news1` or `spec1` list with no newspaper band.
# すみません, そういう and お願いします arrive here, and they are words the app
# must contain.
#
# The number is read off what the lists are. `ichi1` is membership of the
# Ichimango Goi Bunruishuu, a published list of about 10,000 common words, so
# the evidence says "somewhere in the top ten thousand" and nothing finer. The
# midpoint of that range is the honest point estimate.
#
# 26,000 and then 11,000 were both tried here and both contradict the evidence,
# because they place the word *outside* the very list it is a member of. At
# 11,000 すみません and お願いします fell one place short of the roster.
_RANK_COMMON_UNBANDED: Final[int] = 5_000

# A word on `gai1` only — JMdict's list of common *loanwords*. Evidence that a
# word is a well-known import is much weaker evidence that a learner needs it,
# and scoring it the same as `ichi1` was a real bug: 3,536 kana-only loanwords
# carry no kanji, so the kanji term of the score gave them nothing to pay,
# and they beat 7,919 words the corpus had actually measured. The roster filled
# with ジュエリー, フェロモン, メソポタミア and ハイレグ.
_RANK_LOANWORD_UNBANDED: Final[int] = 45_000

# No priority tag at all, and nothing in the corpus. Absence from both is
# itself evidence, so this takes the full penalty.
_RANK_UNRANKED: Final[int] = _RANK_HORIZON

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

# Where the five vocabulary levels stop, counted in words, commonest first.
#
# The levels are cut on word count and *labelled* with the coverage they buy,
# not cut on coverage itself. Cutting on coverage is the obvious idea and it
# does not work: the curve is so steep at the start and so flat afterwards that
# equal coverage slices come out as 810, 1,050, 3,310 and 6,600 words. The last
# of those is 220 groups of thirty, which nobody can navigate.
#
# These stops keep every level usable and still tell the true story, because the
# first level crosses half the language on its own and every level after it buys
# something measurable:
#
#   1  Most common    750 words    25 groups   reaches 51.2%   +51.2%
#   2  Very common  1,250 words    42 groups   reaches 62.4%   +11.2%
#   3  Common       2,000 words    67 groups   reaches 69.8%    +7.4%
#   4  Uncommon     3,500 words   117 groups   reaches 74.6%    +4.8%
#   5  Rare         4,500 words   150 groups   reaches 76.2%    +1.5%
#
# Measured on the 12,000-word roster against BCCWJ. Re-measure after changing
# ROSTER_LIMIT or the join, and update these figures.
LEVEL_CUTS: Final[tuple[int, ...]] = (750, 2_000, 4_000, 7_500)
LEVEL_COUNT: Final[int] = len(LEVEL_CUTS) + 1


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


def equivalent_rank(band: int | None) -> int:
    """Where a word the corpus cannot measure sits in a frequency order.

    Needed because a missing measurement is not the same as rarity. UniDic
    counts 四月 as 四 plus 月 and 日本人 as 日本 plus 人, so the corpus has no
    figure for either, and reading that absence as "rare" put 一つ, 十二 and
    every month of the year in the rarest vocabulary level. JMdict's newspaper
    band is the evidence we do have for them.
    """
    if band is None:
        return _RANK_UNRANKED
    if band == BAND_COMMON_UNBANDED:
        return _RANK_COMMON_UNBANDED
    if band == BAND_LOANWORD_UNBANDED:
        return _RANK_LOANWORD_UNBANDED
    if band > FREQ_BANDS:
        return _RANK_UNRANKED
    return round((max(1, band) - 0.5) * _BAND_WIDTH)


def frequency_component(band: int | None) -> int:
    """A JMdict band scored on the same scale as a corpus rank."""
    return rank_component(equivalent_rank(band))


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


def assign_levels[K](ranked: Sequence[K], unranked: Iterable[K]) -> dict[K, int]:
    """Map each key to a vocabulary level, 1 (commonest) to [LEVEL_COUNT].

    `ranked` is the part of the roster with a real position: the words the
    corpus measured, plus the words JMdict gives a newspaper band. `unranked`
    is the rest — on one of JMdict's common lists and nowhere else — and all of
    it joins the last level.

    Those two groups are separated for the shape of the result, not for
    tidiness. An unranked word carries no measurable coverage, so a run of them
    is a flat stretch in the curve. Placed in the middle, that flat stretch
    made the fourth level buy less than the fifth (+2.9% against +3.4%), which
    reads as a mistake on screen and undermines the one thing the levels are
    for. Placed at the end, every level buys less than the one before it.

    Only the common-list-only words move. A word the corpus missed but JMdict
    bands — 一つ, 四月 and 日本人, which UniDic counts in pieces — keeps its
    real position and stays where it belongs, near the front.
    """
    level_of: dict[K, int] = {}
    for position, key in enumerate(ranked, start=1):
        level_of[key] = next(
            (i + 1 for i, stop in enumerate(LEVEL_CUTS) if position <= stop),
            LEVEL_COUNT,
        )
    for key in unranked:
        level_of[key] = LEVEL_COUNT
    return level_of
