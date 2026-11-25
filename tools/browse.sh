#!/usr/bin/env bash
#
# Open the content database in the browser, with Datasette: every table,
# filters, sorting, foreign keys followed, and SQL.
#
#   tools/browse.sh              db/manabi_do_content.db
#   tools/browse.sh other.db     any other database, e.g. dist/manabi_do_content.db
#
# Opened immutable, so browsing never writes to the committed file.
set -euo pipefail
cd "$(dirname "$0")/.."

db="${1:-db/manabi_do_content.db}"
datasette=.venv/bin/datasette
[ -x "$datasette" ] || datasette=datasette
command -v "$datasette" >/dev/null || { echo "browse: datasette missing; run tools/setup.sh" >&2; exit 1; }

exec "$datasette" serve -i "$db" --port "${PORT:-8001}" --setting sql_time_limit_ms 5000
