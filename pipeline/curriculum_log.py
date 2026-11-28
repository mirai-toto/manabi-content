"""The curriculum log: every change to which words and kanji are taught, and
at which level, with its reason.

The curriculum lives in db/ itself, so a change has no file of its own the way
a correction has an override. This is that file: content/curriculum_log.jsonl,
one change per line, committed beside the database, written by
tools/curriculum.py while the change is checked by tools/check.py.

    {"id": 3, "at": "2026-11-28", "action": "move", "target": "1578850",
     "label": "行く", "from": 1, "to": 2, "group_from": 1, "group_to": 14,
     "reason": "…"}

`from` and `to` are levels (1-5 for a word, N5-N1 for a kanji), None where the
item was not taught before an add, or is not after a remove. `group_from` and
`group_to` are the study group, so undoing a move can put the item back in the
group it left.

Undoing a change (`tools/curriculum.py undo ID`) runs the opposite change and
marks the line `"undone": {"at", "reason"}` instead of adding one; undone lines
can then be deleted (`forget-undone`). Git keeps them either way.
"""

import json
import sqlite3
from datetime import date
from pathlib import Path

LOG_PATH = Path("content/curriculum_log.jsonl")
KANJI_ACTIONS: frozenset[str] = frozenset({"move-kanji", "add-kanji", "remove-kanji"})


def entries() -> list[dict]:
    """Every line, oldest first. A line from before undo marked lines (one with
    `undoes`) is folded into the line it undid."""
    if not LOG_PATH.exists():
        return []
    found: list[dict] = []
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        undid = next((e for e in found if e["id"] == entry.get("undoes")), None)
        if undid is not None:
            undid["undone"] = {"at": entry["at"], "reason": entry["reason"]}
            continue
        found.append(entry)
    return found


def _write(found: list[dict]) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in found), encoding="utf-8")


def append(changes: list[dict], reason: str, proposal: str | None = None) -> None:
    """Record changes that are now in db/, each with the reason given."""
    if not changes:
        return
    found = entries()
    next_id = max((e["id"] for e in found), default=0) + 1
    today = date.today().isoformat()
    for offset, change in enumerate(changes):
        entry = {"id": next_id + offset, "at": today, **change, "reason": reason}
        if proposal:
            entry["proposal"] = proposal
        found.append(entry)
    _write(found)


def mark_undone(entry_id: int, reason: str) -> None:
    found = entries()
    for entry in found:
        if entry["id"] == entry_id:
            entry["undone"] = {"at": date.today().isoformat(), "reason": reason}
    _write(found)


def forget_undone(entry_id: int | None = None) -> int:
    """Delete undone lines: one, or all of them. Returns how many went."""
    found = entries()
    kept = [e for e in found if not e.get("undone") or (entry_id is not None and e["id"] != entry_id)]
    _write(kept)
    return len(found) - len(kept)


def kind(entry: dict) -> str:
    return "kanji" if entry["action"] in KANJI_ACTIONS else "word"


def undoable() -> dict[tuple[str, str], dict]:
    """The change each item's next undo takes back: its latest one still in
    effect."""
    found: dict[tuple[str, str], dict] = {}
    for entry in entries():
        if not entry.get("undone"):
            found[(kind(entry), entry["target"])] = entry
    return found


def expected() -> dict[tuple[str, str], tuple[object, dict]]:
    """Where the log says each item is now, with the line that says so: the
    latest change in effect, or, when all of them were undone, where the first
    one found it."""
    first: dict[tuple[str, str], dict] = {}
    for entry in entries():
        first.setdefault((kind(entry), entry["target"]), entry)
    state = {key: (entry["from"], entry) for key, entry in first.items()}
    for key, entry in undoable().items():
        state[key] = (entry["to"], entry)
    return state


def faults(db: sqlite3.Connection) -> list[str]:
    """Logged changes the database does not hold: an item moved, added or
    removed since without the tool. For tools/check.py."""
    found: list[str] = []
    words: dict[str, int] = dict(db.execute("SELECT jmdict_id, vocabulary_level FROM vocabulary_entries"))
    kanji: dict[str, str] = dict(db.execute("SELECT character, jlpt_level FROM kanjis"))
    for (item_kind, target), (want, entry) in expected().items():
        now = (kanji if item_kind == "kanji" else words).get(target)
        if now != want:
            found.append(f"#{entry['id']} {entry['label']}: the log says {want or 'not taught'}, "
                         f"the database {now or 'not taught'}")
    return found
