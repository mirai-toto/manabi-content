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

## Sentences have no difficulty of their own

By design, and it is worth saying because it looks like an omission. A sentence
is reached through the word it illustrates, and in the cloze exercise that word
is the blank. The learner is asked to recognise what is missing, not to read the
rest, so the sentence's own vocabulary does not set the difficulty — the missing
word does, and that word carries a measured level already.

Scoring a sentence by its hardest word would throw away good exercises for a
word the learner is ready for. The surrounding text stays readable regardless:
every sentence ships with furigana over each kanji and a translation a tap away.

## Known faults in the current data

These are measured, not guessed.

- **何 is read by position, not by grammar.** The analyser carries one reading
  per entry and offers なに, so 何ですか, 何人 and 何時 are corrected to なん by
  the character that follows. 何で is なんで or なにで depending on what is
  meant, and is left alone.
- **A split compound falls back to a substring.** Sentences are matched by
  tokenising them, so a word has to really occur in one to be an example of it.
  The tokeniser splits numbers and counters, though — 二十 is 二 plus 十 — and
  those words fall back to a plain substring test, which lets 二十 take a
  sentence about 二十五. The fallback is limited to words of two characters or
  more, because a single character matching a fragment is the whole reason the
  substring test was retired.
- **Only English is guaranteed.** A sentence is imported if it has an English
  translation, and the others come along when Tatoeba has them: French reaches
  42.6% of imported sentences, German 51.7%, Russian 33.0%, Spanish 36.3%,
  Italian 9.2% and Portuguese 7.2%. A reader whose language is missing for a
  given sentence is shown the English. Examples are ranked by how many
  languages they carry for this reason, so the gap is as small as the corpus
  allows rather than as small as the shortest match allowed.
- **1,181 of the 12,000 words have no example sentence**, and the rest are
  capped at three.
- **8,086 of the 22,595 candidate words never match the corpus.** Mostly
  phrases UniDic splits into pieces — お願いします — and compounds counted in
  parts, like お菓子 as お plus 菓子. They keep their place on JMdict's evidence
  and carry no measurable share, which is why the app says "at least" when it
  adds coverage up. 88 of the 401 study groups, holding 2,640 words, have no
  measurable share for this reason.
- **37 words lose their place to a homograph.** Two words can want the same
  written form; the rarer one is written in its kanji instead, which separates
  17 of them. The rest are kana on both sides — コート is both "coat" and
  "court" — and Japanese really does write those the same, so one of each pair
  is dropped and the lowest JMdict id keeps the form.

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
