#!/usr/bin/env python3
"""Correct facts from the command line: one entry, or a batch.

Run from the repo root:
    python3 tools/correct.py show kanji 行            # what the row holds now, and its correction
    python3 tools/correct.py list [vocabulary]        # every correction
    python3 tools/correct.py set fixes.jsonl          # write corrections, then apply them
    echo '{...}' | python3 tools/correct.py set -     # one entry from stdin
    python3 tools/correct.py delete sentences 4562327 # remove corrections, then re-sync

The same as the back office's Edit, without the page: entries go through
pipeline/overrides.py's checks before anything is written, land in
content/overrides/, and pipeline/apply_overrides.py applies them on a copy of
db/ checked by tools/check.py.

**set** reads JSON Lines, a JSON list or one JSON object. Each entry is an
override (pipeline/overrides.py) plus its "kind":

    {"kind": "kanji", "character": "行", "translations": {"fr": "aller, voyage, rang"}, "reason": "…"}
    {"kind": "vocabulary", "jmdict_id": "1578850",
     "senses": {"en": [{"glosses": "to go; to move", "labels": ["vi"], "note": ""}]}, "reason": "…"}

An entry is merged into the row's existing correction: its fields replace
those fields, and a language it gives replaces that language's translation or
senses. `--replace` writes it as the whole correction instead. The batch is
all or nothing: if one entry is refused, or the applied result fails
tools/check.py, the override files are put back as they were and db/ is left
alone. Review the result with tools/diff.py, then commit.

**delete** runs the owning sync afterwards, which writes the source's value
back (the sentence sync takes minutes).
"""

import argparse
import json
import subprocess
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import apply_overrides  # noqa: E402
import overrides  # noqa: E402
import schema  # noqa: E402
from committed_db import sync_on_copy  # noqa: E402

# The sync that writes a kind's source facts back once its correction goes.
OWNING_SYNC: dict[str, str] = {"kanji": "sync_kanji", "vocabulary": "sync_vocabulary", "sentences": "sync_sentences"}


def connect() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{schema.DB_PATH}?mode=ro", uri=True)


def kind_of(name: str) -> overrides.Kind:
    if name not in overrides.KINDS:
        sys.exit(f"correct: unknown kind {name!r}; one of {', '.join(overrides.KINDS)}")
    return overrides.KINDS[name]


def existing(kind: str, key: object) -> dict | None:
    spec = overrides.KINDS[kind]
    return next((e for e in overrides.load(kind) if str(e[spec.key]) == str(key)), None)


def show(kind: str, key: str) -> None:
    kind_of(kind)
    with connect() as db:
        current = overrides.current_values(db, kind, key)
    if current is None:
        sys.exit(f"correct: no {kind} {key} in {schema.DB_PATH}")
    print(json.dumps({"current": current, "correction": existing(kind, key)}, ensure_ascii=False, indent=1))


def list_corrections(kinds: list[str]) -> None:
    for kind in kinds:
        spec = kind_of(kind)
        entries = overrides.load(kind)
        print(f"{kind}: {len(entries)}")
        for entry in entries:
            fields = [f for f in entry if f not in (spec.key, "reason")]
            print(f"  {entry[spec.key]}  {', '.join(fields)}  # {entry['reason']}")


def read_entries(source: str) -> list[dict]:
    text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        found = json.loads(text)
        return found if isinstance(found, list) else [found]
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]


def merged(kind: str, entry: dict, replace: bool) -> dict:
    """The entry as the whole correction: on top of the existing one unless
    `replace`, a language at a time for translations and senses."""
    old = existing(kind, entry[overrides.KINDS[kind].key])
    if replace or old is None:
        return entry
    result = {**old, **entry}
    for lists in ("translations", "senses"):
        if lists in old and lists in entry:
            result[lists] = {**old[lists], **entry[lists]}
    return result


def set_corrections(source: str, replace: bool, apply: bool) -> None:
    entries = read_entries(source)
    files = {kind: overrides.OVERRIDES_DIR / spec.file for kind, spec in overrides.KINDS.items()}
    saved = {kind: path.read_bytes() if path.exists() else None for kind, path in files.items()}

    def restore(problem: str) -> None:
        for kind, path in files.items():
            if saved[kind] is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(saved[kind])
        sys.exit(f"correct: {problem}; content/overrides/ is back as it was")

    with connect() as db:
        for number, raw in enumerate(entries, 1):
            entry = dict(raw)
            kind = entry.pop("kind", None)
            if kind not in overrides.KINDS:
                restore(f"entry {number} has no kind, or an unknown one ({kind!r})")
            key = entry.get(overrides.KINDS[kind].key)
            if key is None or overrides.current_values(db, kind, key) is None:
                restore(f"entry {number}: no {kind} {key} in {schema.DB_PATH}")
            try:
                overrides.put(kind, merged(kind, entry, replace))
            except (ValueError, KeyError, AttributeError) as problem:
                restore(f"entry {number} ({kind} {key}): {problem}")
    print(f"Wrote {len(entries)} correction(s) to {overrides.OVERRIDES_DIR}/.")
    if not apply:
        print("Not applied: run pipeline/apply_overrides.py.")
        return
    try:
        sync_on_copy("apply_overrides", apply_overrides.apply)
    except SystemExit as stop:
        if stop.code:
            restore(f"applying failed ({stop.code})")
    except Exception as problem:  # an override the database refuses
        restore(f"applying failed: {problem}")


def delete(kind: str, keys: list[str]) -> None:
    spec = kind_of(kind)
    unknown = [key for key in keys if existing(kind, key) is None]
    if unknown:
        sys.exit(f"correct: no {kind} correction for {', '.join(unknown)}")
    for key in keys:
        overrides.delete(kind, key)
    print(f"Deleted {len(keys)} {kind} correction(s) keyed on {spec.key}; running {OWNING_SYNC[kind]}.", flush=True)
    sys.exit(subprocess.run([sys.executable, str(ROOT / "pipeline" / f"{OWNING_SYNC[kind]}.py")]).returncode)


def main() -> None:
    parser = argparse.ArgumentParser(description="Correct facts in db/ through content/overrides/.")
    commands = parser.add_subparsers(dest="command", required=True)
    show_parser = commands.add_parser("show", help="a row's values now and its correction, as JSON")
    show_parser.add_argument("kind", choices=overrides.KINDS)
    show_parser.add_argument("key")
    list_parser = commands.add_parser("list", help="every correction")
    list_parser.add_argument("kinds", nargs="*", metavar="kind")
    set_parser = commands.add_parser("set", help="write corrections from a file (or - for stdin), then apply")
    set_parser.add_argument("source")
    set_parser.add_argument("--replace", action="store_true", help="each entry is the whole correction")
    set_parser.add_argument("--no-apply", action="store_true", help="write the files only")
    delete_parser = commands.add_parser("delete", help="remove corrections, then run the owning sync")
    delete_parser.add_argument("kind", choices=overrides.KINDS)
    delete_parser.add_argument("keys", nargs="+")
    args = parser.parse_args()

    if args.command == "show":
        show(args.kind, args.key)
    elif args.command == "list":
        list_corrections(args.kinds or list(overrides.KINDS))
    elif args.command == "set":
        set_corrections(args.source, args.replace, not args.no_apply)
    else:
        delete(args.kind, args.keys)


if __name__ == "__main__":
    main()
