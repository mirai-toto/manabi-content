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
- Greetings and set phrases are shown in kana even when their kanji form is
  marked common. 今日は is flagged common, but no textbook teaches こんにちは
  that way. This is a convention, not a measurement, and it is the only rule
  here that overrides the data.
"""

from typing import Final, TypedDict

# Orthography tags meaning "this spelling is rare, irregular or search-only".
# A form carrying any of them is never shown.
_UNUSABLE_FORM_TAGS: Final[frozenset[str]] = frozenset(
    {"rK", "sK", "iK", "oK", "ik", "ok", "io", "sk", "rk"}
)

# Parts of speech conventionally written in kana. Interjections only:
# greetings are taught as こんにちは and ありがとう, never 今日は and 有難う.
#
# `expression` was here too and should not have been. It covers phrases like
# 向かって左 and 沿って, which are written with kanji, and forcing them into kana
# put むかってひだり and そって among the easiest words in the app.
_KANA_BY_CONVENTION: Final[frozenset[str]] = frozenset({"interjection"})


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


def choose_forms(word: dict, pos: str) -> tuple[str, str] | None:
    """Return (written form, reading), or None when no form is usable."""
    kana = [k for k in word.get("kana", []) if _usable(k)]
    if not kana:
        return None
    reading: str = kana[0]["text"]

    if pos in _KANA_BY_CONVENTION:
        return reading, reading

    kanji = [k for k in word.get("kanji", []) if _usable(k) and k.get("common")]
    if kanji:
        return kanji[0]["text"], reading
    return reading, reading
