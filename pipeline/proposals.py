"""Curriculum proposals: what the vocabulary rules would change, and what we
decided about it.

The sync never changes the curriculum (docs/01_philosophy.md). It proposes:
words the rules would add or leave out, and words they would put in another
level. Each proposal is accepted with tools/curriculum.py, or rejected.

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


def rejections() -> dict[str, dict]:
    """Rejected proposals by key."""
    if not DECISIONS_PATH.exists():
        return {}
    entries: list[dict] = json.loads(DECISIONS_PATH.read_text(encoding="utf-8")).get("rejected", [])
    return {entry["key"]: entry for entry in entries}


def _write_rejections(entries: dict[str, dict]) -> None:
    ordered = sorted(entries.values(), key=lambda e: (e["action"], e["jmdict_id"]))
    DECISIONS_PATH.write_text(
        json.dumps({"rejected": ordered}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def reject(proposals: list[Proposal], reason: str) -> None:
    if not reason.strip():
        raise ValueError("a rejection needs a reason")
    entries = rejections()
    for p in proposals:
        entries[p.key] = {
            "key": p.key, "action": p.action, "jmdict_id": p.jmdict_id, "word": p.word,
            **({"level": p.level} if p.action == "move" else {}),
            "reason": reason.strip(),
        }
    _write_rejections(entries)


def unreject(key: str) -> None:
    entries = rejections()
    entries.pop(key, None)
    _write_rejections(entries)


def save(kind: str, proposals: list[Proposal]) -> None:
    """Record one sync's proposals in data/proposals.json, beside the other
    kind's."""
    saved: dict = json.loads(PROPOSALS_PATH.read_text(encoding="utf-8")) if PROPOSALS_PATH.exists() else {}
    saved[kind] = {"at": time.time(), "proposals": [asdict(p) for p in proposals]}
    PROPOSALS_PATH.parent.mkdir(exist_ok=True)
    PROPOSALS_PATH.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")


def load(kind: str) -> tuple[list[Proposal], float | None]:
    """The latest saved proposals of `kind`, and when the sync saved them."""
    if not PROPOSALS_PATH.exists():
        return [], None
    saved = json.loads(PROPOSALS_PATH.read_text(encoding="utf-8")).get(kind)
    if not saved:
        return [], None
    return [Proposal(**p) for p in saved["proposals"]], saved["at"]
