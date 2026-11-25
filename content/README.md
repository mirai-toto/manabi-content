# Content

The files the database is built from. Run every command from the **repo root**.

## What lives here

```
content/
  characters/   kana.json          authored, static
  grammar/      levels.json + lesson tree (index.json + lesson files), authored
```

Both are edited by hand and reviewed in pull requests.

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
python3 pipeline/generate.py --sync          # both syncs, then a build in dist/
python3 pipeline/generate.py --no-sentences  # build only, skip Tatoeba (faster)
```

A build in `dist/` copies the kanji and vocabulary from `db/`. `tools/diff.py
dist/manabi_do_content.db` shows how it differs from the committed database.
