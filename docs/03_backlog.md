# Backlog

## Data faults

Measured faults in the current data, moved from the README. Accepted limits
stay there.

### 何 is read by position, not by grammar

The analyser (Janome, IPADIC) gives 何 one reading, なに. The build corrects it
to なん before a counter and before だ, です, でしょ, の (何人, 何時, 何ですか).
何で is なんで or なにで depending on meaning and is left alone.

Idea: an analyser that reads by grammar (SudachiPy or UniDic-based) instead of
a character list.

Still wrong today, across many sentences: 何て and 何と read なに instead of
なん (何て言うの, 何と言いますか), and 何 before a counter missing from the list
(何文字). A class of errors, so a rule fix, not overrides.

### A split compound falls back to a substring

Sentences are matched by tokenising them, but the tokeniser splits numbers and
counters (二十 is 二 plus 十). Those words fall back to a plain substring test,
so 二十 takes a sentence about 二十五. Limited to words of 2+ characters.

Idea: Tatoeba's `jpn_indices`, which links sentences to the dictionary words
they contain, decided by people rather than a tokeniser.

### A noun that spells a verb stem takes the verb's sentences

Matching by surface cannot tell the noun 引き ("pull, influence") from the
stem of 引く in 風邪を引きやすい, so 引き took three sentences about the verb.
It was left out of the curriculum for that reason (2026-11-25).

Idea: match on part of speech as well as surface; or Tatoeba's `jpn_indices`.

### 1,183 words have no example sentence

Out of 12,004; the rest are capped at three.

Ideas: Tatoeba's `jpn_indices`; relaxing the 40-character limit for words
that have nothing shorter.

### 80 words keep a raw JMdict code as their part of speech

`part_of_speech` maps JMdict codes to plain names, but misses some: する is
`vs-i`, いい `adj-ix`, この `adj-pn`, だ `cop`, and 26 suffixes `n-suf` (found
with the back office, 2026-11-26). The app shows the code as is.

Idea: map the missing codes in `vocabulary_rules._POS_MAP` and `_VERB_RE`
(`vs-i`, `vs-s` → verb; `adj-ix` → i-adjective; `adj-pn` → pre-noun
adjective; `n-suf`, `n-pref` → noun; `adj-f`; `cop`), then sync.

### 37 words lose their place to a homograph

Two words can want the same written form. The rarer one is written in kanji
instead, which separates 17. The other 20 are kana on both sides (コート is both
"coat" and "court"), and the one with the higher JMdict id is dropped.

Idea: keep both. Since schema 29 a word is keyed on `jmdict_id`, so two rows
with the same `(word, reading)` no longer collide in review history once the
app stops falling back to the spelling.

## Back office

Kanji and words can be reviewed and corrected in the office. Still missing:

### Review sentences

Each sentence page can already be corrected (furigana and translations), but
Browse has no Sentences section: a sentence is reached only from a word page
or the raw `sentences` table, so they cannot be reviewed one after another.

Idea: a Sentences section in Browse, listed by vocabulary level and group like
the words, with a filter for sentences whose furigana was corrected or looks
suspect (for example 何 read なに before a counter).

### Edit grammar lessons

Lessons are browsable but not editable. An edit is only safe if its preview is
exactly what the app shows, so the lesson rendering would have to match the
manabi-do grammar screen one to one (notes, patterns, tables, exercises).

Idea: plan it with manabi-do; either share one description of the lesson
blocks both sides render, or compare the office preview with app screenshots.

## Potential improvements

Ideas worth keeping, not planned yet.

### Declare the levels and languages once

The JLPT levels are listed in `pipeline/proposals.py`, `tools/curriculum.py`
and `office/catalog.py`; the sense label languages in
`pipeline/load_authored.py` and `office/state.py`. A level or language added
in one place and not the others fails somewhere far from the change.

Idea: one module (`pipeline/levels.py`) that the others import.

### List what the vocabulary rules drop, not only how many

`vocabulary_rules.read_candidates` counts the JMdict entries it skips for want
of a meaning or a usable form, but never says which, so a systematic loss looks
like a number that happens to be large.

Idea: print a few of each, the way `tools/check.py` samples offending rows.

### Store the database as text

Today's choice (see `01_philosophy.md`) is to commit the `.db` itself. The
alternative is one text file per table, one row per line, sorted by a stable
key (`vocabulary_entries.jsonl` sorted by `jmdict_id`), with the `.db` built
from them in seconds.

| | Committed `.db` (today) | Text files |
| --- | --- | --- |
| See and edit | Opens in Datasette or an SQLite editor; filter, sort, edit a cell | 12,000-line files in a text editor |
| Diff locally | Through `sqlite3` with a `.gitattributes` setting | Native |
| Diff on GitHub | "Binary file changed" | Readable in the pull request |
| Merge two branches | Impossible: one side wins | Line by line |
| Repo growth | Larger per change: a small edit can rewrite pages across the file | A few KB per change |
| GitHub file limits | Warns at 50 MB, refuses at 100 MB (35 MB today) | None in practice |
| Extra step | None | A load step, text → `.db`, before every use |

Worth switching when: data changes need reviewing in pull requests, more than
one person edits the content, or the file nears GitHub's limits.
