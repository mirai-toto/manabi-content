#!/usr/bin/env python3
"""Compare the vendored schema with an app checkout's copy, by hand.

The app owns `schema.drift`, because drift generates its Dart code from that
file. This repo keeps a copy so the pipeline can create the tables without the
app checked out. This answers "does my copy match that checkout?" while a
schema change is drafted. CI does not run it: this repo checks only itself,
and the app checks the release it pins.

Run from the repo root, with the app repo beside this one:
    python3 pipeline/check_schema.py [--app ../manabi-do]
"""

import argparse
import difflib
import re
import sys
from pathlib import Path

HERE: Path = Path(__file__).resolve().parent.parent
VENDORED: Path = HERE / "schema" / "content.drift"
VERSION_FILE: Path = HERE / "schema" / "version.txt"


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the schema copies match.")
    parser.add_argument(
        "--app",
        default="../manabi-do",
        help="Path to the app repo (default: ../manabi-do)",
    )
    args = parser.parse_args()

    app_root: Path = Path(args.app).expanduser().resolve()
    app_schema: Path = app_root / "manabi_do/lib/data/database/schema.drift"
    app_db: Path = app_root / "manabi_do/lib/data/database/app_database.dart"

    if not app_schema.exists():
        sys.exit(f"app schema not found at {app_schema}. Pass --app <path>.")

    ours: str = VENDORED.read_text(encoding="utf-8")
    theirs: str = app_schema.read_text(encoding="utf-8")
    if ours != theirs:
        diff: list[str] = list(
            difflib.unified_diff(
                ours.splitlines(), theirs.splitlines(),
                fromfile="schema/content.drift (this repo)",
                tofile=str(app_schema),
                lineterm="",
            )
        )
        print("\n".join(diff))
        sys.exit("schema copies differ. Copy the app's file over schema/content.drift.")

    match = re.search(r"int get schemaVersion => (\d+);", app_db.read_text(encoding="utf-8"))
    if not match:
        sys.exit(f"could not read schemaVersion from {app_db}")
    app_version: str = match.group(1)
    our_version: str = VERSION_FILE.read_text(encoding="utf-8").strip()
    if app_version != our_version:
        sys.exit(
            f"schema version differs: this repo says {our_version}, "
            f"the app says {app_version}. Update schema/version.txt."
        )

    print(f"schema and version match (v{our_version}).")


if __name__ == "__main__":
    main()
