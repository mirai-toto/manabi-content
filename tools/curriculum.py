#!/usr/bin/env python3
"""Change the curriculum in the committed database.

Run from the repo root:
    python3 tools/curriculum.py add 2183440 2873305 [--level 5] --reason "…"
    python3 tools/curriculum.py remove 1291910 --reason "…"
    python3 tools/curriculum.py move 1522530 --level 5 --reason "…"
    python3 tools/curriculum.py move-kanji 日 本 --level N4 --reason "…"
    python3 tools/curriculum.py add-kanji 分 --level N5 --reason "…"
    python3 tools/curriculum.py remove-kanji 璽 --reason "…"
    python3 tools/curriculum.py log                 # what changed, newest first
    python3 tools/curriculum.py undo 12             # take change #12 back, marked undone
    python3 tools/curriculum.py forget-undone       # delete the undone lines
    python3 tools/curriculum.py proposals [--json]
    python3 tools/curriculum.py accept add:2183440 kanji-move:日:N4
    python3 tools/curriculum.py reject remove:1291910 --reason "still taught in N5 courses"
    python3 tools/curriculum.py unreject remove:1291910

Words are named by their JMdict id. pipeline/sync_vocabulary.py prints its
proposals as these very commands, so accepting one is running its line.

- **add** fills the word's facts the way the sync does, at the level the rules
  give it unless `--level` says otherwise. Only common JMdict entries can be
  added. It gets example sentences on the next pipeline/sync_sentences.py.
- **remove** deletes the word with its senses, kanji links and sentences, and
  takes it out of every sentence's word list. A word added here appears in
  other sentences' word lists on the next pipeline/sync_sentences.py.
- **move** changes its level.
- **move-kanji** changes a kanji's JLPT level and study group (`--group`,
  default the level's last; the same level with another group moves it
  between groups). Kanji groups have any size, and a group left empty closes
  up so they stay numbered 1 to n. pipeline/sync_kanji.py never changes
  either; it only reports where kanji-data disagrees on the level.
- **add-kanji** teaches a kanji: its facts and drawing the way the kanji sync
  writes them, and links to every taught word written with it. Those words'
  difficulty, which counts taught kanji, is rescored on the next
  pipeline/sync_vocabulary.py. **remove-kanji** stops teaching one.
- Every change needs a `--reason` and is recorded in
  content/curriculum_log.jsonl (pipeline/curriculum_log.py) once it passes
  tools/check.py. **log** lists them; **undo** runs the opposite change and
  marks the line undone; **forget-undone** deletes undone lines. Undoing a word's move puts it back in the group it left
  when that group has room; undoing a removal re-adds the word at the end of
  its level, with fresh example sentences on the next sentence sync.
- **proposals** lists what the latest syncs propose and nobody has decided
  yet, each with its key (pipeline/proposals.py).
- **accept** runs the commands above for the proposals with these keys.
- **reject** records them in content/curriculum_decisions.json with a reason,
  so the next sync stops proposing them; **unreject** takes one back.

An added or moved word joins the level's last group if it has room, else opens
a new group after it, so no other word changes group. Coverage is recomputed
afterwards, and the result goes through tools/check.py before replacing db/,
like a sync.
"""

import argparse
import json
import sqlite3
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import curriculum_log  # noqa: E402
import overrides  # noqa: E402
import proposals  # noqa: E402
import schema  # noqa: E402
import sync_kanji  # noqa: E402
import sync_vocabulary  # noqa: E402
import vocabulary_rules  # noqa: E402
from committed_db import Report, sync_on_copy  # noqa: E402

# What this run changed, for content/curriculum_log.jsonl once db/ holds it.
CHANGES: list[dict] = []


def place(db: sqlite3.Connection, level: int) -> int:
    """The group a word joining `level` goes into."""
    last, count = db.execute(
        "SELECT group_index, count(*) FROM vocabulary_entries WHERE vocabulary_level = ? "
        "GROUP BY group_index ORDER BY group_index DESC LIMIT 1",
        (level,),
    ).fetchone() or (0, vocabulary_rules.GROUP_SIZE)
    return last if count < vocabulary_rules.GROUP_SIZE else last + 1


