#!/usr/bin/env bash
#
# One-time setup for a fresh clone: the Python environment for the pipeline and
# the tools, the git setting that makes database diffs readable, and the commit
# message hook.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt -r requirements-tools.txt

# .gitattributes maps *.db to the "sqlite" diff driver; this defines it. Git
# does not read driver commands from the repository, so each clone sets it.
git config diff.sqlite.textconv tools/sqlite_diff.sh
git config diff.sqlite.cachetextconv true

# Commit messages checked at commit time, the rules CI's commitlint enforces.
git config core.hooksPath .githooks

command -v sqlite3 >/dev/null || echo "setup: install sqlite3 for readable database diffs" >&2
echo "Ready. tools/browse.sh opens the database."
