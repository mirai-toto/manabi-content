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
    """move, add or remove. Only a move has a command yet."""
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
        if self.action == "move":
            return f"tools/curriculum.py move-kanji {self.character} --level {self.level}"
        return f"(no command: {self.action} a kanji by hand)"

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
