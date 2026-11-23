#!/usr/bin/env python3
"""Orchestrate the full content generation pipeline.

Steps (run from the repo root):
  1. (--sync)         Re-seed content/characters/ and content/vocabulary/ from the sources
  2. Download missing KanjiVG SVGs into content/characters/kanji_svg/
  3. Build dist/manabi_do_content.db

Usage:
    python3 pipeline/generate.py [--no-sentences] [--sync]

Flags:
    --no-sentences   Skip Tatoeba sentence import (much faster, good for grammar/kanji edits)
    --sync           Re-seed the kanji and vocabulary JSON from JMdict, KANJIDIC2,
                     kanji-data and BCCWJ before building

Sources are pinned in sources.lock and fetched on demand by pipeline/fetch.py.
To take newer ones: python3 pipeline/fetch.py --upgrade [SOURCE...]
"""

import argparse
import subprocess
import sys
from pathlib import Path

# Siblings are resolved from this file, not from the caller's cwd, so moving the
# pipeline between directories cannot silently break the orchestration again.
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def run(cmd: list[str]) -> None:
    print(f"\n{'─' * 60}")
    print(f"▶ {' '.join(cmd)}")
    print(f"{'─' * 60}")
    # cwd=ROOT, because the children resolve their own paths against the
    # working directory. Without it they inherit the caller's, and running
    # this from anywhere but the repo root failed on schema/version.txt.
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        sys.exit(result.returncode)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rebuild all generated content for Manabi Do.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--no-sentences",
        action="store_true",
        help="Skip Tatoeba sentence import",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Re-seed kanji/vocabulary JSON from online sources before building",
    )
    args = parser.parse_args()

    if args.sync:
        run([sys.executable, str(HERE / "sync_content.py")])

    run([sys.executable, str(HERE / "download_kanjivg.py")])

    build_cmd = [sys.executable, str(HERE / "build_content_db.py")]
    if args.no_sentences:
        build_cmd.append("--no-sentences")
    run(build_cmd)


if __name__ == "__main__":
    main()
