"""Every external source the pipeline reads, declared in one place.

This module exists because of a real failure. Until October 2026 the app shipped
data from six sources and credited four of them. Nothing recorded where a value
came from, so tracing one wrong JLPT level took a full day.

A source that is not declared here cannot be used. `sync_content.py`,
`build_content_db.py` and `download_kanjivg.py` all take their URLs from
`download_url()`, and `gen_attribution.py` renders ATTRIBUTION.md from the same
list. So adding a download means declaring it here, with its licence and the
credit it is owed, or the lookup fails.
"""

from dataclasses import dataclass, field
from enum import Enum


class Status(Enum):
    """Where a source stands in the pipeline today."""

    ACTIVE = "active"
    TO_REMOVE = "to remove"
    EVALUATING = "evaluating"
    RETIRED = "retired, credit still owed"
    """No longer read. Kept because releases already published were built from
    it, and dropping a dependency does not license what already shipped."""


class Reach(Enum):
    """How far a source's data travels."""

    SHIPPED = "ships to users"
    """Its data sits in the database that users download."""

    DERIVED = "derived output ships, source does not"
    """Users receive something computed from it, never the thing itself.

    Covers a build-time tool, whose output ships but whose code does not, and a
    dataset we publish figures from while the dataset itself stays here."""

    BUILD_ONLY = "build time only"
    """Nothing it touches reaches a user."""


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    licence: str
    reach: Reach
    provides: list[str]
    status: Status = Status.ACTIVE
    credited: bool = False
    """True when the app's About section names this source."""
    licence_url: str = ""
    credit_line: str = ""
    """The exact text the About section should show."""
    downloads: dict[str, str] = field(default_factory=dict)
    """Logical name to download URL. The pipeline reads these, so a source
    cannot be fetched without being declared here first."""
    note: str = ""