def vocabulary_id(db: sqlite3.Connection, jmdict_id: str) -> tuple[int, str, int, int] | None:
    """(id, word, level, group) of the word with this JMdict id, if we teach it."""
    return db.execute(
        "SELECT id, word, vocabulary_level, group_index FROM vocabulary_entries WHERE jmdict_id = ?", (jmdict_id,)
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
        CHANGES.append({"action": "add", "target": jmdict_id, "label": entry["word"], "from": None, "to": target,
                        "group_to": group})
    return done


def remove(db: sqlite3.Connection, jmdict_ids: list[str]) -> list[str]:
    done: list[str] = []
    for jmdict_id in jmdict_ids:
        row = vocabulary_id(db, jmdict_id)
        if row is None:
            sys.exit(f"curriculum: {jmdict_id} is not taught")
        word_id, word, level, group = row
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
        db.execute("DELETE FROM sentence_words WHERE vocabulary_id = ? "
                   "OR tatoeba_id NOT IN (SELECT tatoeba_id FROM sentences WHERE tatoeba_id IS NOT NULL)", (word_id,))
        done.append(f"removed {word} ({jmdict_id})")
        CHANGES.append({"action": "remove", "target": jmdict_id, "label": word, "from": level, "to": None,
                        "group_from": group})
    return done


def has_room(db: sqlite3.Connection, level: int, group: int) -> bool:
    count: int = db.execute("SELECT count(*) FROM vocabulary_entries WHERE vocabulary_level = ? AND group_index = ?",
                            (level, group)).fetchone()[0]
    return 0 < count < vocabulary_rules.GROUP_SIZE


def move(db: sqlite3.Connection, jmdict_ids: list[str], level: int, group: int | None = None) -> list[str]:
    """Move words to `level`: into `group` when it is given and has room (an
    undo putting a word back), else into the level's last group."""
    done: list[str] = []
    for jmdict_id in jmdict_ids:
        row = vocabulary_id(db, jmdict_id)
        if row is None:
            sys.exit(f"curriculum: {jmdict_id} is not taught")
        word_id, word, current, current_group = row
        if current == level:
            sys.exit(f"curriculum: {word} ({jmdict_id}) is already in level {level}")
        target = group if group is not None and has_room(db, level, group) else place(db, level)
        db.execute(
            "UPDATE vocabulary_entries SET vocabulary_level = ?, group_index = ? WHERE id = ?",
            (level, target, word_id),
        )
        done.append(f"moved {word} ({jmdict_id}): level {current} → {level} group {target}"
                    + (f" (group {group} is full)" if group is not None and target != group else ""))
        CHANGES.append({"action": "move", "target": jmdict_id, "label": word, "from": current, "to": level,
                        "group_from": current_group, "group_to": target})
    return done


JLPT: tuple[str, ...] = ("N5", "N4", "N3", "N2", "N1")


def kanji_group(db: sqlite3.Connection, level: str, group: int | None) -> int:
    """The group a kanji joining `level` goes into: `group` when it exists or
    is the one after the last, else the last group. Kanji groups have any size."""
    last: int = db.execute("SELECT coalesce(max(group_index), 0) FROM kanjis WHERE jlpt_level = ?",
                           (level,)).fetchone()[0]
    if group is not None and 1 <= group <= last + 1:
        return group
    return max(last, 1)


def close_kanji_gaps(db: sqlite3.Connection, level: str) -> None:
    """Renumber a level's kanji groups 1 to n, after a move or a removal left
    one empty."""
    numbers = [n for (n,) in db.execute(
        "SELECT DISTINCT group_index FROM kanjis WHERE jlpt_level = ? ORDER BY 1", (level,))]
    for new, old in enumerate(numbers, 1):
        if new != old:
            db.execute("UPDATE kanjis SET group_index = ? WHERE jlpt_level = ? AND group_index = ?", (new, level, old))


def move_kanji(db: sqlite3.Connection, characters: list[str], level: str, group: int | None = None) -> list[str]:
    """Move kanji to `level`, into `group` (default its last group). The same
    level with another group moves a kanji between groups."""
    done: list[str] = []
    for character in characters:
        row = db.execute("SELECT jlpt_level, group_index FROM kanjis WHERE character = ?", (character,)).fetchone()
        if row is None:
            sys.exit(f"curriculum: {character} is not taught")
        current, current_group = row
        target = kanji_group(db, level, group)
        if (current, current_group) == (level, target):
            sys.exit(f"curriculum: {character} is already {level} group {target}")
        db.execute("UPDATE kanjis SET jlpt_level = ?, group_index = ? WHERE character = ?", (level, target, character))
        close_kanji_gaps(db, current)
        final: int = db.execute("SELECT group_index FROM kanjis WHERE character = ?", (character,)).fetchone()[0]
        done.append(f"moved {character}: {current} group {current_group} → {level} group {final}")
        CHANGES.append({"action": "move-kanji", "target": character, "label": character, "from": current,
                        "to": level, "group_from": current_group, "group_to": final})
    return done


def add_kanji(db: sqlite3.Connection, characters: list[str], level: str, group: int | None = None) -> list[str]:
    sources = sync_kanji.read_sources()
    taught: set[int] = set(vocabulary_rules.kanji_grades(db))
    done: list[str] = []
    for character in characters:
        if ord(character) in taught:
            sys.exit(f"curriculum: {character} is already taught")
        if "en" not in getattr(sources.kanjidic2.get(character), "meanings", {}):
            sys.exit(f"curriculum: {character} is not in KANJIDIC2 with an English meaning")
        target = kanji_group(db, level, group)
        db.execute("INSERT INTO kanjis (id, character, meaning, on_reading, kun_reading, jlpt_level, group_index) "
                   "VALUES (?, ?, '', '', '', ?, ?)", (ord(character), character, level, target))
        warnings = sync_kanji.write_facts(db, ord(character), character, sources)
        taught.add(ord(character))
        words = db.execute("SELECT id, word FROM vocabulary_entries WHERE instr(word, ?) > 0", (character,)).fetchall()
        for word_id, word in words:
            sync_vocabulary.link_kanji(db, word_id, word, taught)
        done.append(f"added {character} at {level} group {target}, written in {len(words)} taught words"
                    + "".join(f"; {w}" for w in warnings))
        CHANGES.append({"action": "add-kanji", "target": character, "label": character, "from": None, "to": level,
                        "group_to": target})
    return done


def remove_kanji(db: sqlite3.Connection, characters: list[str]) -> list[str]:
    """Stop teaching kanji: the kanji, its translations and the links words
    had to it. Those words' difficulty is rescored on the next
    pipeline/sync_vocabulary.py."""
    done: list[str] = []
    for character in characters:
        row = db.execute("SELECT id, jlpt_level, group_index FROM kanjis WHERE character = ?", (character,)).fetchone()
        if row is None:
            sys.exit(f"curriculum: {character} is not taught")
        if any(e["character"] == character for e in overrides.load("kanji")):
            sys.exit(f"curriculum: {character} has an override; delete it from content/overrides/kanji.json first")
        kanji_id, current, current_group = row
        links: int = db.execute("SELECT count(*) FROM vocabulary_kanji WHERE kanji_id = ?", (kanji_id,)).fetchone()[0]
        for table, column in (("kanji_translations", "kanji_id"), ("vocabulary_kanji", "kanji_id"), ("kanjis", "id")):
            db.execute(f"DELETE FROM {table} WHERE {column} = ?", (kanji_id,))
        close_kanji_gaps(db, current)
        done.append(f"removed {character} ({current} group {current_group}), unlinked from {links} words")
        CHANGES.append({"action": "remove-kanji", "target": character, "label": character, "from": current,
                        "to": None, "group_from": current_group})
    return done


def opposite(entry: dict) -> list[str]:
    """The command that takes a logged change back."""
    target, before = entry["target"], entry["from"]
    return {
        "move": ["move", target, "--level", str(before), "--group", str(entry.get("group_from"))],
        "add": ["remove", target],
        "remove": ["add", target, "--level", str(before)],
        "move-kanji": ["move-kanji", target, "--level", str(before), "--group", str(entry.get("group_from"))],
        "add-kanji": ["remove-kanji", target],
        "remove-kanji": ["add-kanji", target, "--level", str(before), "--group", str(entry.get("group_from"))],
    }[entry["action"]]


def undo(entry_id: int, reason: str) -> None:
    """Run the opposite of change #entry_id; the change is then marked undone
    rather than a line added."""
    entries = {e["id"]: e for e in curriculum_log.entries()}
    entry = entries.get(entry_id)
    if entry is None:
        sys.exit(f"curriculum: no change #{entry_id} in {curriculum_log.LOG_PATH}")
    if entry.get("undone"):
        sys.exit(f"curriculum: #{entry_id} is already undone")
    last = curriculum_log.undoable()[(curriculum_log.kind(entry), entry["target"])]
    if last["id"] != entry_id:
        sys.exit(f"curriculum: {entry['label']} changed since (#{last['id']}); undo that one first")
    args = opposite(entry)
    print(f"$ tools/curriculum.py {' '.join(args)}", flush=True)
    code = subprocess.run([sys.executable, __file__, *args, "--reason", reason, "--undoes", str(entry_id)]).returncode
    sys.exit(code)


def show_log(count: int) -> None:
    found = curriculum_log.entries()
    if not found:
        print(f"Nothing logged yet in {curriculum_log.LOG_PATH}.")
    for e in reversed(found[-count:]):
        before = f"{e['from'] or '–'}" + (f" g{e['group_from']}" if e.get("group_from") else "")
        after = f"{e['to'] or '–'}" + (f" g{e['group_to']}" if e.get("group_to") else "")
        moved = f"{before} → {after}"
        undone = f"  [undone {e['undone']['at']}: {e['undone']['reason']}]" if e.get("undone") else ""
        print(f"  #{e['id']:<4} {e['at']}  {e['action']:<12} {e['label']}  {moved}  # {e['reason']}{undone}")


def pending() -> proposals.Status:
    with sqlite3.connect(f"file:{schema.DB_PATH}?mode=ro", uri=True) as db:
        return proposals.status(db)


def show_proposals(as_json: bool) -> None:
    found = pending()
    if as_json:
        print(json.dumps([{"key": p.key, "command": p.command, **asdict(p)} for p in found.pending + found.kanji],
                         ensure_ascii=False, indent=1))
        return
    if found.at is None and found.kanji_at is None:
        print("No proposals saved: run pipeline/sync_vocabulary.py or pipeline/sync_kanji.py.")
        return
    for title, items in (("Words", found.pending), ("Kanji", found.kanji)):
        print(f"{title}: {len(items)} pending")
        for p in items:
            print(f"  {p.key:<30} {p.word}  {p.reason}")
    print(f"{len(found.rejected)} rejected, {found.applied} accepted since the sync.")


def chosen(keys: list[str]) -> list:
    """The pending proposals with these keys; any other key is an error."""
    found = pending()
    by_key = {p.key: p for p in found.pending + found.kanji}
    unknown = [key for key in keys if key not in by_key]
    if unknown:
        sys.exit(f"curriculum: not a pending proposal: {', '.join(unknown)} (see: tools/curriculum.py proposals)")
    return [by_key[key] for key in keys]


def accept(keys: list[str]) -> None:
    picked = chosen(keys)
    for args, items in proposals.accept_commands(picked):
        reason = "accepted proposal: " + "; ".join(sorted({p.reason for p in items}))
        keys = ",".join(p.key for p in items)
        print(f"$ tools/curriculum.py {' '.join(args)}", flush=True)
        if subprocess.run([sys.executable, __file__, *args, "--reason", reason, "--proposal", keys]).returncode:
            sys.exit("curriculum: stopped; the commands before this one are applied")


def reject(keys: list[str], reason: str) -> None:
    if not reason.strip():
        sys.exit("curriculum: a rejection needs a reason")
    proposals.reject(chosen(keys), reason)
    print(f"Rejected {len(keys)}; recorded in {proposals.DECISIONS_PATH}.")


def unreject(keys: list[str]) -> None:
    unknown = [key for key in keys if key not in proposals.rejections()]
    if unknown:
        sys.exit(f"curriculum: not rejected: {', '.join(unknown)}")
    for key in keys:
        proposals.unreject(key)
    print(f"Took back {len(keys)} rejection(s); the next sync proposes them again.")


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
    move_parser.add_argument("--group", type=int, help="this group if it has room (an undo); default the last")
    kanji_parser = commands.add_parser("move-kanji", help="change kanji's JLPT level")
    kanji_parser.add_argument("characters", nargs="+")
    kanji_parser.add_argument("--level", choices=JLPT, required=True)
    kanji_parser.add_argument("--group", type=int, help="the group within the level; default its last")
    add_kanji_parser = commands.add_parser("add-kanji", help="teach new kanji")
    add_kanji_parser.add_argument("characters", nargs="+")
    add_kanji_parser.add_argument("--level", choices=JLPT, required=True)
    add_kanji_parser.add_argument("--group", type=int, help="the group within the level; default its last")
    remove_kanji_parser = commands.add_parser("remove-kanji", help="stop teaching kanji")
    remove_kanji_parser.add_argument("characters", nargs="+")
    for changing in (add_parser, remove_parser, move_parser, kanji_parser, add_kanji_parser, remove_kanji_parser):
        changing.add_argument("--reason", required=True, help="why, recorded in content/curriculum_log.jsonl")
        changing.add_argument("--proposal", help=argparse.SUPPRESS)
        changing.add_argument("--undoes", type=int, help=argparse.SUPPRESS)
    log_parser = commands.add_parser("log", help="the curriculum changes, newest first")
    log_parser.add_argument("--last", type=int, default=30)
    undo_parser = commands.add_parser("undo", help="take a logged change back; it is marked undone")
    undo_parser.add_argument("id", type=int)
    undo_parser.add_argument("--reason", default="undone", help="why, kept on the undone line")
    forget_parser = commands.add_parser("forget-undone", help="delete undone lines from the log (git keeps them)")
    forget_parser.add_argument("id", type=int, nargs="?", help="one line; default all undone ones")
    list_parser = commands.add_parser("proposals", help="list the syncs' pending proposals")
    list_parser.add_argument("--json", action="store_true", help="every field, for a script or an agent")
    accept_parser = commands.add_parser("accept", help="accept proposals by key")
    accept_parser.add_argument("keys", nargs="+")
    reject_parser = commands.add_parser("reject", help="reject proposals by key, with a reason")
    reject_parser.add_argument("keys", nargs="+")
    reject_parser.add_argument("--reason", required=True)
    unreject_parser = commands.add_parser("unreject", help="take back a rejection")
    unreject_parser.add_argument("keys", nargs="+")
    args = parser.parse_args()

    if args.command == "proposals":
        show_proposals(args.json)
        return
    if args.command == "accept":
        accept(args.keys)
        return
    if args.command == "reject":
        reject(args.keys, args.reason)
        return
    if args.command == "unreject":
        unreject(args.keys)
        return
    if args.command == "log":
        show_log(args.last)
        return
    if args.command == "undo":
        undo(args.id, args.reason.strip() or "undone")
        return
    if args.command == "forget-undone":
        print(f"Deleted {curriculum_log.forget_undone(args.id)} undone line(s) from {curriculum_log.LOG_PATH}.")
        return
    if not args.reason.strip():
        sys.exit("curriculum: a change needs a reason")

    def change(db: sqlite3.Connection) -> Report:
        if args.command == "remove-kanji":
            done = remove_kanji(db, args.characters)
            return Report("Curriculum:\n" + "\n".join(f"  {line}" for line in done))
        if args.command in ("move-kanji", "add-kanji"):
            change_kanji = move_kanji if args.command == "move-kanji" else add_kanji
            done = change_kanji(db, args.characters, args.level, args.group)
            return Report("Curriculum:\n" + "\n".join(f"  {line}" for line in done))
        candidates: list[dict] = vocabulary_rules.read_candidates(
            vocabulary_rules.kanji_grades(db), dict(db.execute("SELECT jmdict_id, word FROM vocabulary_entries"))
        )
        by_id: dict[str, dict] = {c["jmdictId"]: c for c in candidates}
        if args.command == "add":
            done = add(db, by_id, args.jmdict_ids, args.level)
        elif args.command == "remove":
            done = remove(db, args.jmdict_ids)
        else:
            done = move(db, args.jmdict_ids, args.level, args.group)
        sync_vocabulary.update_coverage(db, by_id)
        return Report("Curriculum:\n" + "\n".join(f"  {line}" for line in done))

    def change_and_log(db: sqlite3.Connection) -> Report:
        # Logged before the check runs, since the check holds db/ to the log;
        # taken back below if the change is refused.
        report = change(db)
        if args.undoes is not None:
            curriculum_log.mark_undone(args.undoes, args.reason.strip())
        else:
            curriculum_log.append(CHANGES, args.reason.strip(), args.proposal)
        return report

    log = curriculum_log.LOG_PATH
    before: str | None = log.read_text(encoding="utf-8") if log.exists() else None
    try:
        sync_on_copy("curriculum", change_and_log)
    except BaseException:
        if before is None:
            log.unlink(missing_ok=True)
        else:
            log.write_text(before, encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
