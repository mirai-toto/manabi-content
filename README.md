# Manabi content

The sources, the pipeline and the content for the **Manabi Do** app. This repo
builds `manabi_do_content.db`. The app downloads that file and ships it as an
asset.

The app repo holds no Python and downloads no sources. This repo holds no
Dart and no UI.

## What is here

| Path | Holds |
| --- | --- |
| `pipeline/` | The Python that downloads, joins and builds |
| `content/` | Authored content: grammar lessons and kana; overrides; curriculum decisions |
| `schema/` | A copy of the app's database schema, and the version it matches |
| `data/` | Raw downloads. Git ignores this. The pipeline re-fetches on demand |
| `db/` | The versioned database, the source of truth (see `docs/01_philosophy.md`) |
| `dist/` | Where the release workflow stages the published file. Git ignores this |
| `office/` | The content back office, a local web page over the pipeline |
| `tools/` | Setup, browsing, diffing, curriculum edits and corrections |

## Run it

```bash
pip install -r requirements.txt
python3 pipeline/generate.py                 # every step below, in order
python3 pipeline/generate.py --no-sentences  # skip the sentence sync (~5 min)
```

Every step writes straight into `db/manabi_do_content.db`, on a copy that
`tools/check.py` must pass before it replaces the file. Each can run alone:

| Step | Writes |
| --- | --- |
| `sync_kanji.py` | kanji facts from KANJIDIC2 and KanjiVG |
| `sync_vocabulary.py` | word facts from JMdict and BCCWJ |
| `sync_sentences.py` | example sentences from Tatoeba |
| `load_authored.py` | kana, grammar and sense labels from `content/` |

Facts are updated: kanji meanings, readings, grade, frequency and drawings;
word spelling, meanings, senses, frequency band and difficulty; sentence text,
translations and furigana. The curriculum is ours and never changes on its
own: which kanji and words exist, kanji JLPT levels, word levels and groups,
and which sentences illustrate a word. When a source or the vocabulary rules
disagree, the sync prints a proposal instead. A word short of three sentences
gets new ones; a sentence Tatoeba drops is removed and listed.

## Sources are pinned

`sources.lock` records the version, URL and checksum of every source file in
`data/`. `pipeline/fetch.py` downloads what is missing and verifies everything
against it, so a source cannot change underneath a build: a mismatch stops the
pipeline with an error.

```bash
python3 pipeline/fetch.py                     # fetch what is missing, verify all
python3 pipeline/fetch.py --upgrade           # take the latest of every source
python3 pipeline/fetch.py --upgrade tatoeba   # or just one
python3 pipeline/fetch.py --check             # which sources have something newer, changing nothing
```

Taking a newer source is always an upgrade, reviewed as a diff of
`sources.lock`. Raw JMdict, KANJIDIC2 and Tatoeba serve only their latest file,
so once they publish a new one, a fresh clone cannot download the locked file
and has to upgrade. That is accepted: the committed database holds what they
gave us.

A source can also be paused, the kill switch for one we stop using:

```bash
python3 tools/pause_source.py pause bccwj --reason "…"   # stop reading it, keep what it gave
python3 tools/pause_source.py resume bccwj
```

The switch is `content/sources.json`, committed with the data, and the office's
Sources page flips it too. A paused source is never downloaded or read, and
nothing it already gave the database is deleted. Only a source whose sync knows
how to carry on without it can be paused: today BCCWJ, whose words then keep
their difficulty and group shares (`PAUSABLE` in `pipeline/sources.py`).

## The back office

```bash
tools/office.sh    # http://127.0.0.1:8002
```

One local page to see and change the content, without typing the commands
below. Every button runs the same scripts, so it follows the same rules: a
change goes through `tools/check.py` before it reaches `db/`, and facts change
only through overrides.

