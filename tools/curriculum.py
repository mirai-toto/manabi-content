#!/usr/bin/env python3
"""Change the curriculum in the committed database.

Run from the repo root:
    python3 tools/curriculum.py add 2183440 2873305 [--level 5]
    python3 tools/curriculum.py remove 1291910
    python3 tools/curriculum.py move 1522530 --level 5
    python3 tools/curriculum.py move-kanji 日 本 --level N4

Words are named by their JMdict id. pipeline/sync_vocabulary.py prints its
proposals as these very commands, so accepting one is running its line.

- **add** fills the word's facts the way the sync does, at the level the rules
  give it unless `--level` says otherwise. Only common JMdict entries can be
  added. It gets example sentences on the next pipeline/sync_sentences.py.
- **remove** deletes the word with its senses, kanji links and sentences.
- **move** changes its level.
- **move-kanji** changes a kanji's JLPT level. pipeline/sync_kanji.py never
  changes it; it only reports where kanji-data disagrees.

An added or moved word joins the level's last group if it has room, else opens
a new group after it, so no other word changes group. Coverage is recomputed
afterwards, and the result goes through tools/check.py before replacing db/,
like a sync.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import overrides  # noqa: E402
import sync_vocabulary  # noqa: E402
import vocabulary_rules  # noqa: E402
from committed_db import Report, sync_on_copy  # noqa: E402


def place(db: sqlite3.Connection, level: int) -> int:
    """The group a word joining `level` goes into."""
    last, count = db.execute(
        "SELECT group_index, count(*) FROM vocabulary_entries WHERE vocabulary_level = ? "
        "GROUP BY group_index ORDER BY group_index DESC LIMIT 1",
        (level,),
    ).fetchone() or (0, vocabulary_rules.GROUP_SIZE)
    return last if count < vocabulary_rules.GROUP_SIZE else last + 1


def vocabulary_id(db: sqlite3.Connection, jmdict_id: str) -> tuple[int, str, int] | None:
    """(id, word, level) of the word with this JMdict id, if we teach it."""
    return db.execute(
        "SELECT id, word, vocabulary_level FROM vocabulary_entries WHERE jmdict_id = ?", (jmdict_id,)
    ).fetchone()


def add(db: sqlite3.Connection, by_id: dict[str, dict], jmdict_ids: list[str], level: int | None) -> list[str]:
    rule_levels: dict[str, int] = vocabulary_rules.rule_levels(list(by_id.values()))
    taught: set[int] = set(vocabulary_rules.kanji_grades(db))
    done: list[str] = []
    for jmdict_id in jmdict_ids:
        entry = by_id.get(jmdict_id)
        if entry is None:
            sys.exit(f"curriculum: {jmdict_id} is not a common JMdict entry")
        if vocabulary_id(db, jmdict_id):
            sys.exit(f"curriculum: {entry['word']} ({jmdict_id}) is already taught")
        target = level or rule_levels.get(jmdict_id)
        if target is None:
            sys.exit(f"curriculum: the rules give {entry['word']} ({jmdict_id}) no level; pass --level")
        group = place(db, target)
        new_id = db.execute(
            "INSERT INTO vocabulary_entries (jmdict_id, word, reading, meaning, part_of_speech, "
            "vocabulary_level, group_index) VALUES (?, '', '', '', '', ?, ?)",
            (jmdict_id, target, group),
        ).lastrowid
        sync_vocabulary.write_facts(db, new_id, entry, taught)
        done += sync_vocabulary.apply_overrides(db, taught, {jmdict_id})
        done.append(f"added {entry['word']} ({jmdict_id}): level {target} group {group}")
    return done


def remove(db: sqlite3.Connection, jmdict_ids: list[str]) -> list[str]:
    done: list[str] = []
    for jmdict_id in jmdict_ids:
        row = vocabulary_id(db, jmdict_id)
        if row is None:
            sys.exit(f"curriculum: {jmdict_id} is not taught")
        word_id, word, _ = row
        if any(str(e["jmdict_id"]) == jmdict_id for e in overrides.load("vocabulary")):
            sys.exit(f"curriculum: {word} ({jmdict_id}) has an override; delete it from "
                     f"content/overrides/vocabulary.json first")
        db.execute(
            "DELETE FROM sentence_translations WHERE sentence_id IN "
            "(SELECT id FROM sentences WHERE vocabulary_id = ?)",
            (word_id,),
        )
        for table, column in (
            ("sentences", "vocabulary_id"),
            ("vocabulary_senses", "vocabulary_id"),
            ("vocabulary_kanji", "vocabulary_id"),
            ("vocabulary_entries", "id"),
        ):
            db.execute(f"DELETE FROM {table} WHERE {column} = ?", (word_id,))
        done.append(f"removed {word} ({jmdict_id})")
    return done


def move(db: sqlite3.Connection, jmdict_ids: list[str], level: int) -> list[str]:
    done: list[str] = []
    for jmdict_id in jmdict_ids:
        row = vocabulary_id(db, jmdict_id)
        if row is None:
            sys.exit(f"curriculum: {jmdict_id} is not taught")
        word_id, word, current = row
        if current == level:
            sys.exit(f"curriculum: {word} ({jmdict_id}) is already in level {level}")
        group = place(db, level)
        db.execute(
            "UPDATE vocabulary_entries SET vocabulary_level = ?, group_index = ? WHERE id = ?",
            (level, group, word_id),
        )
        done.append(f"moved {word} ({jmdict_id}): level {current} → {level} group {group}")
    return done


JLPT: tuple[str, ...] = ("N5", "N4", "N3", "N2", "N1")


def move_kanji(db: sqlite3.Connection, characters: list[str], level: str) -> list[str]:
    done: list[str] = []
    for character in characters:
        row = db.execute("SELECT jlpt_level FROM kanjis WHERE character = ?", (character,)).fetchone()
        if row is None:
            sys.exit(f"curriculum: {character} is not taught")
        if row[0] == level:
            sys.exit(f"curriculum: {character} is already {level}")
        db.execute("UPDATE kanjis SET jlpt_level = ? WHERE character = ?", (level, character))
        done.append(f"moved {character}: {row[0]} → {level}")
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description="Change the curriculum in db/.")
    commands = parser.add_subparsers(dest="command", required=True)
    add_parser = commands.add_parser("add", help="teach new words")
    add_parser.add_argument("jmdict_ids", nargs="+")
    add_parser.add_argument("--level", type=int, choices=range(1, 6), help="default: the rules' level")
    remove_parser = commands.add_parser("remove", help="stop teaching words")
    remove_parser.add_argument("jmdict_ids", nargs="+")
    move_parser = commands.add_parser("move", help="change words' level")
    move_parser.add_argument("jmdict_ids", nargs="+")
    move_parser.add_argument("--level", type=int, choices=range(1, 6), required=True)
    kanji_parser = commands.add_parser("move-kanji", help="change kanji's JLPT level")
    kanji_parser.add_argument("characters", nargs="+")
    kanji_parser.add_argument("--level", choices=JLPT, required=True)
    args = parser.parse_args()

    def change(db: sqlite3.Connection) -> Report:
        if args.command == "move-kanji":
            done = move_kanji(db, args.characters, args.level)
            return Report("Curriculum:\n" + "\n".join(f"  {line}" for line in done))
        candidates: list[dict] = vocabulary_rules.read_candidates(vocabulary_rules.kanji_grades(db))
        by_id: dict[str, dict] = {c["jmdictId"]: c for c in candidates}
        if args.command == "add":
            done = add(db, by_id, args.jmdict_ids, args.level)
        elif args.command == "remove":
            done = remove(db, args.jmdict_ids)
        else:
            done = move(db, args.jmdict_ids, args.level)
        sync_vocabulary.update_coverage(db, by_id)
        return Report("Curriculum:\n" + "\n".join(f"  {line}" for line in done))

    sync_on_copy("curriculum", change)


if __name__ == "__main__":
    main()
