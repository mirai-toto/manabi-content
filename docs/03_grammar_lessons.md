# Grammar lessons

How a grammar lesson is written: the files under `content/grammar/`, the
blocks a lesson is made of, and the exercises attached to it.
`pipeline/load_authored.py` loads them into `grammar_lessons` and
`grammar_exercises`; the app (manabi-do, `lib/data/grammar/grammar_models.dart`)
reads them from there. How a lesson should read (voice, block order, examples)
is `04_grammar_style.md`. A field the app does not know is ignored, a block type
it does not know renders nothing, and an exercise type it does not know is an
error.

## Files

```
content/grammar/
  levels.json                     the levels: id, name, colour, difficulty, path to its index
  basics/index.json               reference material, no exercises
  N5/index.json                   "themes": each a title, a description and its chapters
  N5/adjectives/index.json        "lessons": each a title, a path and a difficulty (1-3)
  N5/adjectives/i-adjectives.en.json   one lesson, one file per language
  N5/adjectives/i-adjectives.fr.json
  N5/temporality/nagara.exercises.json the lesson's exercises, every language in one file
```

Titles and descriptions in the index files are `{"en": …, "fr": …, "de": …}`;
English is the fallback. A lesson file is:

```json
{
  "id": "chaining-adjectives",
  "title": "Chaining Adjectives : くて / で",
  "blocks": [ … ]
}
```

## Text inside blocks

- `**bold**` and `*italic*` work in `text` and `list` items. Nothing else:
  no headings, links or HTML.
- In `pattern` lines, `[slot]` is shown muted and `**part**` in the level
  colour.
- Every other field is shown as written.
- Furigana, `{漢字|かんじ}`, works in exercises only, not in lesson blocks.

## Blocks

Shown top to bottom, in the order of `blocks`. Every block has a `type`.

### `text`

Explanatory prose.

```json
{"type": "text", "content": "To describe something with two qualities, use the **て-form**."}
```

### `section_title`

A sub-heading inside a lesson.

```json
{"type": "section_title", "content": "Verb Groups"}
```

### `pattern`

The structural formula of a grammar point, one line per variant.

```json
{"type": "pattern", "lines": ["[Verb stem] + ます (affirmative)", "[Verb stem] + ません (negative)"]}
```

### `note`

An exception, nuance or tip, set apart from the prose.

```json
{"type": "note", "content": "～ます covers both present habits and future actions."}
```

### `example_table`

Example sentences. `columns` picks the columns and their order, from
`japanese`, `romaji` and `english`.

```json
{
  "type": "example_table",
  "columns": ["japanese", "romaji", "english"],
  "rows": [{"japanese": "毎日勉強します。", "romaji": "Mainichi benkyō shimasu.", "english": "I study every day."}]
}
```

### `vocabulary_table`

A word list. `columns` can be any keys; each header is its key, capitalised.

```json
{
  "type": "vocabulary_table",
  "columns": ["japanese", "romaji", "english", "group"],
  "rows": [{"japanese": "書く", "romaji": "kaku", "english": "to write", "group": "1"}]
}
```

### `conjugation_table`

One word through its forms. `label` is the caption; each row is a `form`
with `japanese`, `romaji` and `english`.

```json
{
  "type": "conjugation_table",
  "label": "い-Adjectives: 高い",
  "rows": [
    {"form": "Present", "japanese": "高い", "romaji": "takai", "english": "is expensive"},
    {"form": "Negative", "japanese": "高くない", "romaji": "takakunai", "english": "is not expensive"}
  ]
}
```

### `comparison`

Two points side by side (に vs で, から vs ので). Each side has a `label`, a
`description`, an `example_jp` and an `example_en`.

```json
{
  "type": "comparison",
  "left": {"label": "から", "description": "Subjective, direct", "example_jp": "疲れたから、休みます。", "example_en": "I'm resting because I'm tired."},
  "right": {"label": "ので", "description": "Objective, softer", "example_jp": "雨が降っているので、家にいます。", "example_en": "I'm staying home because it's raining."}
}
```

### `list`

`style` is `bullet` or `numbered`.

```json
{"type": "list", "style": "bullet", "items": ["Ends in a **u-sound**", "Exceptions must be memorised."]}
```

### `transform_cards`

How a form is built, rule by rule. Each group has a `label` and optionally a
`tag`, `description`, `rule` and `note`; each row a `base` and a `result`, and
optionally the ending swapped (`old` → `new`), `romaji` and `english`.

```json
{
  "type": "transform_cards",
  "groups": [{
    "label": "Group 1", "tag": "く : ぐ", "rule": "く → いて / ぐ → いで",
    "rows": [{"base": "書く", "old": "く", "new": "いて", "result": "書いて", "romaji": "kaite", "english": "to write"}],
    "note": "Exception: 行く → 行って"
  }]
}
```

### `divider`

A line between major parts of a long lesson. No fields.

```json
{"type": "divider"}
```

## Exercises

`<lesson>.exercises.json` beside the lesson files, `{"exercises": [ … ]}`,
every language in the same file. `basics/` has none.

| Type | Asks | Fields |
| --- | --- | --- |
| `flashcard` | Recall a rule; the learner grades themselves | `front`, `back` (per language), optional `example` (`sentence`, `highlight`, `translation` per language), `question` (per language), `is_reversed` |
| `mcq` | Pick the meaning of a sentence | `sentence`, `choices` (a list per language, same order), `answer_index` |
| `cloze` | Fill the blank `___` | `sentence`, `answer`, `distractors` |
| `builder` | Put the parts in order | `parts` (in the right order), `translation` (per language) |
| `error_detection` | Pick the correct sentence of two | `correct`, `wrong`, `explanation` (per language) |

```json
{"type": "cloze", "sentence": "{音楽|おんがく}を{聴|き}き___{勉強|べんきょう}します。", "answer": "ながら", "distractors": ["てから", "{前|まえ}に", "{後|あと}で"]}
```

## A new block or exercise type

Write it here first, then add it to the app (manabi-do's
`docs/02_architecture.md`, Grammar lessons) before a lesson uses it: an app
without it shows nothing in its place, or fails on an unknown exercise.
