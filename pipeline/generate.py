#!/usr/bin/env python3
"""Bring the committed database up to date with the pinned sources and content/.

Steps (run from the repo root), each writing into db/manabi_do_content.db in
place and checked before it lands:
  1. sync_kanji.py       kanji facts (KANJIDIC2, KanjiVG)
  2. sync_vocabulary.py  word facts (JMdict, BCCWJ); reads the kanji grades
  3. sync_sentences.py   example sentences (Tatoeba); reads the words
  4. load_authored.py    kana and grammar from content/

Usage:
    python3 pipeline/generate.py [--no-sentences]

Flags:
    --no-sentences   Skip the sentence sync, about five minutes of tokenising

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
    # working directory.
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        sys.exit(result.returncode)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync the committed content database.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--no-sentences",
        action="store_true",
        help="Skip the sentence sync",
    )
    args = parser.parse_args()

    steps: list[str] = ["sync_kanji.py", "sync_vocabulary.py", "sync_sentences.py", "load_authored.py"]
    if args.no_sentences:
        steps.remove("sync_sentences.py")
    for step in steps:
        run([sys.executable, str(HERE / step)])


if __name__ == "__main__":
    main()
