# Data model

What `manabi_do_content.db` holds, where each value comes from, and the rule
that builds it. Schema 30. The tables are defined in `schema/content.drift`, a
copy of the app's `schema.drift`; this doc explains them, it does not replace
them.

## Build flow

```
KANJIDIC2, KanjiVG (+ kanji-data, compared)     →  pipeline/sync_kanji.py
                                                →  db/manabi_do_content.db, in place
JMdict, BCCWJ                                   →  pipeline/sync_vocabulary.py
                                                →  db/manabi_do_content.db, in place
Tatoeba                                         →  pipeline/sync_sentences.py
                                                →  db/manabi_do_content.db, in place
content/ (kana, grammar)                        →  pipeline/load_authored.py
                                                →  db/manabi_do_content.db, in place
```

Every table lives only in the committed database; nothing is built from
scratch. `content/` holds only authored JSON: `characters/kana.json` and
`grammar/`, which `load_authored.py` loads in file order, ids from 1.

## Kanji

### `kanjis`

The 2,226 kanji with a JLPT level: N5 80, N4 166, N3 371, N2 369, N1 1240.

| Column | Source | Rule |
| --- | --- | --- |
| `id` | — | The character's Unicode code point. Stable across builds. |
| `character` | kanji-data | |
| `jlpt_level` | kanji-data `jlpt_new`, else `jlpt_old` | `N5`–`N1`. kanji-data lost a few N levels (分); those take their old level (4 → N5, 3 → N4, 2 → N3 or N2, 1 → N1). A kanji with neither is not in the table. |
| `group_index` | — (ours) | The study group within the level, numbered 1 to n, any size. Filled from the code point order, 20 per group, when schema 34 added it; changed only by `tools/curriculum.py move-kanji / add-kanji --group`. |
| `meaning` | KANJIDIC2 | English meanings joined with `, `. |
| `on_reading`, `kun_reading` | KANJIDIC2 | Joined with `、`. |
| `grade` | KANJIDIC2 `misc/grade` | School year taught; null if not ranked. |
| `freq` | KANJIDIC2 `misc/freq` | Newspaper rank 1–2501; null if not ranked. |
| `svg` | KanjiVG | `kanji/<hex id>.svg` from the pinned release's `-main.zip`, embedded. |

### `kanji_translations`

One row per kanji per language: `(kanji_id, locale, meaning)`. Locales are
2-letter (`en`, `fr`, `de`…). English is duplicated here and in
`kanjis.meaning`.

## Kana

### `kanas`

From `content/characters/kana.json`, static. One row per hiragana and katakana.

| Column | Meaning |
| --- | --- |
| `type` | `hiragana` or `katakana` |
| `row` | Row label in the grid (`Vowels`, `K`, `S`…) |
| `kana_group` | Section of the grid: `gojuuon` or `dakuten` |
| `slot` | Column in the row; empty cells are skipped, so gaps keep their slot |

## Vocabulary

### `vocabulary_entries`

12,000 words, first chosen from JMdict's `common` entries (22,649) by
frequency (`ROSTER_LIMIT` in `vocabulary_rules.py`). Which words, their level
and their group are curriculum: `sync_vocabulary.py` updates every other column
and only proposes changes to those. The rules below say how they were first
set.

| Column | Source | Rule |
| --- | --- | --- |
| `id` | — | Autoincrement. Kept by the sync now, but a word removed and added back gets a new one; never key user data on it alone. |
| `jmdict_id` | JMdict `ent_seq` | Stable. The key review history follows (with `(word, reading)` as fallback). |
| `word` | JMdict | Kanji form only if JMdict marks that form common and the first sense isn't tagged `uk`; otherwise kana. A homograph collision writes the rarer word in kanji. |
| `reading` | JMdict | Kana. |
| `meaning` | JMdict | Every English gloss of every sense, joined with `; `. For search and one-line rows only. |
| `part_of_speech` | JMdict | The first JMdict code that maps to a plain name (`noun`, `verb`…), else the raw code. |
| `freq_band` | raw JMdict `nfXX` | 1–48 newspaper band, 49 = on a common list without a band, null = no evidence. |
| `difficulty` | computed | 0–1000. Frequency (BCCWJ rank, else JMdict band) ~half, hardest kanji's school grade ~a third, kanji count the rest, plus a penalty for suffixes/particles/counters. `difficulty.py`. |
| `difficulty_source` | computed | Which inputs fed the score, e.g. `bccwj_rank+kanjidic_grade+length`. |
| `vocabulary_level` | computed | 1–5 by position in frequency order: first 750, then to 2,000, 4,000, 7,500, rest. Words with no measured rank all go to 5. |
| `group_index` | computed | Group of at most 30 inside the level, 1-based. Study order. A removed word leaves its group short; nothing reshuffles. |

Words with digits (`３０`, `１月`) are excluded. Kana homographs such as
コート ("coat" and "court") can both be taught under separate JMdict IDs.
Only one entry per spelling and reading gets the corpus count, so coverage
does not double-count the shared form.

### `vocabulary_senses`

A word's meanings as JMdict groups them, rewritten by every sync.

| Column | Rule |
| --- | --- |
| `vocabulary_id`, `locale`, `position` | Key. `position` counts per language, from 1. |
| `glosses` | That sense's glosses in that language. |
| `note` | JMdict `info`, verbatim. |
| `labels` | That sense's JMdict tags, comma-separated: `vt` / `vi` from its own part of speech, then its usage (`misc`), subject (`field`) and dialect tags, e.g. `vi,uk,col`. Empty when it has none. Schema 31; was `kind`, `vt` or `vi` only. |

