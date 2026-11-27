#!/usr/bin/env python3
"""Write the vocabulary facts from the pinned sources into the committed database.

Run from the repo root, after pipeline/sync_kanji.py (the difficulty reads the
kanji grades):
    python3 pipeline/sync_vocabulary.py

Follows the ownership rules in docs/01_philosophy.md:

- **Facts are updated**, per word found by its `jmdict_id`: spelling, meaning,
  part of speech, frequency band and senses from JMdict; difficulty from the
  band, the BCCWJ rank and the kanji grades; the kanji links; and each
  group's share of the corpus.
- **The curriculum is left alone**: which words exist, their level and their
  group are ours. The rules in pipeline/vocabulary_rules.py chose them once;
  when the rules disagree now, the difference is printed as a proposal and
  nothing changes.

The database is changed on a copy, checked with tools/check.py, and only then
swapped in, so a sync that breaks a rule leaves db/ untouched.
"""

import sqlite3

import overrides
import proposals
import sources
import vocabulary_rules
from committed_db import Report, sync_on_copy
from proposals import Proposal


def link_kanji(db: sqlite3.Connection, vocabulary_id: int, word: str, kanji: set[int]) -> None:
    """One row per distinct taught kanji in `word`, at its first position."""
    links: dict[int, int] = {}
    for position, ch in enumerate(word):
        if ord(ch) in kanji and ord(ch) not in links:
            links[ord(ch)] = position
    db.execute("DELETE FROM vocabulary_kanji WHERE vocabulary_id = ?", (vocabulary_id,))
    db.executemany(
        "INSERT INTO vocabulary_kanji (vocabulary_id, kanji_id, position) VALUES (?, ?, ?)",
        [(vocabulary_id, code, position) for code, position in links.items()],
    )


def write_facts(db: sqlite3.Connection, vocabulary_id: int, entry: dict, taught: set[int],
                keep_score: bool = False) -> None:
    """Write one candidate's facts onto its row: the entry's fact columns, its
    senses and its kanji links. Level and group are not touched, nor, with
    `keep_score` (BCCWJ paused), the difficulty it was scored with."""
    db.execute(
        "UPDATE vocabulary_entries SET word = ?, reading = ?, meaning = ?, part_of_speech = ?, "
        "freq_band = ? WHERE id = ?",
        (entry["word"], entry["reading"], entry["meanings"].get("en", ""), entry["pos"],
         entry["freqBand"], vocabulary_id),
    )
    if not keep_score:
        db.execute("UPDATE vocabulary_entries SET difficulty = ?, difficulty_source = ? WHERE id = ?",
                   (entry["difficulty"], entry["difficultySource"], vocabulary_id))
    db.execute("DELETE FROM vocabulary_senses WHERE vocabulary_id = ?", (vocabulary_id,))
    db.executemany(
        "INSERT INTO vocabulary_senses (vocabulary_id, locale, position, glosses, note, labels) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (vocabulary_id, s["locale"], s["position"], s["glosses"], s["note"], s["labels"])
            for s in entry["senses"]
        ],
    )
    link_kanji(db, vocabulary_id, entry["word"], taught)


def apply_overrides(
    db: sqlite3.Connection, taught: set[int], keys: set[str] | None = None, after_sync: bool = True
) -> list[str]:
    """Apply content/overrides/vocabulary.json, then relink the kanji of any
    word whose spelling it changed."""
    notes: list[str] = overrides.apply(db, "vocabulary", keys, after_sync)
    for entry in overrides.load("vocabulary"):
        if "word" in entry and (keys is None or str(entry["jmdict_id"]) in keys):
            for (vocabulary_id,) in db.execute(
                "SELECT id FROM vocabulary_entries WHERE jmdict_id = ?", (str(entry["jmdict_id"]),)
            ).fetchall():
                link_kanji(db, vocabulary_id, entry["word"], taught)
    return notes


