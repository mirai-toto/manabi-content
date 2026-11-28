#!/usr/bin/env python3
"""Check that a content database holds the rules it must hold.

Run from the repo root:
    python3 tools/check.py                         # db/manabi_do_content.db
    python3 tools/check.py other.db

Exits non-zero when any rule breaks, and prints a few of the offending rows so
the fault can be found without guessing. The release workflow runs it before
publishing, so a broken database cannot ship.

Each rule is a query returning the offending rows: an empty result means the
rule holds. Adding a rule is adding a line to RULES.
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import curriculum_log  # noqa: E402
from levels import JLPT  # noqa: E402
import overrides  # noqa: E402
import schema  # noqa: E402

DEFAULT_DB = "db/manabi_do_content.db"
SAMPLE = 5

RULES: list[tuple[str, str]] = [
    # Words
    ("every word has an English meaning",
     "SELECT id, word FROM vocabulary_entries WHERE meaning = ''"),
    ("every word has an English sense",
     "SELECT id, word FROM vocabulary_entries v WHERE NOT EXISTS "
     "(SELECT 1 FROM vocabulary_senses s WHERE s.vocabulary_id = v.id AND s.locale = 'en')"),
    ("no two words share a (word, reading)",
     "SELECT word, reading, count(*) FROM vocabulary_entries GROUP BY 1, 2 HAVING count(*) > 1"),
    ("every word has a JMdict id",
     "SELECT id, word FROM vocabulary_entries WHERE jmdict_id IS NULL OR jmdict_id = ''"),
    ("no two words share a JMdict id",
     "SELECT jmdict_id, count(*) FROM vocabulary_entries GROUP BY 1 HAVING count(*) > 1"),
    ("every vocabulary level is 1 to 5",
     "SELECT id, word, vocabulary_level FROM vocabulary_entries WHERE vocabulary_level NOT BETWEEN 1 AND 5"),
    ("every difficulty is 0 to 1000",
     "SELECT id, word, difficulty FROM vocabulary_entries WHERE difficulty NOT BETWEEN 0 AND 1000"),

    # Groups
    # At most, not exactly: removing a word leaves its group one short rather
    # than reshuffling every learner's groups after it. The app shows a group
    # by its group_index (manabi-do #35), so a short group shifts nothing.
    ("no group has more than 30 words",
     "SELECT vocabulary_level, group_index, count(*) FROM vocabulary_entries "
     "GROUP BY 1, 2 HAVING count(*) > 30"),
    ("groups are numbered 1 to n with no gap",
     "SELECT vocabulary_level, count(DISTINCT group_index), max(group_index) "
     "FROM vocabulary_entries GROUP BY 1 HAVING count(DISTINCT group_index) <> max(group_index) "
     "OR min(group_index) <> 1"),
    ("coverage_groups counts the words each group holds",
     "SELECT c.vocabulary_level, c.group_index, c.word_count, count(v.id) "
     "FROM coverage_groups c LEFT JOIN vocabulary_entries v "
     "ON v.vocabulary_level = c.vocabulary_level AND v.group_index = c.group_index "
     "GROUP BY 1, 2 HAVING c.word_count <> count(v.id)"),
    ("every group has a coverage row",
     "SELECT DISTINCT vocabulary_level, group_index FROM vocabulary_entries v WHERE NOT EXISTS "
     "(SELECT 1 FROM coverage_groups c WHERE c.vocabulary_level = v.vocabulary_level "
     "AND c.group_index = v.group_index)"),
    ("every sense label has a name and an abbreviation in en, fr and de",
     "WITH used AS (SELECT DISTINCT j.value AS code FROM vocabulary_senses s, "
     "json_each('[\"' || replace(s.labels, ',', '\",\"') || '\"]') j WHERE s.labels <> '') "
     "SELECT code, (SELECT group_concat(locale) FROM sense_labels l WHERE l.code = used.code) FROM used "
     "WHERE (SELECT count(*) FROM sense_labels l WHERE l.code = used.code AND l.locale IN ('en', 'fr', 'de') "
     "AND l.label <> '' AND l.short <> '') < 3"),

    # Kanji
    ("every kanji id is its code point",
     "SELECT id, character FROM kanjis WHERE id <> unicode(character)"),
    ("every kanji has an English meaning",
     "SELECT id, character FROM kanjis WHERE meaning = ''"),
    ("every kanji has a reading",
     "SELECT id, character FROM kanjis WHERE on_reading = '' AND kun_reading = ''"),
    ("every kanji has a stroke drawing",
     "SELECT id, character FROM kanjis WHERE svg IS NULL OR svg = ''"),
    ("kanji groups are numbered 1 to n in each level, with no gap",
     "SELECT jlpt_level, count(DISTINCT group_index), max(group_index) FROM kanjis GROUP BY 1 "
     "HAVING count(DISTINCT group_index) <> max(group_index) OR min(group_index) <> 1"),
    ("every kanji has a JLPT level",
     "SELECT id, character, jlpt_level FROM kanjis WHERE jlpt_level NOT IN ("
     + ", ".join(f"'{level}'" for level in JLPT) + ")"),
    ("every word-kanji link points at a word and a kanji",
     "SELECT vk.vocabulary_id, vk.kanji_id FROM vocabulary_kanji vk "
     "LEFT JOIN vocabulary_entries v ON v.id = vk.vocabulary_id "
     "LEFT JOIN kanjis k ON k.id = vk.kanji_id WHERE v.id IS NULL OR k.id IS NULL"),
    # A kanji many taught words are written with but missing from the list is a
    # gap in the source, not a choice: kanji-data's N levels lost 分, used by 63
    # words, and nothing noticed. Rare kanji (誰, 頃: up to 10 words) may stay
    # untaught.
    ("no kanji written in more than 10 taught words is left untaught",
     "WITH RECURSIVE chars(id, rest, c) AS ("
     "SELECT id, word, '' FROM vocabulary_entries "
     "UNION ALL SELECT id, substr(rest, 2), substr(rest, 1, 1) FROM chars WHERE rest <> '') "
     "SELECT c, count(DISTINCT id) FROM chars "
     "WHERE unicode(c) BETWEEN 19968 AND 40959 AND c NOT IN (SELECT character FROM kanjis) "
     "GROUP BY c HAVING count(DISTINCT id) > 10"),

    # Sentences
    ("every sentence illustrates an existing word",
     "SELECT s.id, s.japanese FROM sentences s "
     "LEFT JOIN vocabulary_entries v ON v.id = s.vocabulary_id WHERE v.id IS NULL"),
    ("every sentence has an English translation",
     "SELECT id, japanese FROM sentences s WHERE NOT EXISTS "
     "(SELECT 1 FROM sentence_translations t WHERE t.sentence_id = s.id AND t.locale = 'eng')"),
    ("every sentence has furigana",
     "SELECT id, japanese FROM sentences WHERE furigana IS NULL OR furigana = ''"),
    ("every sentence has a Tatoeba id",
     "SELECT id, japanese FROM sentences WHERE tatoeba_id IS NULL"),
    ("no word has the same Tatoeba sentence twice",
     "SELECT vocabulary_id, tatoeba_id, count(*) FROM sentences GROUP BY 1, 2 HAVING count(*) > 1"),
    ("no word has more than 3 sentences",
     "SELECT vocabulary_id, count(*) FROM sentences GROUP BY 1 HAVING count(*) > 3"),
    ("every word listed in a sentence is a taught word",
     "SELECT sw.tatoeba_id, sw.vocabulary_id FROM sentence_words sw "
     "LEFT JOIN vocabulary_entries v ON v.id = sw.vocabulary_id WHERE v.id IS NULL"),
    ("every sentence word list belongs to a sentence",
     "SELECT DISTINCT tatoeba_id FROM sentence_words "
     "WHERE tatoeba_id NOT IN (SELECT tatoeba_id FROM sentences WHERE tatoeba_id IS NOT NULL)"),
    ("no sentence lists a word twice",
     "SELECT tatoeba_id, vocabulary_id, count(*) FROM sentence_words GROUP BY 1, 2 HAVING count(*) > 1"),

    # Grammar and kana
    ("every grammar lesson exists in English",
     "SELECT path FROM grammar_lessons GROUP BY path HAVING sum(locale = 'en') = 0"),
    ("every grammar exercise belongs to a lesson",
     "SELECT e.lesson_path FROM grammar_exercises e WHERE NOT EXISTS "
     "(SELECT 1 FROM grammar_lessons l WHERE l.path = e.lesson_path)"),
    ("no kana appears twice",
     "SELECT character, count(*) FROM kanas GROUP BY 1 HAVING count(*) > 1"),

    # The shipped file carries no user data
    ("user tables are empty",
     "SELECT 'srs_cards', count(*) FROM srs_cards HAVING count(*) > 0 "
     "UNION ALL SELECT 'progress_entries', count(*) FROM progress_entries HAVING count(*) > 0 "
     "UNION ALL SELECT 'grammar_lesson_progress', count(*) FROM grammar_lesson_progress HAVING count(*) > 0 "
     "UNION ALL SELECT 'grammar_lesson_starts', count(*) FROM grammar_lesson_starts HAVING count(*) > 0 "
     "UNION ALL SELECT 'grammar_chapter_unlocks', count(*) FROM grammar_chapter_unlocks HAVING count(*) > 0"),
]


def _columns(db: sqlite3.Connection) -> dict[str, list[tuple[str, str, int, int]]]:
    """Each table's columns as (name, type, not null, primary key position)."""
    tables = [r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )]
    return {
        t: [(c[1], c[2], c[3], c[5]) for c in db.execute(f'PRAGMA table_info("{t}")')]
        for t in sorted(tables)
    }


