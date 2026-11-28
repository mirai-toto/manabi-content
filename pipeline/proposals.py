"""Curriculum proposals: what the sources would change, and what we decided
about it.

The syncs never change the curriculum (docs/01_philosophy.md). They propose:
words the vocabulary rules would add or leave out, or put in another level;
kanji whose JLPT level kanji-data gives differently, or that kanji-data adds or
drops. Each proposal is accepted with tools/curriculum.py, or rejected.

- data/proposals.json (not committed) holds the latest sync's proposals,
  rejected ones included, so the back office can show them without re-running
  the sync.
- content/curriculum_decisions.json (committed) holds the rejected ones, each
  with a reason, so the next sync does not propose them again.
"""

import json
import sqlite3
import time
from dataclasses import asdict, dataclass
from pathlib import Path

PROPOSALS_PATH = Path("data/proposals.json")
DECISIONS_PATH = Path("content/curriculum_decisions.json")


@dataclass(frozen=True)
class Proposal:
    action: str
    """add, remove or move."""
    jmdict_id: str
    word: str
    reason: str
    level: int | None = None
    """The level the rules give it: where an add or a move would put it."""
    current_level: int | None = None
    meaning: str = ""

    @property
    def key(self) -> str:
        """What a rejection is recorded under. A move is keyed on its target,
        so rejecting "move to 5" does not hide a later "move to 3"."""
        return f"{self.action}:{self.jmdict_id}" + (f":{self.level}" if self.action == "move" else "")

    @property
    def command(self) -> str:
        """The tools/curriculum.py command that accepts it."""
        if self.action == "move":
            return f"tools/curriculum.py move {self.jmdict_id} --level {self.level}"
        return f"tools/curriculum.py {self.action} {self.jmdict_id}"

    def __str__(self) -> str:
        return f"{self.command}  # {self.word}: {self.reason}"

    def rejection(self, reason: str) -> dict:
        return {
            "key": self.key, "action": self.action, "jmdict_id": self.jmdict_id, "word": self.word,
            **({"level": self.level} if self.action == "move" else {}),
            "reason": reason,
        }


@dataclass(frozen=True)
class KanjiProposal:
    action: str
    """move, add or remove."""
    character: str
    reason: str
    level: str | None = None
    """kanji-data's level: where a move or an add would put it."""
    current_level: str | None = None
    meaning: str = ""

    @property
    def key(self) -> str:
        return f"kanji-{self.action}:{self.character}" + (f":{self.level}" if self.action == "move" else "")

    @property
    def word(self) -> str:
        return self.character

    @property
    def command(self) -> str:
        if self.action == "remove":
            return f"tools/curriculum.py remove-kanji {self.character}"
        return f"tools/curriculum.py {self.action}-kanji {self.character} --level {self.level}"

    def __str__(self) -> str:
        return f"{self.command}  # {self.character}: {self.reason}"

    def rejection(self, reason: str) -> dict:
        return {
            "key": self.key, "action": f"kanji-{self.action}", "character": self.character, "word": self.character,
            **({"level": self.level} if self.action == "move" else {}),
            "reason": reason,
        }


KINDS: dict[str, type] = {"vocabulary": Proposal, "kanji": KanjiProposal}


def rejections() -> dict[str, dict]:
    """Rejected proposals by key."""
    if not DECISIONS_PATH.exists():
        return {}
    entries: list[dict] = json.loads(DECISIONS_PATH.read_text(encoding="utf-8")).get("rejected", [])
    return {entry["key"]: entry for entry in entries}


