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

## Planned

### Sense labels beyond vt and vi

A sense's `kind` keeps only `vt` and `vi` from JMdict; every other tag is
dropped. No reason was recorded: it was the scope when senses were added
(0322674). Measured over the English senses of the 12,000 words (22,480),
JMdict tags them with 28 usage tags (`uk` 1,879, `abbr` 508, `on-mim` 258,
`col` 225, `arch` 216, `hon` 109, `pol` 92, `sl` 64, `hum` 42…), 74 subject
tags (`comp`, `baseb`, `Buddh`, `math`, `food`…) and 9 dialect tags
(2026-11-27).

Plan: keep every usage (`misc`), subject (`field`) and dialect tag our words
use, 111 today, rather than a top N. Part-of-speech tags stay word-level, apart
from `vt`/`vi`: "Godan verb with ru ending" is grammar, not a label.

1. **Labels and their translations, authored.** `content/sense_labels.json`:
   code → label in `en`, `fr`, `de`. English starts from JMdict's description,
   shortened ("colloquial", "honorific", "computing"); fr and de drafted, then
   reviewed by hand. The app's three languages; other locales fall back to
   English.
2. **A check that keeps it complete.** A `tools/check.py` rule fails when a
   sense uses a code with no label in all three languages, so a sync cannot
   bring in an untranslated label: the gap is filled before the database is
   installed.
3. **Schema (owned by the app, taken with `tools/take_schema.sh`).** Several
   labels per sense: a `vocabulary_sense_labels (vocabulary_id, locale,
   position, code)` table, and a `sense_labels (code, locale, label)` table
   loaded from the authored file, so the app shows what the database gives it
   and a new code never needs an app change. `kind` goes, `vt`/`vi` becoming
   two more codes.
4. **Pipeline.** `vocabulary_rules` keeps the tags; `load_authored.py` loads
   `sense_labels.json`; overrides accept a sense's `labels` list instead of
   `kind`.
5. **App.** Several pills per sense, read from `sense_labels` in the learner's
   language; the `transitive`/`intransitive` strings go.
6. **Back office.** The correction form picks labels from `sense_labels`, several
   per sense, and can add a code with its three translations.

Releases: one content release on the new schema, and the app release that reads
it, together. Until then the back office only offers `vt` and `vi`, because the
app shows any other `kind` as "intransitive".

## Potential improvements

Ideas worth keeping, not planned yet.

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
