"""What the back office reads: the committed database, the sources lock, the
checks and git. Nothing here writes."""

import re
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

import fetch  # noqa: E402
import overrides  # noqa: E402
import proposals  # noqa: E402
import schema  # noqa: E402

DB_PATH = ROOT / schema.DB_PATH

# The app's tables that only ever hold a learner's data. Always empty here.
USER_TABLES: frozenset[str] = frozenset({
    "srs_cards", "progress_entries", "grammar_lesson_progress",
    "grammar_lesson_starts", "grammar_chapter_unlocks", "exercises",
})


def overrides_for(kind: str, key: object) -> list[dict]:
    """The entries of content/overrides/<kind>.json for one row."""
    field = overrides.KINDS[kind].key
    return [entry for entry in overrides.load(kind) if str(entry[field]) == str(key)]


def connect() -> sqlite3.Connection:
    """A read-only connection to the committed database."""
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


@dataclass(frozen=True)
class Table:
    name: str
    rows: int
    user: bool


def tables(db: sqlite3.Connection) -> list[Table]:
    names: list[str] = [
        row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return [
        Table(name, db.execute(f"SELECT count(*) FROM {name}").fetchone()[0], name in USER_TABLES)
        for name in names
    ]


@dataclass(frozen=True)
class Versions:
    schema_file: int
    database: int


def versions(db: sqlite3.Connection) -> Versions:
    return Versions(schema.version(), db.execute("PRAGMA user_version").fetchone()[0])


@dataclass(frozen=True)
class Source:
    key: str
    version: str
    fetched: str
    cached: bool


def sources() -> list[Source]:
    """Every pinned download, and whether its file is in data/ already."""
    lock: dict[str, dict[str, str]] = fetch.load_lock()
    return [
        Source(key, entry["version"], entry.get("fetched", ""), (ROOT / fetch.DOWNLOADS[key].path).exists())
        for key, entry in sorted(lock.items())
    ]


@dataclass(frozen=True)
class Rule:
    name: str
    ok: bool
    details: list[str]


@dataclass(frozen=True)
class CheckResult:
    rules: list[Rule]
    summary: str

    @property
    def ok(self) -> bool:
        return all(rule.ok for rule in self.rules)


def run_check() -> CheckResult:
    """Run tools/check.py on the committed database and read its report."""
    out = subprocess.run(
        [sys.executable, "tools/check.py"], cwd=ROOT, capture_output=True, text=True
    ).stdout
    rules: list[Rule] = []
    summary = ""
    for line in out.splitlines():
        match = re.match(r"^(ok  |FAIL)  (.*)$", line)
        if match:
            rules.append(Rule(match.group(2), match.group(1) == "ok  ", []))
        elif line.startswith("        ") and rules:
            rules[-1].details.append(line.strip())
        elif line.strip():
            summary = line.strip()
    return CheckResult(rules, summary)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


@dataclass(frozen=True)
class GitState:
    branch: str
    last_commit: str
    last_release: str
    changes: list[str]
    """Uncommitted changes to the content: `M db/manabi_do_content.db`…"""


def git_state() -> GitState:
    status = _git("status", "--porcelain", "--", "db", "content", "sources.lock", "schema")
    return GitState(
        branch=_git("branch", "--show-current"),
        last_commit=_git("log", "-1", "--format=%h %s (%cr)"),
        last_release=_git("describe", "--tags", "--abbrev=0", "--match", "v*.*"),
        changes=[line for line in status.splitlines() if line],
    )


@dataclass(frozen=True)
class Proposals:
    pending: list
    """Proposals neither rejected nor already applied, add first."""
    rejected: list[dict]
    """Rejection entries from content/curriculum_decisions.json."""
    applied: int
    """Proposals the curriculum already matches, accepted since the sync."""
    at: float | None


def curriculum_proposals(db: sqlite3.Connection) -> Proposals:
    found, at = proposals.load("vocabulary")
    rejected = proposals.rejections()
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
    return Proposals(pending, list(rejected.values()), sum(1 for p in found if applied(p)), at)


def proposal_by_key(key: str):
    return next((p for p in proposals.load("vocabulary")[0] if p.key == key), None)


def reject_proposals(keys: list[str], reason: str) -> None:
    found = [p for p in (proposal_by_key(key) for key in keys) if p]
    proposals.reject(found, reason)


def unreject(key: str) -> None:
    proposals.unreject(key)
