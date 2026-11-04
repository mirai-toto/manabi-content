"""Choose the words the app teaches, from JMdict itself.

The roster used to be the key set of one downloaded JSON file. That file also
set every level, disagreed with itself, and silently decided what Japanese the
app contains. This replaces it with JMdict's own `common` marker: the 22,649
entries of 218,963 that any of its frequency lists vouch for.

Two judgements live here, both about **which written form to show**, because an
entry can have several:

- A kanji form is used only when JMdict marks that form common. 有難う and
  左様なら are not marked, so ありがとう and さようなら come out as kana, which is
  how a learner meets them.
- A word JMdict's first sense tags `uk`, "usually written using kana alone", is
  shown in kana even when its kanji form is marked common. 今日は and 済みません
  are both flagged common, and no textbook teaches こんにちは or すみません that
  way. The tag also settles ある, なる, こと and もの, which shipped as 有る, 成る,
  事 and 物 while the corpus and every textbook write them in kana.

  This used to be a hand-written list of parts of speech, which caught the
  greetings and nothing else. `uk` is the same judgement, made by JMdict's
  editors for 9,606 entries instead of by us for one.
"""

from typing import Final, TypedDict

# Orthography tags meaning "this spelling is rare, irregular or search-only".
# A form carrying any of them is never shown.
_UNUSABLE_FORM_TAGS: Final[frozenset[str]] = frozenset(
    {"rK", "sK", "iK", "oK", "ik", "ok", "io", "sk", "rk"}
)

# JMdict's misc tag for "usually written using kana alone", read off the first
# sense only. A later minor sense carries it for 来る, 見る and 行く, which are
# ordinary kanji verbs, so taking the tag from any sense respells them くる, みる
# and いく.
_USUALLY_KANA: Final[str] = "uk"


class RosterEntry(TypedDict):
    word: str
    reading: str
    pos: str
    jmdictId: str
    meanings: dict[str, str]


# JMdict lists numbers written in digits — ３０, ２００, １月 — and marks them
# common, which they are. They are not vocabulary: nobody studies ４０ as a
# flashcard, and they scored 0 because they carry no kanji, so they filled the
# easiest tier. 一つ and 四月 are unaffected, being written in kanji.
_DIGITS: Final[frozenset[str]] = frozenset("0123456789０１２３４５６７８９")


def has_digits(text: str) -> bool:
    return any(ch in _DIGITS for ch in text)


def _usable(form: dict) -> bool:
    if _UNUSABLE_FORM_TAGS & set(form.get("tags", [])):
        return False
    return not has_digits(form.get("text", ""))


def is_common(word: dict) -> bool:
    return any(
        form.get("common")
        for form in word.get("kanji", []) + word.get("kana", [])
    )


def usually_kana(word: dict) -> bool:
    senses: list[dict] = word.get("sense", [])
    return bool(senses) and _USUALLY_KANA in senses[0].get("misc", [])


def choose_forms(word: dict) -> tuple[str, str] | None:
    """Return (written form, reading), or None when no form is usable."""
    kana = [k for k in word.get("kana", []) if _usable(k)]
    if not kana:
        return None
    reading: str = kana[0]["text"]

    if usually_kana(word):
        return reading, reading

    kanji = [k for k in word.get("kanji", []) if _usable(k) and k.get("common")]
    if kanji:
        return kanji[0]["text"], reading
    return reading, reading


def kanji_form(word: dict) -> str | None:
    """The first usable kanji spelling, whether or not it is marked common.

    `choose_forms` hides this for a `uk` entry, which is right on its own and
    wrong when two entries collide. 居る and 要る are both usually written いる,
    so both ask for the same written form and only the kanji tells them apart.
    `common` is not required here because 居る's kanji is not marked common and
    it is still the only thing that separates it from 要る.
    """
    for k in word.get("kanji", []):
        if _usable(k):
            return k["text"]
    return None


def any_kanji(word: dict) -> str | None:
    """The first kanji spelling at all, tags and all — for measuring, not for
    showing.

    居る is tagged `rK`, so [kanji_form] rightly refuses it: almost nobody
    writes いる that way and the app should not either. BCCWJ files the word
    under that very spelling though, and it is the only way to ask the corpus
    how common "to be" is. Measuring and displaying want different answers
    here, so they get different functions.
    """
    for k in word.get("kanji", []):
        text: str = k.get("text", "")
        if text:
            return text
    return None
