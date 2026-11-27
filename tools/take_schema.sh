#!/usr/bin/env bash
#
# Take the app's schema after it changed, and bring db/ across.
#
#   tools/take_schema.sh [path to manabi-do]     default: ../manabi-do
#
# The app owns schema.drift: it also holds the learners' own tables and the
# migrations that upgrade them. This repo keeps a copy. A schema change is
# drafted on an app branch first, unmerged; with that branch checked out, this
# copies the file and its version number, rebuilds db/ on the new schema
# keeping every shared column (pipeline/migrate.py), and checks the result.
# Then run the sync that fills any new column, commit, merge and tag here; the
# app branch then pins the tag and its CI checks the release fits.
set -euo pipefail
cd "$(dirname "$0")/.."

app="${1:-../manabi-do}"
schema="$app/manabi_do/lib/data/database/schema.drift"
database="$app/manabi_do/lib/data/database/app_database.dart"
[ -f "$schema" ] || { echo "take_schema: no schema at $schema; pass the manabi-do path" >&2; exit 1; }

version="$(sed -nE 's/.*int get schemaVersion => ([0-9]+);.*/\1/p' "$database")"
[ -n "$version" ] || { echo "take_schema: could not read schemaVersion from $database" >&2; exit 1; }
current="$(tr -d '[:space:]' < schema/version.txt)"
if cmp -s "$schema" schema/content.drift && [ "$version" = "$current" ]; then
  echo "take_schema: already on the app's schema (v$version)"
  exit 0
fi

cp "$schema" schema/content.drift
echo "$version" > schema/version.txt
echo "Schema v$current → v$version copied from $app"

python=".venv/bin/python"
[ -x "$python" ] || python=python3
"$python" pipeline/migrate.py
"$python" tools/check.py
echo "Next: run the sync that fills any new column, review with tools/diff.py, commit."
