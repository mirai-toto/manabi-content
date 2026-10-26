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
| `content/` | Authored content: grammar lessons, kana, and the generated word and kanji JSON |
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

Three credits are still owed. `ATTRIBUTION.md` names them.

## Known faults in the current data

These are measured, not guessed. They are the reason this repo exists.

- **One source sets every vocabulary level.** The word list and the level both
  come from a single downloaded JSON file. Nothing measures anything.
- **462 source words never arrive**, and 441 of them use kana. The loss is
  13.4% at N5 against 0.7% at N1, so it removes beginner words first.
- **251 words hold two levels at once.** The duplicate check runs inside each
  level only.
- **3,434 sentence rows are copies.** The pipeline matches a word to a sentence
  with `if word in text`, so 大丈夫？ is stored seven times.
- **Sentences carry no difficulty of their own.** Each one takes the level of
  the word that found it.
- **Two difficulty signals are downloaded and discarded**: the JMdict `common`
  marker and the KANJIDIC2 `grade` and `freq` fields.

## Releasing a database

Tag `v<schema>.<revision>` and push the tag. The workflow builds, checksums,
writes the notes and publishes.

```bash
git tag v22.1 && git push origin v22.1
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
