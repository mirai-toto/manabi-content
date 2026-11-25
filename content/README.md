# Content

The files the database is built from. Run every command from the **repo root**.

## What lives here

```
content/
  characters/   kana.json          authored, static
  vocabulary/   vocabulary.json    generated: the 12,000 words, with level and group
                senses.json        generated: each word's meanings, per sense per language
                coverage.json      generated: what each group of thirty words buys
  grammar/      levels.json + lesson tree (index.json + lesson files), authored
```

- **Authored** (`kana.json`, `grammar/`): edited by hand, reviewed in pull
  requests.
- **Generated** (`vocabulary/`): written by `pipeline/sync_content.py`.
  Committed, but the next `--sync` overwrites it, so fix the rule, not the
  file. It goes away once the vocabulary syncs straight into `db/`, as the
  kanji already do.

Kanji are not here any more: `pipeline/sync_kanji.py` writes their facts into
`db/manabi_do_content.db`, and their drawings come from the pinned KanjiVG
release.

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
python3 pipeline/generate.py --sync          # kanji into db/, vocabulary JSON, then a build in dist/
python3 pipeline/generate.py --no-sentences  # build only, skip Tatoeba (faster)
```

A build in `dist/` copies the kanji from `db/`. `tools/diff.py
dist/manabi_do_content.db` shows how it differs from the committed database.
