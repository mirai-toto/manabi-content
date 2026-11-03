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
| `content/` | Authored content: grammar lessons and kana, plus the generated `vocabulary.json`, `senses.json`, `coverage.json` and kanji JSON |
| `schema/` | A copy of the app's database schema, and the version it matches |
| `data/` | Raw downloads. Git ignores this. The pipeline re-fetches on demand |
| `dist/` | The built database. Git ignores this. It ships as a Release asset |

## Run it

```bash
pip install -r requirements.txt
python3 pipeline/generate.py --sync          # download sources, rebuild everything
python3 pipeline/generate.py --no-sentences  # faster, skips the 20k sentence import
```

`generate.py` runs the four steps in order: `sync_content.py` re-seeds the JSON
from the online sources, `gen_translations.py` refreshes the other languages,
`download_kanjivg.py` fetches missing stroke drawings, and
`build_content_db.py` writes the database.

## The schema is shared, so check it

The app owns `schema.drift`, because drift generates its Dart code from that
file. This repo keeps a copy so the pipeline can create the tables on its own.
Two copies can disagree, so check them before a release:

```bash
python3 pipeline/check_schema.py --app ../manabi-do
```

It compares the file and the version number, and it fails when either differs.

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

## What the data measures

Every word carries a vocabulary level, 1 to 5, and a study group of thirty.
Both are cut on the frequency order of the BCCWJ corpus, so a level is a share
of running Japanese rather than a share of this word list. The 12,000 words
reach **76.2%** of everything written, and the first 750 reach 51.2%.

Levels used to come from one downloaded JSON file that filed こんにちは under N1
and disagreed with itself. Nothing measured anything. That file was retired at
schema 24; the faults it caused — words lost on import, words holding two
levels at once — went with it.

## Known faults in the current data

These are measured, not guessed.

- **Sentences are matched by substring.** The pipeline pairs a word with a
  sentence using `if word in text`, so 反対投票多数。is stored seven times and
  4,831 of the 29,176 rows are duplicates. The same rule caps most words at a
  handful of examples and finds none at all for an inflected form. A tokeniser
  retires both problems.
- **8,086 of the 22,595 candidate words never match the corpus.** Mostly
  phrases UniDic splits into pieces — お願いします — and compounds counted in
  parts, like お菓子 as お plus 菓子. They keep their place on JMdict's evidence
  and carry no measurable share, which is why the app says "at least" when it
  adds coverage up. 88 of the 401 study groups, holding 2,640 words, have no
  measurable share for this reason.
- **Sentences carry no difficulty of their own.** They are reached through the
  word that found them and have no level column.

## Releasing a database

Tag `v<schema>.<revision>` and push the tag. The workflow builds, checksums,
writes the notes and publishes.

```bash
git tag v27.1 && git push origin v27.1
```

**Cut a release when:**

1. **The schema changed.** The app must ship a matching update.
2. **The content changed and users should get it.** New revision.

**Do not cut a release for anything else.** `generate.py` writes to `dist/`,
and git ignores `dist/`. Rebuild as many times as you want while you tune a
score. Nothing leaves your machine until you tag.

The workflow refuses a tag whose schema number does not match
`schema/version.txt`, and it refuses a stale `ATTRIBUTION.md`.

The app pins one tag and one checksum in `manabi_do/content.lock` and fetches
the asset with `scripts/content/fetch_content.sh`.
