# Content

Source files for all app content. Run from the **repo root** in all cases.

## Content model

```
Online sources (Bluskyo, JMdict, KANJIDIC2, KanjiVG)
        ↓  download & cache  →  data/  (gitignored)
content/  ← versioned JSON snapshot, committed to git
        ↓  pipeline/generate.py
dist/manabi_do_content.db  ← gitignored; published as a release asset
```

`content/` JSON files are committed as a versioned snapshot. They can diverge from upstream as manual edits accumulate — that divergence is intentional as the app's content matures.

---

## Directory layout

```
content/
  characters/   kanji_n1-n5.json, kana.json
                kanji_svg/  SVG stroke order files (KanjiVG), committed
  vocabulary/   vocabulary.json  the 12,000 words, with level and group
                senses.json      each word's meanings, per sense per language
                coverage.json    what each group of thirty words buys
  grammar/      levels.json + recursive lesson tree (index.json + lesson files)

data/  (gitignored — raw downloads, re-fetchable)
  tatoeba/         Sentence corpus, downloaded by pipeline/build_content_db.py on first run
  bccwj_goihyo.zip    BCCWJ word frequency lists (NINJAL)
  jmdict.json         JMdict-simplified (meanings in all languages)
  kanjidic2.xml       KANJIDIC2 (readings, meanings, JLPT levels)
  kanji_data.json     davidluzgouveia/kanji-data (JLPT level assignment)
```

---

## Full rebuild from scratch

To completely re-seed `content/characters/` and `content/vocabulary/` from online sources and rebuild the DB:

```bash
python3 pipeline/generate.py --sync [--no-sentences]
```

This runs `pipeline/sync_content.py` (download + regenerate JSON), then builds the DB.

Use `--force` to re-download source files even if already cached:

```bash
python3 pipeline/generate.py --sync --force --no-sentences
```

**Kanji levels come from `davidluzgouveia/kanji-data`,** not KANJIDIC2. KANJIDIC2 supplies readings and meanings only. A sync reproduces the committed split exactly — N1 1232, N2 367, N3 367, N4 166, N5 79 — so there is nothing to redistribute by hand.

**Note:** `content/characters/kana.json` is static (kana never changes) and is not touched by `sync_content.py`.

---

## Rebuild the database only

When `content/` JSON is already correct and you only need to recompile the DB:

```bash
python3 pipeline/generate.py                 # full rebuild (downloads Tatoeba on first run)
python3 pipeline/generate.py --no-sentences  # skip Tatoeba — faster, good for grammar/kanji edits
```

---

## Refresh multilingual meanings

`pipeline/gen_translations.py` enriches **existing** entries in `content/characters/kanji_n*.json` and `content/vocabulary/vocabulary.json` with multilingual meanings from JMdict and KANJIDIC2. It does not create or remove entries.

```bash
python3 pipeline/generate.py --translations [--no-sentences]
```

This requires `data/jmdict.json` and `data/kanjidic2.xml` — they are downloaded automatically when running `--sync`. If you want to run translations without a full sync, place them manually:

| File                 | Source                                                                                                                                      |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `data/jmdict.json`   | [jmdict-simplified releases](https://github.com/scriptin/jmdict-simplified/releases) — download `jmdict-all-*.json.zip`, extract and rename |
| `data/kanjidic2.xml` | [EDRDG](https://www.edrdg.org/kanjidic/kanjidic2.xml.gz) — decompress the `.gz`                                                             |

---

## Refresh kanji SVGs

Downloads missing SVGs from KanjiVG into `content/characters/kanji_svg/`. Already-present files are skipped. `pipeline/generate.py` calls this automatically before building the DB.

```bash
python3 pipeline/download_kanjivg.py
```

SVGs are embedded into the DB — they are not bundled as individual asset files.