| Page | What it does |
| --- | --- |
| Overview | Row counts, schema version, pinned sources, every check, uncommitted files |
| Tables | The schema as a map: tables grouped by domain, their columns, and the links between them |
| Browse | The content as the app shows it: kana, kanji by JLPT level, words by level and group, grammar lessons rendered; a page per word, kanji and sentence; and the raw tables, with search, filter and sort |
| Curriculum | The sync's proposals: accept (runs `tools/curriculum.py`) or reject with a reason; add, move or remove a word; the groups of each level |
| Corrections | Every override, and the sense labels with their texts in en, fr and de. A correction is made on the word, kanji or sentence page itself: Edit turns its facts into fields, and saving writes the override and applies it in seconds |
| Sources | Check each source for a newer version; upgrade and sync, or sync only, as a background job with a live log |
| Versions | What changed since the last commit; commit (message checked like CI's commitlint) or revert it; the releases |

Local only: it listens on 127.0.0.1 and refuses requests that do not come from
its own pages. One job runs at a time. Pushing, pull requests and releases
stay on GitHub.

## See the data

```bash
tools/setup.sh     # once per clone: Python env, readable database diffs
tools/browse.sh    # db/manabi_do_content.db in the browser, http://127.0.0.1:8001
tools/check.py     # the rules the database must hold; fails when one breaks
tools/diff.py      # what changed since the last commit, in words: words moved, meanings, sentences…
tools/curriculum.py add|remove|move <jmdict_id>… --reason "…"   # change which words are taught, and where
tools/curriculum.py log | undo <id>                 # the curriculum changes, and taking one back
tools/curriculum.py proposals [--json]              # what the syncs propose, each with its key
tools/correct.py show|list|set|delete               # correct facts, one or a batch (below)
```

The syncs print their curriculum proposals as `tools/curriculum.py` commands;
run a line to accept it, or `tools/curriculum.py accept KEY…` and
`reject KEY… --reason "…"`. A rejected proposal is recorded with its reason in
`content/curriculum_decisions.json`, and the sync stops proposing it. Every
change itself, with its reason, is a line in `content/curriculum_log.jsonl`
(the office's Curriculum → History), which `tools/check.py` holds `db/` to and
`undo` reverses. A
removal leaves its group short rather than reshuffling the groups after it.

`tools/diff.py other.db` compares a file with `db/`;
`tools/diff.py old.db new.db` compares any two. Release notes include it against
the previous release. For the raw rows, `git diff` shows a database change as
SQL through `sqlite3 .dump`; GitHub still shows it as a binary file.

`db/manabi_do_content.db` started as release v29.0, committed as is.

## Fix one wrong value

When a source is wrong for one value (a misleading gloss, a misread kanji in
a sentence's furigana), add an override in `content/overrides/`, not a script
and not a hand edit, which the next sync would undo:

```json
[
  {"tatoeba_id": 2456853, "furigana": "トムとの{間|あいだ}に{何|なに}かあったの？",
   "reason": "The analyser reads 間 as ま; 〜との間 is あいだ"}
]
```

| File | Key | Fields |
| --- | --- | --- |
| `kanji.json` | `character` | `meaning`, `on_reading`, `kun_reading`, `translations` (language → text) |
| `vocabulary.json` | `jmdict_id` | `word`, `reading`, `meaning`, `part_of_speech`, `senses` (language → list of senses: the glosses, or `{glosses, labels, note}`) |
| `sentences.json` | `tatoeba_id` | `furigana`, `translations` (language → text) |

Then run `pipeline/apply_overrides.py`, which applies all three files in
seconds, or the sync that owns the table. A sync applies the file after writing the
facts and fails, leaving `db/` unchanged, when a key is gone, a field is not
allowed, a `reason` is missing or a furigana no longer spells its sentence. It
says when the source has caught up and an override can go. `tools/check.py`
fails when the database does not hold an override.

`tools/correct.py` does the same from the command line, one entry or a batch:
`show` prints a row's values in an override's own shape, `set` takes JSON
Lines entries (each an override plus its `"kind"`), checks them all before
writing, applies them, and puts every file back if one entry or the applied
result fails. `delete` removes corrections and runs the owning sync.

When the same mistake shows up in many rows, fix the rule instead.

## The schema is shared, and only the app checks it

The app owns `schema.drift`, because drift generates its Dart code from that
file, the same file defines the learners' own tables, and the app holds the
migrations that upgrade them. This repo keeps a copy so the pipeline can
create the tables on its own, and `tools/check.py` holds `db/` to that copy and
to `schema/version.txt`.

The dependency runs one way: the app pins a release of this database, so the
app checks that the release it pins fits (manabi-do's
`content_asset_schema_test.dart`). This repo never looks at the app's state.

A schema change, in order:

1. Draft it on an app branch: `schema.drift`, the migration, the code. Do not
   merge it yet.
2. Here, with that branch checked out beside this repo:

   ```bash
   tools/take_schema.sh   # copy schema.drift and its version, migrate db/, check
   ```

   It copies the app's `schema.drift` over `schema/content.drift`, writes its
   `schemaVersion` to `schema/version.txt`, and rebuilds `db/` on the new
   schema keeping every shared column (`pipeline/migrate.py`). Run the sync
   that fills any new column, then merge and tag `v<schema>.0`.
3. On the app branch, pin the tag in `manabi_do/content.lock`. Its CI checks
   the release fits; merge it.

`python3 pipeline/check_schema.py --app ../manabi-do` compares this copy with
an app checkout by hand while a change is drafted.

A new column starts empty; the sync that owns it fills it.

## Sources and credits

`ATTRIBUTION.md` lists every source, what it supplies, its licence, and whether
the app names it. **That file is generated.** Edit `pipeline/sources.py` and run:

```bash
python3 pipeline/gen_attribution.py          # write it
python3 pipeline/gen_attribution.py --check  # fail when it is stale
```

A download that is not declared in `pipeline/sources.py` fails. This exists
because the app once shipped six sources and credited four, and nothing
recorded where any value came from.

All eight sources are credited in the app. `gen_attribution.py --check` is
what keeps that true.

## Licence

Two licences, because the repo holds code and data:

| What | Licence |
| --- | --- |
| Code: `pipeline/`, `tools/`, `office/`, `schema/` | MIT (`LICENSE`) |
| Data: `db/manabi_do_content.db`, `content/` | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |

The database is built from JMdict and KANJIDIC2 (CC BY-SA 4.0), KanjiVG
(CC BY-SA 3.0) and Tatoeba (CC BY 2.0), so it carries their share-alike terms:
reuse it with credit to them (`ATTRIBUTION.md`) and under the same licence.
`content/` is ours (grammar lessons, kana, sense label texts, corrections), and
shares that licence so the database stays under one.

The BCCWJ word list is not in this repository and may not be redistributed
(NINJAL's terms, in `pipeline/sources.py`); only figures derived from it reach
the database.

## What the data measures

Every word carries a vocabulary level, 1 to 5, and a study group of thirty.
Both are cut on the frequency order of the BCCWJ corpus, so a level is a share
of running Japanese rather than a share of this word list. The 12,000 words
reach **76.2%** of everything written, and the first 750 reach 51.2%.

Levels used to come from one downloaded JSON file that filed こんにちは under N1
and disagreed with itself. Nothing measured anything. That file was retired at
schema 24; the faults it caused — words lost on import, words holding two
levels at once — went with it.

## Sentences have no difficulty of their own

By design, and it is worth saying because it looks like an omission. A sentence
is reached through the word it illustrates, and in the cloze exercise that word
is the blank. The learner is asked to recognise what is missing, not to read the
rest, so the sentence's own vocabulary does not set the difficulty — the missing
word does, and that word carries a measured level already.

Scoring a sentence by its hardest word would throw away good exercises for a
word the learner is ready for. The surrounding text stays readable regardless:
every sentence ships with furigana over each kanji and a translation a tap away.

## Known limits

Accepted, measured, and not planned to change. Faults to fix are
[GitHub issues](https://github.com/mirai-toto/manabi-content/issues).

- **Only English is guaranteed.** A sentence is imported if it has an English
  translation, and the others come along when Tatoeba has them: French reaches
  42.6% of imported sentences, German 51.7%, Russian 33.0%, Spanish 36.3%,
  Italian 9.2% and Portuguese 7.2%. A reader whose language is missing for a
  given sentence is shown the English. Examples are ranked by how many
  languages they carry for this reason, so the gap is as small as the corpus
  allows rather than as small as the shortest match allowed.
- **8,086 of the 22,595 candidate words never match the corpus.** Mostly
  phrases UniDic splits into pieces — お願いします — and compounds counted in
  parts, like お菓子 as お plus 菓子. They keep their place on JMdict's evidence
  and carry no measurable share, which is why the app says "at least" when it
  adds coverage up. 88 of the 401 study groups, holding 2,640 words, have no
  measurable share for this reason.

## Protecting main

`.github/repository-rulesets/main-ruleset.json` seals `main`: no deletion, no
force push, changes through pull requests only, the CI jobs below must pass,
and no one can bypass it.
Release tags are not branches, so the release workflow is unaffected.

GitHub only enforces rulesets on a private repository with a paid plan, so it
is not applied yet. Apply it once the repository is public:

```bash
gh api -X POST repos/mirai-toto/manabi-content/rulesets \
  --input .github/repository-rulesets/main-ruleset.json
```

`.github/workflows/ci.yml` runs on every pull request, in under a minute:

| Job | Checks |
| --- | --- |
| Content checks | `tools/check.py` on `db/` (rules, and the tables against `schema/content.drift`), `gen_attribution.py --check` |
| Python lint | `pyflakes` on `pipeline/`, `tools/` and `office/` |
| Commit messages | commitlint with `@commitlint/config-conventional`, as in manabi-do (headers up to 100 characters) |

No sync runs in CI: it checks what was committed, which is what ships. Nothing
here depends on manabi-do's state; during a schema change this repo merges and
tags first, and the app pins the tag.

## Releasing a database

Tag `v<schema>.<revision>` and push the tag. The workflow publishes the
committed `db/manabi_do_content.db` as is, with a checksum and notes. It builds
nothing, so what ships is exactly what was committed.

```bash
git tag v27.1 && git push origin v27.1
```

**Cut a release when:**

1. **The schema changed.** The app must ship a matching update.
2. **The content changed and users should get it.** New revision.

**Do not cut a release for anything else.** Sync as often as you want while
you tune a score; nothing ships until it is committed to `db/` and tagged.

The workflow refuses a tag whose schema number does not match
`schema/version.txt` or the database's own `user_version`, a stale
`ATTRIBUTION.md`, a database that fails `tools/check.py`, and a database with
a table emptied.

The app pins one tag and one checksum in `manabi_do/content.lock` and fetches
the asset with `scripts/content/fetch_content.sh`.

### Secrets

GitHub shows a secret's name only, so what each one is for is written here.

| Secret | Where | For |
| --- | --- | --- |
| `RELEASE_PAT` | repository | Publishes the content database releases. Token `manabi-content-release-pat`. |

The app reads these releases with its own token, `CONTENT_PAT` in manabi-do
(its `.github/RELEASE_WORKFLOW.md`).
