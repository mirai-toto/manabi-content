"""The curriculum log: every change to which words and kanji are taught, and
at which level, with its reason.

The curriculum lives in db/ itself, so a change has no file of its own the way
a correction has an override. This is that file: content/curriculum_log.jsonl,
one change per line, committed beside the database, written by
tools/curriculum.py after the change passes tools/check.py. Each line can be
undone (`tools/curriculum.py undo ID`), and the undo is a line of its own.

    {"id": 3, "at": "2026-11-28", "action": "move", "target": "1578850",
     "label": "行く", "from": 1, "to": 2, "group_from": 1, "group_to": 14,
     "reason": "…"}

`from` and `to` are levels (1-5 for a word, N5-N1 for a kanji), None where the
item was not taught before an add, or is not after a remove. `group_from` and
`group_to` are a word's study group, so undoing a move can put it back in the
group it left.
"""

import json
import sqlite3
from datetime import date
from pathlib import Path

LOG_PATH = Path("content/curriculum_log.jsonl")
KANJI_ACTIONS: frozenset[str] = frozenset({"move-kanji", "add-kanji", "remove-kanji"})


def entries() -> list[dict]:
    if not LOG_PATH.exists():
        return []
    return [json.loads(line) for line in LOG_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def append(changes: list[dict], reason: str, proposal: str | None = None, undoes: int | None = None) -> None:
    """Record changes that are now in db/, each with the reason given."""
    if not changes:
        return
    next_id = max((e["id"] for e in entries()), default=0) + 1
    today = date.today().isoformat()
    lines: list[str] = []
    for offset, change in enumerate(changes):
        entry = {"id": next_id + offset, "at": today, **change, "reason": reason}
        if proposal:
            entry["proposal"] = proposal
        if undoes is not None:
            entry["undoes"] = undoes
        lines.append(json.dumps(entry, ensure_ascii=False))
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def kind(entry: dict) -> str:
    return "kanji" if entry["action"] in KANJI_ACTIONS else "word"


def latest() -> dict[tuple[str, str], dict]:
    """The last logged change to each word and kanji."""
    found: dict[tuple[str, str], dict] = {}
    for entry in entries():
        found[(kind(entry), entry["target"])] = entry
    return found


def undoable() -> dict[tuple[str, str], dict]:
    """The change each item's next undo takes back: its latest change, not
    counting a change and the undo that cancelled it. Moving 丁 to group 1
    then undoing that leaves the move before it undoable, not the undo."""
    stacks: dict[tuple[str, str], list[dict]] = {}
    for entry in entries():
        stack = stacks.setdefault((kind(entry), entry["target"]), [])
        if entry.get("undoes") is not None and stack and stack[-1]["id"] == entry["undoes"]:
            stack.pop()
        else:
            stack.append(entry)
    return {key: stack[-1] for key, stack in stacks.items() if stack}


def faults(db: sqlite3.Connection) -> list[str]:
    """Logged changes the database does not hold: an item moved, added or
    removed since without the tool. For tools/check.py."""
    found: list[str] = []
    words: dict[str, int] = dict(db.execute("SELECT jmdict_id, vocabulary_level FROM vocabulary_entries"))
    kanji: dict[str, str] = dict(db.execute("SELECT character, jlpt_level FROM kanjis"))
    for (item_kind, target), entry in latest().items():
        now = (kanji if item_kind == "kanji" else words).get(target)
        if now != entry["to"]:
            found.append(f"#{entry['id']} {entry['label']}: the log says {entry['to'] or 'not taught'}, "
                         f"the database {now or 'not taught'}")
    return found
