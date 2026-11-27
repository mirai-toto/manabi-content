"""What the back office reads: the committed database, the sources lock, the
checks and git. Nothing here writes."""

import json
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
    url: str


def sources() -> list[Source]:
    """Every pinned download, and whether its file is in data/ already."""
    lock: dict[str, dict[str, str]] = fetch.load_lock()
    return [
        Source(key, entry["version"], entry.get("fetched", ""), (ROOT / fetch.DOWNLOADS[key].path).exists(),
               entry.get("url", ""))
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
    """Word proposals neither rejected nor already applied, add first."""
    kanji: list
    """Kanji proposals neither rejected nor already applied."""
    kanji_at: float | None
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

    kanji_found, kanji_at = proposals.load("kanji")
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
    return Proposals(pending, kanji, kanji_at, list(rejected.values()),
                     sum(1 for p in found if applied(p)) + sum(1 for p in kanji_found if kanji_applied(p)), at)


def proposal_by_key(key: str):
    kind = "kanji" if key.startswith("kanji-") else "vocabulary"
    return next((p for p in proposals.load(kind)[0] if p.key == key), None)


def reject_proposals(keys: list[str], reason: str) -> None:
    found = [p for p in (proposal_by_key(key) for key in keys) if p]
    proposals.reject(found, reason)


def unreject(key: str) -> None:
    proposals.unreject(key)


# What a correction form shows and can change, per kind.
CORRECTABLE: dict[str, dict] = {
    "kanji": {"table": "kanjis", "key": "character", "label": "Kanji",
              "fields": ["meaning", "on_reading", "kun_reading"], "lists": "translations"},
    "vocabulary": {"table": "vocabulary_entries", "key": "jmdict_id", "label": "Word",
                   "fields": ["word", "reading", "meaning", "part_of_speech"], "lists": "senses"},
    "sentences": {"table": "sentences", "key": "tatoeba_id", "label": "Sentence",
                  "fields": ["furigana"], "lists": "translations"},
}


def all_overrides() -> dict[str, list[dict]]:
    return {kind: overrides.load(kind) for kind in CORRECTABLE}


def current_values(db: sqlite3.Connection, kind: str, key: str) -> dict | None:
    """The row's present values for every correctable field, overrides
    included. None when the key is not in the database."""
    spec = CORRECTABLE[kind]
    row = db.execute(f"SELECT * FROM {spec['table']} WHERE {spec['key']} = ? LIMIT 1", (key,)).fetchone()
    if row is None:
        return None
    values: dict = {field: row[field] or "" for field in spec["fields"]}
    if kind == "kanji":
        values["translations"] = dict(db.execute(
            "SELECT locale, meaning FROM kanji_translations WHERE kanji_id = ? ORDER BY locale <> 'en', locale",
            (row["id"],)).fetchall())
    elif kind == "sentences":
        values["japanese"] = row["japanese"]
        values["translations"] = dict(db.execute(
            "SELECT locale, translation FROM sentence_translations WHERE sentence_id = ? "
            "ORDER BY locale <> 'eng', locale", (row["id"],)).fetchall())
    else:
        senses: dict[str, list[dict]] = {}
        for locale, glosses, labels, note in db.execute(
            "SELECT locale, glosses, labels, note FROM vocabulary_senses WHERE vocabulary_id = ? "
            "ORDER BY locale <> 'en', locale, position", (row["id"],)
        ):
            senses.setdefault(locale, []).append(
                {"glosses": glosses, "labels": [c for c in (labels or "").split(",") if c], "note": note or ""})
        values["senses"] = senses
    return values


def form_values(kind: str, current: dict, form) -> dict:
    """A submitted edit form (a MultiDict) in current_values' shape, plus its
    reason, to show the page again as it was sent when the save fails."""
    spec = CORRECTABLE[kind]
    values: dict = {**current, "reason": form.get("reason", "")}
    for field in spec["fields"]:
        values[field] = form.get(f"f_{field}", current[field])
    lists = spec["lists"]
    if lists == "senses":
        values["senses"] = {
            locale: [{"glosses": glosses, "labels": [c for c in labels.split(",") if c], "note": note}
                     for glosses, labels, note in zip(form.getlist(f"senses_{locale}_glosses"),
                                                      form.getlist(f"senses_{locale}_labels"),
                                                      form.getlist(f"senses_{locale}_note"))]
            for locale in current["senses"]
        }
    else:
        values[lists] = {locale: form.get(f"{lists}_{locale}", old) for locale, old in current[lists].items()}
    return values


def _form_senses(form, locale: str) -> list:
    """The senses a form gives for one language, rows with no glosses dropped;
    a sense with neither labels nor a note is saved as its glosses alone."""
    rows = zip(form.getlist(f"senses_{locale}_glosses"), form.getlist(f"senses_{locale}_labels"),
               form.getlist(f"senses_{locale}_note"))
    senses: list = []
    for glosses, labels, note in rows:
        glosses, note = glosses.strip(), note.strip()
        codes = [c.strip() for c in labels.split(",") if c.strip()]
        if not glosses:
            continue
        extra = {k: v for k, v in (("labels", codes), ("note", note)) if v}
        senses.append({"glosses": glosses, **extra} if extra else glosses)
    return senses


LABEL_GROUPS: list[tuple[str, str]] = [
    ("grammar", "Grammar"), ("usage", "Usage"), ("subject", "Subject"), ("dialect", "Dialect"),
]
LABEL_LOCALES: tuple[str, ...] = ("en", "fr", "de")


def sense_labels() -> dict[str, dict]:
    """content/sense_labels.json: code → {group, en, fr, de}, each language
    {short, long}."""
    return json.loads(overrides.SENSE_LABELS_PATH.read_text(encoding="utf-8"))


def label_usage(db: sqlite3.Connection) -> dict[str, int]:
    """How many English senses carry each label."""
    found: dict[str, int] = {}
    for (labels,) in db.execute("SELECT labels FROM vocabulary_senses WHERE locale = 'en' AND labels <> ''"):
        for code in labels.split(","):
            found[code] = found.get(code, 0) + 1
    return found


def save_sense_labels(rows: list[dict[str, str]]) -> None:
    """Write content/sense_labels.json from the labels page, checked first:
    a code once, made of letters and dashes, with an abbreviation and a name
    in every language."""
    labels: dict[str, dict] = {}
    for row in rows:
        code = row["code"].strip()
        if not code:
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z-]*", code):
            raise ValueError(f"{code!r} is not a code: letters and dashes only, like col or net-sl")
        if code in labels:
            raise ValueError(f"{code} is listed twice")
        missing = [f"{locale} {kind}" for locale in LABEL_LOCALES for kind in ("short", "long")
                   if not row.get(f"{locale}_{kind}", "").strip()]
        if missing:
            raise ValueError(f"{code} has no {', '.join(missing).replace('short', 'abbreviation').replace('long', 'name')}")
        if row.get("group") not in dict(LABEL_GROUPS):
            raise ValueError(f"{code} has no group")
        labels[code] = {"group": row["group"], **{
            locale: {"short": row[f"{locale}_short"].strip(), "long": row[f"{locale}_long"].strip()}
            for locale in LABEL_LOCALES
        }}
    overrides.SENSE_LABELS_PATH.write_text(json.dumps(labels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def correction_entry(kind: str, key: str, current: dict, form, existing: dict | None) -> dict:
    """The override a submitted form (a MultiDict) asks for: the fields that
    differ from the row now, plus those the existing override already sets."""
    spec = CORRECTABLE[kind]
    entry: dict = {overrides.KINDS[kind].key: int(key) if kind == "sentences" else key}
    keep = set(existing or {}) - {"reason"}
    for field in spec["fields"]:
        if f"f_{field}" not in form:
            continue
        value = form[f"f_{field}"].strip()
        if value != current[field] or field in keep:
            entry[field] = value
    lists = spec["lists"]
    changed: dict = dict((existing or {}).get(lists, {}))
    for locale, old in current[lists].items():
        if lists == "senses":
            if f"senses_{locale}_glosses" not in form:
                continue
            new = _form_senses(form, locale)
            if overrides.sense_items(new) != old:
                changed[locale] = new
        elif f"{lists}_{locale}" in form:
            new = form[f"{lists}_{locale}"].strip()
            if new != old:
                changed[locale] = new
    if changed:
        entry[lists] = changed
    entry["reason"] = form.get("reason", "").strip()
    return entry


def save_correction(kind: str, entry: dict) -> None:
    overrides.put(kind, entry)


def delete_correction(kind: str, key: str) -> None:
    overrides.delete(kind, key)