### `sense_labels`

What each label reads as: `(code, locale, label, short)`, one row per code per
app language (`en`, `fr`, `de`). `short` is the abbreviation a pill shows
("intr.", "coll."), `label` the name a press on it spells out ("intransitive
verb"); schema 32 added `short`. Loaded by `load_authored.py` from
`content/sense_labels.json`, which covers all 160 usage, subject and dialect
tags JMdict defines, plus `vt` and `vi`, so a new word rarely brings an unknown
one. `tools/check.py` fails when a sense uses a code without a name and an
abbreviation in all three languages.

### `vocabulary_kanji`

Which kanji a word is written with: one row per distinct kanji, `position` =
first index in `word`. Only kanji present in `kanjis` are linked, so a word
with a non-JLPT kanji (誰 is not linked) has fewer rows than kanji.

### `coverage_groups`

Recomputed by every sync from our groups. What each group buys:
`(vocabulary_level, group_index, word_count, corpus_share)`.
`corpus_share` is the group's share of BCCWJ tokens. 0 for groups whose words
the corpus can't attribute (mostly level 5), which is why the app says "at
least". Per-word counts never leave the build machine (NINJAL licence).

## Sentences

### `sentences`

Example sentences from Tatoeba, up to 3 per word. 1,183 words have none.
Which sentences illustrate a word is curriculum: `sync_sentences.py` keeps
every pick, refreshes its facts by `tatoeba_id`, fills a word's empty slots
with the best matches, and removes a sentence Tatoeba no longer offers.

| Column | Rule |
| --- | --- |
| `tatoeba_id` | Tatoeba's sentence id. Stable; the key the sync refreshes by. |
| `japanese` | Tatoeba text with an English translation, at most 40 characters by default. A word with no short example can have one indexed example of 41–60 characters. |
| `vocabulary_id`, `target_word` | The word it illustrates. A sentence matched by two words is stored twice. |
| `furigana` | `{kanji\|reading}` markup from Janome over the whole sentence. 何 is corrected to なん before counters and だ/です/な/の/て/と. |
| `furigana_before`, `furigana_after` | Never filled (always null). |

**Matching:** every usable sentence is tokenised once with Janome and indexed
by surface, base form and (surface, reading). A word takes sentences matching
its `(word, reading)`, else its spelling (which catches inflections). Words of
2+ characters the tokeniser never emits whole (二十) fall back to a substring
search. Used only to fill empty slots. Candidates are ranked by number of translated languages, then by
length.

When taught words share a spelling and reading, an example must have an
index annotation that identifies the intended entry.

Only the target word is linked here; every taught word a sentence contains is
in `sentence_words`.

### `sentence_translations`

`(sentence_id, locale, translation)`, one per language Tatoeba has, among
`eng fra deu spa ita por rus`. **Locales are 3-letter here**, unlike every other
table. English is always present.

### `sentence_words`

`(tatoeba_id, position, vocabulary_id, surface)`: the taught words a sentence
contains, in order, each once, for "Words in this sentence" in the app. Keyed
on the Tatoeba id, so a sentence that illustrates several words has one list.
Built by `pipeline/sentence_words.py` at the end of the sentence sync.

| Column | Source | Rule |
| --- | --- | --- |
| `vocabulary_id` | Tatoeba `jpn_indices`, else Janome | The index's dictionary word (or its JMdict id when given), matched to a taught word through JMdict's forms; a sentence without a fitting index line is tokenised instead. A kana form reaches only words written in kana. Particles, auxiliaries and the copula are left out. |
| `surface` | same | The word as the sentence writes it (戻ります for 戻る). |

## Grammar

### `grammar_lessons`

From `content/grammar/`: `levels.json` → index files → `<path>.<locale>.json`.
One row per lesson per locale that has a file; English always.

| Column | Rule |
| --- | --- |
| `level` | `id` from `levels.json` (`basics`, `n5`…). |
| `path` | Lesson file path without locale, the stable key. |
| `theme_name`, `theme_description` | Empty for levels without themes. |
| `chapter`, `title` | Localised from the index and lesson. |
| `blocks_json` | The lesson's `blocks` array, verbatim. |
| `order_index` | Position in its chapter. |
| `difficulty` | From the index item, default 1. |

### `grammar_exercises`

From every `*.exercises.json` outside `basics/`: `(lesson_path, order_index,
type, data_json)`, `data_json` being the exercise object verbatim. Not
localised.

## Empty tables

Created by the shared schema, never filled by the build:

- **User data**, filled on the device: `srs_cards`, `progress_entries`,
  `grammar_lesson_progress`, `grammar_lesson_starts`,
  `grammar_chapter_unlocks`. Keyed on `(item_type, item_id)` or lesson path;
  the app remaps vocabulary ids through `jmdict_id` on a content update.
- **`exercises`**: unused by both the pipeline and the app.

## Keys at a glance

| Thing | Stable key | Unstable |
| --- | --- | --- |
| Kanji | `kanjis.id` (code point) | — |
| Word | `jmdict_id` | `vocabulary_entries.id` (kept by the sync, not across a removal) |
| Sentence | `tatoeba_id` | `sentences.id` |
| Grammar lesson | `path` | `grammar_lessons.id` |
| Kana | `character` | `kanas.id` |