SOURCES: list[Source] = [
    Source(
        key="jmdict",
        name="JMdict, through scriptin/jmdict-simplified",
        url="https://github.com/scriptin/jmdict-simplified",
        licence="CC BY-SA 4.0",
        licence_url="https://creativecommons.org/licenses/by-sa/4.0/",
        reach=Reach.SHIPPED,
        provides=["word definitions in 9 languages", "readings", "part of speech"],
        downloads={
            "release_api": "https://api.github.com/repos/scriptin/jmdict-simplified/releases/latest",
            # The simplified export collapses JMdict's priority tags into one
            # boolean, which marks 今日 and 薔薇 alike. The raw file keeps all
            # 48 `nf` frequency bands, so word frequency comes from here.
            "raw_xml": "http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz",
        },
        credited=True,
        credit_line="Dictionary data from JMdict, © Electronic Dictionary Research and Development Group, CC BY-SA 4.0.",
        note=(
            "Two files. The simplified JSON supplies meanings in 8 languages "
            "and is convenient; it also discards JMdict's frequency data, "
            "keeping only `common: true/false`, which marks 今日 and 薔薇 "
            "identically. The raw XML keeps `nf01`-`nf48`, 48 frequency bands "
            "over about 24,000 words, which is where word frequency comes "
            "from. Same licence, same upstream, already credited."
        ),
    ),
    Source(
        key="kanjidic2",
        name="KANJIDIC2",
        url="https://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
        licence="CC BY-SA 4.0",
        licence_url="https://creativecommons.org/licenses/by-sa/4.0/",
        reach=Reach.SHIPPED,
        provides=["kanji readings", "kanji meanings"],
        downloads={"xml_gz": "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz"},
        credited=True,
        credit_line="Kanji data from KANJIDIC2, © Electronic Dictionary Research and Development Group, CC BY-SA 4.0.",
        note=(
            "Also carries `grade` (school year) and `freq` (newspaper rank). "
            "The pipeline parses past both. They are the second difficulty "
            "signal already on disk."
        ),
    ),
    Source(
        key="kanjivg",
        name="KanjiVG, by Ulrich Apel",
        url="https://github.com/KanjiVG/kanjivg",
        licence="CC BY-SA 3.0",
        licence_url="https://creativecommons.org/licenses/by-sa/3.0/",
        reach=Reach.SHIPPED,
        provides=["stroke order drawings"],
        downloads={
            "svg": "https://raw.githubusercontent.com/KanjiVG/kanjivg/master/kanji/{}.svg",
        },
        credited=True,
        credit_line="Stroke order drawings from KanjiVG, © Ulrich Apel, CC BY-SA 3.0.",
    ),
    Source(
        key="tatoeba",
        name="Tatoeba",
        url="https://tatoeba.org/en/downloads",
        licence="CC BY 2.0",
        licence_url="https://creativecommons.org/licenses/by/2.0/",
        reach=Reach.SHIPPED,
        provides=["example sentences", "sentence translations"],
        downloads={
            "sentences": "https://downloads.tatoeba.org/exports/sentences.tar.bz2",
            "links": "https://downloads.tatoeba.org/exports/links.tar.bz2",
        },
        credited=True,
        credit_line="Example sentences from Tatoeba, CC BY 2.0.",
        note="The only source of sentences. Nothing else can replace it.",
    ),
    Source(
        key="kanji_data",
        name="davidluzgouveia/kanji-data",
        url="https://github.com/davidluzgouveia/kanji-data",
        licence="MIT, over data by Jonathan Waller (CC BY)",
        licence_url="https://github.com/davidluzgouveia/kanji-data/blob/master/LICENSE",
        reach=Reach.SHIPPED,
        provides=["which kanji exist in the app", "kanji JLPT level"],
        downloads={
            "json": "https://raw.githubusercontent.com/davidluzgouveia/kanji-data/master/kanji.json",
        },
        credited=True,
        credit_line="Kanji level lists from davidluzgouveia/kanji-data, built on the JLPT lists of Jonathan Waller (tanos.co.uk), CC BY.",
        note=(
            "Decides which kanji the app teaches and how hard each one is. "
            "CC BY asks for credit and the app gives none. Waller is owed the "
            "credit even after Bluskyo goes, because this source stays."
        ),
    ),
    Source(
        key="bluskyo",
        name="Bluskyo/JLPT_Vocabulary",
        url="https://github.com/Bluskyo/JLPT_Vocabulary",
        licence="MIT, over data by Jonathan Waller (CC BY)",
        reach=Reach.SHIPPED,
        status=Status.RETIRED,
        provides=["nothing, since v24. Was the word list and every level"],
        credited=True,
        credit_line="Vocabulary level lists from Bluskyo/JLPT_Vocabulary, built on the JLPT lists of Jonathan Waller (tanos.co.uk), CC BY.",
        note=(
            "Removed. The whole vocabulary of the app used to be the key set "
            "of this one JSON file, and the same file set every level. It "
            "disagreed with itself, listing こんにちは at N3 and 今日は at N1, "
            "and that is why こんにちは shipped as N1.\n\n"
            "The roster now comes from JMdict's own `common` entries and the "
            "difficulty is computed. Nothing reads this file.\n\n"
            "The credit is still owed. Every release up to v22.1 was built "
            "from it, uncredited, and removing it does not change that."
        ),
    ),
    Source(
        key="pykakasi",
        name="pykakasi",
        url="https://codeberg.org/miurahr/pykakasi",
        licence="GPL-3.0-or-later",
        licence_url="https://www.gnu.org/licenses/gpl-3.0.html",
        reach=Reach.DERIVED,
        status=Status.RETIRED,
        provides=["furigana, until schema 27"],
        credited=True,
        credit_line="Furigana in earlier releases generated with pykakasi, GPL-3.0-or-later.",
        note=(
            "Split text without grammar, so it could not tell 怒る = おこる "
            "from いかる, read 君 as the suffix くん and 人 as the counter にん. "
            "Janome replaced it, which settled the open question with it: its "
            "readings were copied into the shipped database and whether that "
            "output was a derived work was never decided. Credit stays because "
            "published releases were built from it."
        ),
    ),
    Source(
        key="janome",
        name="Janome",
        url="https://mocobeta.github.io/janome/en/",
        licence="Apache-2.0",
        licence_url="https://www.apache.org/licenses/LICENSE-2.0",
        reach=Reach.DERIVED,
        status=Status.ACTIVE,
        provides=[
            "which words a sentence contains, the lemma of an inflected form, "
            "and the furigana over every kanji"
        ],
        credited=True,
        credit_line="Sentences analysed with Janome, Apache-2.0.",
        note=(
            "Decides whether a word really occurs in a sentence. A substring "
            "test could not: 反対投票多数。answered to 反, 票 and 数, none of "
            "which occur in it as words, and 食べる never matched 食べました. "
            "It bundles IPADIC, whose readings reach the database as the "
            "furigana over every example sentence."
        ),
    ),
    Source(
        key="bccwj",
        name="BCCWJ word frequency lists, NINJAL",
        url="https://clrd.ninjal.ac.jp/bccwj/en/freq-list.html",
        licence="Credited to NINJAL; see their site for terms",
        reach=Reach.DERIVED,
        status=Status.ACTIVE,
        provides=[
            "the frequency order the whole word list is cut on",
            "the five coverage bands",
            "a share of running Japanese per study group of thirty words",
        ],
        downloads={
            "main_goihyo": "https://clrd.ninjal.ac.jp/bccwj/data-files/frequency-list/BCCWJ-main_goihyo.zip",
        },
        credited=True,
        credit_line="Word frequency derived from the BCCWJ word lists, National Institute for Japanese Language and Linguistics.",
        note=(
            "The primary frequency signal. JMdict's own bands come from a "
            "newspaper corpus, which under-ranks the words a learner meets "
            "first: 食べる sits in band 25 while 私 is band 1. BCCWJ counts six "
            "registers separately — library books, published books, magazines, "
            "newspapers, Q&A, blogs — and summing them puts 食べる at rank 110. "
            "Keyed on UniDic lemmas, which are written in kanji even where "
            "nobody writes them that way — する is filed under 為る — so the "
            "join matches our reading as well as our spelling and gives each "
            "corpus row to a single word. It covers 14,509 of 22,595 common "
            "JMdict entries, which account for 77.8% of the corpus by token. "
            "JMdict's "
            "bands cover the rest.\n\n"
            "Used with credit to NINJAL. What reaches the shipped database "
            "is the derived difficulty score, each word's level and study "
            "group, and a share of running Japanese per group of thirty "
            "words. The word lists themselves stay on the build machine."
        ),
    ),
]

BY_KEY: dict[str, Source] = {s.key: s for s in SOURCES}


def get(key: str) -> Source:
    """Return a declared source, or fail loudly."""
    try:
        return BY_KEY[key]
    except KeyError:
        known: str = ", ".join(sorted(BY_KEY))
        raise SystemExit(
            f"'{key}' is not a declared source. Add it to pipeline/sources.py "
            f"with its licence and credit line before you download it. "
            f"Known sources: {known}"
        )


def download_url(key: str, name: str) -> str:
    """Return a declared download URL, or fail loudly.

    This is the only way the pipeline is allowed to learn a URL, so adding a
    download means adding it to this file, with its licence and credit.
    """
    source: Source = get(key)
    try:
        return source.downloads[name]
    except KeyError:
        known: str = ", ".join(sorted(source.downloads)) or "none"
        raise SystemExit(
            f"source '{key}' declares no download named '{name}'. "
            f"Declared: {known}"
        )


def uncredited() -> list[Source]:
    """Sources the app uses and does not name."""
    return [s for s in SOURCES if not s.credited and s.status is not Status.EVALUATING]
