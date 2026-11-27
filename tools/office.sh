#!/usr/bin/env bash
#
# The content back office, a local web page to see and change the content.
#
#   tools/office.sh     http://127.0.0.1:8002 (PORT=... to change)
#
# Every change it makes runs the pipeline scripts, so it follows the same
# rules as the command line. Local only: it binds to 127.0.0.1.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { echo "office: run tools/setup.sh first" >&2; exit 1; }
exec .venv/bin/python -m flask --app office.app run --host 127.0.0.1 --port "${PORT:-8002}"
