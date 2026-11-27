# Content

The files the database is built from. Run every command from the **repo root**.

## What lives here

```
content/
  characters/   kana.json          authored, static
  grammar/      levels.json + lesson tree (index.json + lesson files), authored
  overrides/    kanji.json, vocabulary.json, sentences.json: corrections to source facts
  curriculum_decisions.json        proposals we rejected, each with its reason
  sense_labels.json                each sense label (vt, col, comp…): abbreviation and name, in en, fr, de
```

All of it is edited by hand and reviewed in pull requests. The overrides are
applied by the syncs; the README's "Fix one wrong value" says how.

Kanji and vocabulary are not here: `pipeline/sync_kanji.py` and
`pipeline/sync_vocabulary.py` write their facts into
`db/manabi_do_content.db`, which owns them.

## Sources

Downloaded into `data/` (gitignored) by `pipeline/fetch.py` and verified against
`sources.lock`:

```
data/
  jmdict.json          JMdict-simplified: word meanings in every language
  jmdict_e.xml.gz      raw JMdict: frequency bands
  kanjidic2.xml        KANJIDIC2: kanji meanings, readings, grade, frequency
  kanji_data.json      kanji-data: JLPT levels, compared with ours by sync_kanji.py
  kanjivg-main.zip     KanjiVG: stroke drawings
  bccwj_goihyo.zip     BCCWJ: word frequency (NINJAL)
  tatoeba/             sentences and their translations
```

## Commands

```bash
python3 pipeline/sync_kanji.py               # kanji facts into db/
python3 pipeline/sync_vocabulary.py          # vocabulary facts into db/, after the kanji
python3 pipeline/load_authored.py            # kana and grammar from here into db/
python3 pipeline/generate.py                 # every sync, then this load
```

`tools/diff.py` shows what a run changed in the committed database.