def _write_rejections(entries: dict[str, dict]) -> None:
    ordered = sorted(entries.values(), key=lambda e: (e["action"], e.get("jmdict_id") or e.get("character", "")))
    DECISIONS_PATH.write_text(
        json.dumps({"rejected": ordered}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def reject(proposals: list, reason: str) -> None:
    """Reject word or kanji proposals, with one reason for all."""
    if not reason.strip():
        raise ValueError("a rejection needs a reason")
    entries = rejections()
    for p in proposals:
        entries[p.key] = p.rejection(reason.strip())
    _write_rejections(entries)


def unreject(key: str) -> None:
    entries = rejections()
    entries.pop(key, None)
    _write_rejections(entries)


def save(kind: str, proposals: list) -> None:
    """Record one sync's proposals in data/proposals.json, beside the other
    kind's."""
    saved: dict = json.loads(PROPOSALS_PATH.read_text(encoding="utf-8")) if PROPOSALS_PATH.exists() else {}
    saved[kind] = {"at": time.time(), "proposals": [asdict(p) for p in proposals]}
    PROPOSALS_PATH.parent.mkdir(exist_ok=True)
    PROPOSALS_PATH.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")


def load(kind: str) -> tuple[list, float | None]:
    """The latest saved proposals of `kind`, and when the sync saved them."""
    if not PROPOSALS_PATH.exists():
        return [], None
    saved = json.loads(PROPOSALS_PATH.read_text(encoding="utf-8")).get(kind)
    if not saved:
        return [], None
    return [KINDS[kind](**p) for p in saved["proposals"]], saved["at"]


@dataclass(frozen=True)
class Status:
    pending: list
    """Word proposals neither rejected nor already applied, add first."""
    kanji: list
    """Kanji proposals neither rejected nor already applied."""
    kanji_at: float | None
    rejected: list[dict]
    """Rejection entries from content/curriculum_decisions.json."""
    applied: int
    """Proposals the curriculum already matches, accepted since the sync."""
    at: float | None


def status(db: sqlite3.Connection) -> Status:
    """The latest syncs' proposals against the curriculum now: pending ones,
    rejected ones, and how many were accepted since."""
    found, at = load("vocabulary")
    rejected = rejections()
    levels: dict[str, int] = dict(db.execute("SELECT jmdict_id, vocabulary_level FROM vocabulary_entries"))

    def applied(p) -> bool:
        if p.action == "add":
            return p.jmdict_id in levels
        if p.action == "remove":
            return p.jmdict_id not in levels
        return levels.get(p.jmdict_id) == p.level

    order = {"add": 0, "move": 1, "remove": 2}
    pending = sorted(
        (p for p in found if p.key not in rejected and not applied(p)),
        key=lambda p: (order[p.action], p.level or 0, p.word),
    )

    kanji_found, kanji_at = load("kanji")
    jlpt: dict[str, str] = dict(db.execute("SELECT character, jlpt_level FROM kanjis"))

    def kanji_applied(p) -> bool:
        if p.action == "add":
            return p.character in jlpt
        if p.action == "remove":
            return p.character not in jlpt
        return jlpt.get(p.character) == p.level

    kanji = sorted(
        (p for p in kanji_found if p.key not in rejected and not kanji_applied(p)),
        key=lambda p: (order[p.action], p.level or "", p.character),
    )
    return Status(pending, kanji, kanji_at, list(rejected.values()),
                     sum(1 for p in found if applied(p)) + sum(1 for p in kanji_found if kanji_applied(p)), at)


def by_key(key: str):
    """The latest sync's word or kanji proposal with this key, if any."""
    kind = "kanji" if key.startswith("kanji-") else "vocabulary"
    return next((p for p in load(kind)[0] if p.key == key), None)


JLPT: tuple[str, ...] = ("N5", "N4", "N3", "N2", "N1")


def accept_commands(chosen: list) -> list[tuple[list[str], list]]:
    """The tools/curriculum.py arguments that accept these proposals, each
    with the proposals it accepts: one command per action, and per target
    level for moves and kanji."""
    words = [p for p in chosen if isinstance(p, Proposal)]
    kanji = [p for p in chosen if isinstance(p, KanjiProposal)]
    commands: list[tuple[list[str], list]] = []

    def command(args: list[str], items: list) -> None:
        if items:
            commands.append((args, items))

    adds = [p for p in words if p.action == "add"]
    command(["add", *[p.jmdict_id for p in adds]], adds)
    for level in sorted({p.level for p in words if p.action == "move"}):
        moves = [p for p in words if p.action == "move" and p.level == level]
        command(["move", *[p.jmdict_id for p in moves], "--level", str(level)], moves)
    removes = [p for p in words if p.action == "remove"]
    command(["remove", *[p.jmdict_id for p in removes]], removes)
    for action in ("add", "move"):
        for level in JLPT:
            items = [p for p in kanji if p.action == action and p.level == level]
            command([f"{action}-kanji", *[p.character for p in items], "--level", level], items)
    gone = [p for p in kanji if p.action == "remove"]
    command(["remove-kanji", *[p.character for p in gone]], gone)
    return commands
