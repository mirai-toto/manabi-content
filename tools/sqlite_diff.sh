#!/usr/bin/env bash
#
# Git textconv for *.db: turns a database into SQL so `git diff` and `git log -p`
# show which rows changed instead of "Binary files differ". Wired up by
# tools/setup.sh.
set -euo pipefail
exec sqlite3 -readonly "$1" .dump