def update_coverage(db: sqlite3.Connection, by_id: dict[str, dict]) -> None:
    """Rewrite each group's word count and share of the corpus.

    The share is summed in the rules' frequency order, ranked words before
    unranked ones, the order the groups were first cut in, so an unchanged
    group gets the very same float. While BCCWJ is paused there is no share to
    sum: a group keeps the one it has, and a new group gets 0, which is what
    the app already reads as "not measured".
    """
    if any(c["corpusShare"] is None for c in by_id.values()):
        kept: dict[tuple[int, int], float] = {
            (level, group): share
            for level, group, share in db.execute("SELECT vocabulary_level, group_index, corpus_share FROM coverage_groups")
        }
        sizes = db.execute("SELECT vocabulary_level, group_index, count(*) FROM vocabulary_entries GROUP BY 1, 2").fetchall()
        db.execute("DELETE FROM coverage_groups")
        db.executemany(
            "INSERT INTO coverage_groups (vocabulary_level, group_index, word_count, corpus_share) VALUES (?, ?, ?, ?)",
            [(level, group, count, kept.get((level, group), 0.0)) for level, group, count in sizes],
        )
        return

    groups: dict[tuple[int, int], list[dict]] = {}
    counts: dict[tuple[int, int], int] = {}
    for jmdict_id, level, group in db.execute(
        "SELECT jmdict_id, vocabulary_level, group_index FROM vocabulary_entries"
    ):
        counts[(level, group)] = counts.get((level, group), 0) + 1
        if jmdict_id in by_id:
            groups.setdefault((level, group), []).append(by_id[jmdict_id])

    db.execute("DELETE FROM coverage_groups")
    rows: list[tuple[int, int, int, float]] = []
    for key in sorted(counts):
        words = sorted(
            groups.get(key, []),
            key=lambda c: (not vocabulary_rules.has_position(c), vocabulary_rules.study_order(c)),
        )
        rows.append((*key, counts[key], sum(c["corpusShare"] for c in words)))
    db.executemany(
        "INSERT INTO coverage_groups (vocabulary_level, group_index, word_count, corpus_share) VALUES (?, ?, ?, ?)",
        rows,
    )


def propose(rows: list[tuple[int, str, str, int]], candidates: list[dict]) -> list[Proposal]:
    """Where the rules disagree with our curriculum: words they would add or
    leave out, and words they would put in another level."""
    rule_levels: dict[str, int] = vocabulary_rules.rule_levels(candidates)
    by_id: dict[str, dict] = {c["jmdictId"]: c for c in candidates}
    ours: dict[str, tuple[str, int]] = {jmdict_id: (word, level) for _, jmdict_id, word, level in rows}

    def meaning(jmdict_id: str) -> str:
        return by_id[jmdict_id]["meanings"].get("en", "")[:160] if jmdict_id in by_id else ""

    found: list[Proposal] = []
    for jmdict_id, (word, level) in ours.items():
        if jmdict_id not in by_id:
            found.append(Proposal("remove", jmdict_id, word, "no longer a common JMdict entry", current_level=level))
        elif jmdict_id not in rule_levels:
            found.append(Proposal("remove", jmdict_id, word, "the rules would leave it out",
                                  current_level=level, meaning=meaning(jmdict_id)))
        elif rule_levels[jmdict_id] != level:
            found.append(Proposal("move", jmdict_id, word, f"level {level} now", rule_levels[jmdict_id],
                                  level, meaning(jmdict_id)))
    for jmdict_id, level in rule_levels.items():
        if jmdict_id not in ours:
            found.append(Proposal("add", jmdict_id, by_id[jmdict_id]["word"], f"level {level}", level,
                                  meaning=meaning(jmdict_id)))
    return found


def sync(db: sqlite3.Connection) -> Report:
    """Update the facts of every word in `db`."""
    kanji: dict[int, int | None] = vocabulary_rules.kanji_grades(db)
    rows: list[tuple[int, str, str, int]] = db.execute(
        "SELECT id, jmdict_id, word, vocabulary_level FROM vocabulary_entries ORDER BY id"
    ).fetchall()
    candidates: list[dict] = vocabulary_rules.read_candidates(
        kanji, {jmdict_id: word for _, jmdict_id, word, _ in rows}
    )
    by_id: dict[str, dict] = {c["jmdictId"]: c for c in candidates}
    keep_score: bool = sources.is_paused("bccwj")
    taught: set[int] = set(kanji)
    warnings: list[str] = []
    for vocabulary_id, jmdict_id, word, _ in rows:
        entry = by_id.get(jmdict_id)
        if entry is None:
            warnings.append(f"{word} ({jmdict_id}): not a common JMdict entry any more, facts kept as they were")
            continue
        write_facts(db, vocabulary_id, entry, taught, keep_score)

    notes: list[str] = apply_overrides(db, taught)
    update_coverage(db, by_id)

    rejected = proposals.rejections()
    found = propose(rows, candidates)
    if keep_score:
        # Without BCCWJ the rules cut on JMdict's bands alone, which disagree
        # with a curriculum cut on BCCWJ almost everywhere (9,247 proposals):
        # only an entry JMdict dropped is still worth proposing.
        found = [p for p in found if p.reason == "no longer a common JMdict entry"]
    shown = [p for p in found if p.key not in rejected]
    proposals.save("vocabulary", found)
    if len(shown) < len(found):
        notes.append(f"{len(found) - len(shown)} proposals hidden: rejected in {proposals.DECISIONS_PATH}")
    return Report(f"Vocabulary: facts updated for {len(rows) - len(warnings):,} of {len(rows):,}",
                  warnings, [str(p) for p in shown], notes)


def main() -> None:
    sync_on_copy("sync_vocabulary", sync)


if __name__ == "__main__":
    main()
