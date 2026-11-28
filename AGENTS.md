# AGENTS.md — manabi-content

Builds and ships the content database of the Manabi Do app
(`db/manabi_do_content.db`): kana, kanji, vocabulary, example sentences and
grammar. The app pins a release of it. Read `README.md` first, then
`docs/01_philosophy.md` (facts versus curriculum) and `docs/02_data_model.md`.

## Changing content

Never edit `db/` directly, by SQL or otherwise: the next sync would undo it,
and nothing would check it. Every change goes through a script that works on a
copy of `db/` and swaps it in only when `tools/check.py` passes.

| To change | Edit or run | Then |
| --- | --- | --- |
| A wrong fact (meaning, reading, senses and their labels, furigana, a translation) | `tools/correct.py set FILE` | applied and checked by the same command |
| Which words are taught, their level | `tools/curriculum.py add / remove / move --reason "…"` | checked and logged by the same command |
| Which kanji are taught, their JLPT level | `tools/curriculum.py add-kanji / remove-kanji / move-kanji --reason "…"` | checked and logged by the same command |
| Take a curriculum change back | `tools/curriculum.py log`, then `undo ID` | logged as a change of its own |
| What the syncs propose | `tools/curriculum.py proposals`, then `accept KEY…` or `reject KEY… --reason` | |
| Sense label texts (en, fr, de) | `content/sense_labels.json` | `pipeline/load_authored.py` |
| Kana and grammar | `content/` | `pipeline/load_authored.py` |
| A source version | `pipeline/fetch.py --check`, then `--upgrade NAME` | the syncs that read it (README, Run it) |
| Stop using a source, keeping its data | `tools/pause_source.py pause NAME --reason "…"` | the syncs that read it, then commit `content/sources.json` |

A fact wrong across many rows is a rule to fix in the pipeline, not hundreds
of corrections (`docs/01_philosophy.md`).

### Batch corrections

1. `tools/correct.py show KIND KEY` prints a row's values in an override's own
   shape. Start from it rather than writing senses from memory.
2. Write one entry per line in a `.jsonl` file outside the repo: the override
   (`pipeline/overrides.py` describes the fields) plus `"kind"`, and a
   `"reason"` that says why the source is wrong, not what changed.
3. `tools/correct.py set FILE`. The whole batch is refused, and the files put
   back, if one entry is invalid or the result breaks a rule. Fix and rerun.
4. `tools/diff.py` says in words what changed. Read it before committing.

Label codes must exist in `content/sense_labels.json`; add a new one there,
with its abbreviation and name in en, fr and de, before using it.

## Checking

- `tools/check.py`: the rules the database must hold. Must pass.
- `tools/diff.py`: what changed since the last commit.
- `python3 -m pyflakes pipeline tools office`: CI's lint.
- The back office (`tools/office.sh`, http://127.0.0.1:8002) shows the same
  data and changes page by page; it calls these same scripts.

## Git and releases

- Commit messages are one line, a Conventional Commit header of at most 100
  characters (`feat(pipeline): …`, `fix(content): …`); commitlint rejects
  anything else.
- `db/` is committed: a content change is a commit of `db/` with the files
  that caused it (`content/`, `sources.lock`).
- The schema belongs to manabi-do (`schema/content.drift` is a copy, taken with
  `tools/take_schema.sh` from an app branch that drafts the change, unmerged).
- Release order for a schema change: merge here, tag `v<schema>.0`, pin the tag
  in manabi-do's `manabi_do/content.lock` on that app branch, then merge the
  app. This repo never checks the app; the app checks the release it pins.
- Docs are written in English.
