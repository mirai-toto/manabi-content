#!/usr/bin/env python3
"""Pause a source, or take it back: the kill switch.

Run from the repo root:
    python3 tools/pause_source.py                                  # what is paused
    python3 tools/pause_source.py pause bccwj --reason "NINJAL asked us to stop"
    python3 tools/pause_source.py resume bccwj

A paused source is no longer read or downloaded, and what it already gave the
database stays as it is: nothing is deleted. The switch lives in
content/sources.json, committed with the data, so commit it with the next
sync. What a pause means for each source is in pipeline/sources.py (PAUSABLE).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import sources  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Pause a source or resume it.")
    commands = parser.add_subparsers(dest="command")
    pause_parser = commands.add_parser("pause", help="stop reading a source; keep what it gave")
    pause_parser.add_argument("key", choices=sorted(sources.PAUSABLE))
    pause_parser.add_argument("--reason", required=True)
    resume_parser = commands.add_parser("resume", help="read a paused source again")
    resume_parser.add_argument("key", choices=sorted(sources.PAUSABLE))
    args = parser.parse_args()

    if args.command == "pause":
        try:
            sources.pause(args.key, args.reason)
        except ValueError as problem:
            sys.exit(f"pause_source: {problem}")
        print(f"Paused {args.key}: {sources.PAUSABLE[args.key]}")
        print(f"Run the syncs that read it, then commit {sources.SWITCHES_PATH} with the result.")
    elif args.command == "resume":
        sources.resume(args.key)
        print(f"Resumed {args.key}; its next sync reads it again (pipeline/fetch.py fetches it if missing).")
    else:
        found = sources.paused()
        if not found:
            print("No source is paused.")
        for key, switch in found.items():
            print(f"{key}: paused since {switch['since']}, {switch['reason']}")
        print(f"Pausable: {', '.join(sorted(sources.PAUSABLE))}")


if __name__ == "__main__":
    main()
