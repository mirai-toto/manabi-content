"""Search JMdict for a word to add to the curriculum.

The pinned data/jmdict.json takes seconds to parse and a lot of memory, so a
small index (id, spellings, readings, common or not, first English glosses) is
built once in a background thread when the office starts; a search before it
is ready waits for it.
"""

import json
import re
import threading
from dataclasses import dataclass

from office.state import ROOT


@dataclass(frozen=True)
class Entry:
    jmdict_id: str
    kanji: tuple[str, ...]
    kana: tuple[str, ...]
    common: bool
    gloss: str


_index: list[Entry] = []
_tags: dict[str, str] = {}
_ready = threading.Event()
_error: list[str] = []


def _build() -> None:
    try:
        with open(ROOT / "data" / "jmdict.json", encoding="utf-8") as f:
            data: dict = json.load(f)
        words: list[dict] = data.pop("words")
        _tags.update(data.get("tags", {}))
        for w in words:
            glosses = [g["text"] for s in w.get("sense", [])[:3] for g in s.get("gloss", []) if g.get("lang") == "eng"]
            _index.append(Entry(
                w["id"],
                tuple(k["text"] for k in w.get("kanji", [])),
                tuple(k["text"] for k in w.get("kana", [])),
                any(f.get("common") for f in w.get("kanji", []) + w.get("kana", [])),
                "; ".join(glosses)[:160],
            ))
        del words, data
    except (OSError, ValueError, KeyError) as error:
        _error.append(f"data/jmdict.json could not be read: {error}")
    finally:
        _ready.set()


def start() -> None:
    """Build the index in the background, once."""
    if not _ready.is_set() and not any(t.name == "jmdict-index" for t in threading.enumerate()):
        threading.Thread(target=_build, name="jmdict-index", daemon=True).start()


def tag(code: str) -> str:
    """JMdict's description of a tag such as vt or adj-pn; "" when unknown or
    while the index is still loading."""
    return _tags.get(code, "") if _ready.is_set() else ""


def search(query: str, limit: int = 30) -> tuple[list[Entry], str]:
    """Entries matching `query`, best first, and an error message if the
    index could not be built. Exact spelling or reading first, then prefixes,
    then English meanings containing the query as a word; common entries first
    within each."""
    start()
    _ready.wait(timeout=60)
    if _error:
        return [], _error[0]
    q = query.strip()
    if not q:
        return [], ""
    word = re.compile(rf"\b{re.escape(q.lower())}\b")
    ranked: list[tuple[int, int, Entry]] = []
    for e in _index:
        forms = e.kanji + e.kana
        if q in forms:
            rank = 0
        elif any(f.startswith(q) for f in forms):
            rank = 1
        elif q.isascii() and word.search(e.gloss.lower()):
            rank = 2
        else:
            continue
        ranked.append((rank, not e.common, e))
    ranked.sort(key=lambda r: (r[0], r[1], len(r[2].kanji[0] if r[2].kanji else r[2].kana[0])))
    return [r[2] for r in ranked[:limit]], ""
