# Philosophy

How the content is owned, how it changes, and how the pipeline is held to
that. Written 2026-11-23. This is the direction; "Status" at the end says what
exists today.

## The database is the source of truth

`manabi_do_content.db` is committed and versioned. It is not rebuilt from
scratch: scripts change it in place, and it can be opened and edited directly.

- The **schema is fixed**, owned by the app (it also defines the learners'
  tables and their migrations) and copied here. Sources are imported into it; they
  never decide its shape.
- The **sync** pulls changes from the sources and writes them into the
  database, following the ownership rules below.
- Pull requests review the **scripts and overrides**, not the data. The
  database rides along as a binary; a readable diff is available locally
  (`git diff` through `sqlite3`) and from the diff report.

Binary rather than text, on purpose: the problem to solve is seeing and
editing the data, and a database opens in a browser or an SQLite editor. Text
files would only win at reviewing data in pull requests, which is not wanted.

## Three kinds of content

Every value in the database belongs to exactly one of these.

| Kind | What | Owner | Changes when |
| --- | --- | --- | --- |
| **Facts** | What a dictionary or corpus says: meanings, readings, translations, kanji data, sentences, stroke drawings | The sources | The sync runs |
| **Curriculum** | Our teaching choices: which words, their level, their group, their order, which sentences illustrate a word | Us | We edit it |
| **Authored** | Grammar lessons and exercises, kana | Us | We edit their files |

The question to ask about any value: *if a source changed tomorrow, should this
change with it?* Yes means fact. No means curriculum.

## Facts: written by the sync

- Facts come from the sources, never from hand edits. JMdict and Tatoeba fix
  errors continuously, and 12,000 words in seven languages is not something
  one person can maintain.
- Every source is pinned to a version and a checksum. Upgrading one is a
  deliberate one-line change, followed by a sync and a look at the diff
  report.
- The sync overwrites fact columns, so a hand edit to a fact is lost. A source
  wrong for **one** value gets an override; wrong for **a class** of values, a
  rule fix in the sync.

## Curriculum: edited directly

- The rules (roster, difficulty, levels, groups) produced the current
  curriculum once. From now on it is ours, and the sync never writes it.
- A curriculum fix is one command: `tools/curriculum.py move <jmdict_id>
  --level 4` puts テレビ in another level. `add` and `remove` work the same
  way, and the result is checked like a sync.
- The sync *proposes* curriculum changes and applies none: new candidate words,
  words whose score would put them in another level, words gone from JMdict.
  We accept or reject each one: the sync prints each proposal as the
  `tools/curriculum.py` command that accepts it.
- Reason: a learner's group should not reshuffle because a dictionary changed.
  Review history follows a word by its id; the place it is taught in should be
  as stable.

## Authored: files, loaded into the database

- Grammar and kana stay in `content/` as JSON, edited by hand and reviewed in
  pull requests like code. A load step writes them into their tables.

## Overrides

Corrections to facts, as data files, not scripts.

- Small committed files, one per table, keyed on stable ids (`jmdict_id`,
  kanji code point, Tatoeba sentence id). Each entry holds only the fields to
  replace, and a short reason.
- Re-applied after every sync, so they survive source upgrades.
- The sync fails when an override's key no longer exists, so a stale
  correction cannot silently stop applying.
- If a file grows past a page, a rule is wrong. Fix the rule.

## The pipeline

- **Python, plain scripts.** No orchestration framework.
- **Steps with one job each:** fetch (pinned sources → `data/`), sync (facts
  → the database, then overrides), load (authored files → the database),
  propose (curriculum suggestions), check.
- **Checks after every change.** Rules that must hold, failing loudly when one
  breaks: every word has an English meaning, every curriculum word exists in
  its source, no duplicate `(word, reading)`, no group over 30 words,
  every override applies.
- **A diff report** between two versions of the database: words added, removed
  or moved, meanings changed, sentences gained or lost.
- **Browsable.** One command opens the content back office (`tools/office.sh`),
  so a question about the data is answered by looking, not by reading code,
  and a change is a button that runs the same scripts. Datasette stays for
  raw SQL.
- **Release tools stay apart.** Schema check, attribution and release notes do
  not change the data.

## Stable keys

Anything an override, a curriculum entry or the app's user data points at
needs an id that survives a sync. Row ids do not.

| Thing | Key |
| --- | --- |
| Kanji | Unicode code point |
| Word | JMdict `ent_seq` (`jmdict_id`) |
| Sentence | Tatoeba sentence id |
| Grammar lesson | Lesson path |

## Do not

- Edit a fact in the database by hand: the next sync overwrites it. Use an
  override.
- Write a script to fix one value: use an override.
- Write a rule that exists to catch one case: use an override.
- Let the sync change the curriculum: it proposes, we decide.
- Let a source decide the schema.

## Size

The shipped database is 35 MB. GitHub warns at 50 MB per file and refuses at
100 MB; move it to Git LFS before it nears 50.

## Status

| Piece | Today |
| --- | --- |
| Database committed and versioned | Yes: `db/manabi_do_content.db`, published as is |
| Schema | The app owns `schema.drift` by design; `tools/take_schema.sh` takes a change, CI checks the copy |
| Sources pinned | Yes: `sources.lock`, verified by `pipeline/fetch.py` |
| Sync writes into the database | Yes: kanji, vocabulary and sentences sync in place; kana and grammar load in place (`pipeline/generate.py`) |
| Curriculum owned | Yes: kanji and words, their levels and groups; the syncs only propose. Both change through `tools/curriculum.py` (or the office), logged in `content/curriculum_log.jsonl`. |
| Overrides | Yes: `content/overrides/`, applied by each sync, held by `tools/check.py` |
| Checks | Yes: `tools/check.py`, run by the release |
| Diff report | Yes: `tools/diff.py`, also in release notes |
| Browsable | Yes: the back office (`tools/office.sh`), and Datasette (`tools/browse.sh`) for SQL |
| Stable keys | Yes: kanji, words, sentences (`tatoeba_id`, schema 30) and lessons |

The generated JSON that used to sit in `content/` (kanji, `vocabulary.json`,
`senses.json`, `coverage.json`) is gone: the database holds it.