def schema_faults(db: sqlite3.Connection) -> list[str]:
    """Where the database's tables differ from `schema/content.drift`."""
    expected_db = sqlite3.connect(":memory:")
    schema.create_tables(expected_db)
    expected, actual = _columns(expected_db), _columns(db)
    faults: list[str] = []
    for table in sorted(expected.keys() | actual.keys()):
        if table not in actual:
            faults.append(f"table {table} is missing")
        elif table not in expected:
            faults.append(f"table {table} is not in the schema")
        elif expected[table] != actual[table]:
            before = len(faults)
            want = {c[0]: c for c in expected[table]}
            have = {c[0]: c for c in actual[table]}
            for name in sorted(want.keys() - have.keys()):
                faults.append(f"{table}.{name} is missing")
            for name in sorted(have.keys() - want.keys()):
                faults.append(f"{table}.{name} is not in the schema")
            for name in sorted(want.keys() & have.keys()):
                if want[name] != have[name]:
                    faults.append(f"{table}.{name} is {have[name][1:]}, the schema says {want[name][1:]}")
            if len(faults) == before and [c[0] for c in expected[table]] != [c[0] for c in actual[table]]:
                faults.append(f"table {table} has its columns in another order")
    db_version = db.execute("PRAGMA user_version").fetchone()[0]
    if db_version != schema.version():
        faults.append(f"user_version is {db_version}, schema/version.txt says {schema.version()}")
    return faults


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB
    if not Path(path).exists():
        sys.exit(f"check: {path} does not exist")
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)

    failed = 0
    faults = schema_faults(db)
    print(f"{'FAIL' if faults else 'ok  '}  the tables match the schema")
    for fault in faults:
        print(f"        {fault}")
    failed += bool(faults)

    for name, query in RULES:
        rows = db.execute(query).fetchall()
        print(f"{'FAIL' if rows else 'ok  '}  {name}")
        if rows:
            failed += 1
            for row in rows[:SAMPLE]:
                print(f"        {row}")
            if len(rows) > SAMPLE:
                print(f"        … and {len(rows) - SAMPLE} more")

    faults = overrides.mismatches(db)
    print(f"{'FAIL' if faults else 'ok  '}  every override in content/overrides/ holds")
    for fault in faults[:SAMPLE]:
        print(f"        {fault}")
    failed += bool(faults)

    faults = curriculum_log.faults(db)
    print(f"{'FAIL' if faults else 'ok  '}  every change in content/curriculum_log.jsonl holds")
    for fault in faults[:SAMPLE]:
        print(f"        {fault}")
    failed += bool(faults)

    total = len(RULES) + 3
    print(f"\n{total - failed} of {total} rules hold in {path}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
