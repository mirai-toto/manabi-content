# Backlog

## Features

### Content back office

**Goal:** see the whole content database and change it from one page in the
browser, without typing commands. Today every piece exists as a separate
command (Datasette, the syncs, `tools/curriculum.py`, overrides,
`tools/check.py`, `tools/diff.py`, git); there is no single overview, so it is
hard to tell at a glance what is wrong or great.

**Pages**

1. **Overview**: rows per table, the schema version, each source with its
   pinned version and last sync, whether every check passes, and what changed
   since the last release.
2. **Browse**: every table and its columns, with the explanations from
   `schema/content.drift`; search and filters; one page per word gathering
   its meanings, senses, kanji, sentences, level, group and any override.
3. **Curriculum**: the latest sync's proposals with Accept / Reject; add,
   remove or move a word; each level's groups.
4. **Corrections**: every override, and a "this is wrong" action on a row that
   opens a form writing one.
5. **Sources**: per source, "check for a newer version" and "upgrade and
   sync", showing the report and the diff before keeping the result.
6. **Versions**: changes since the last commit in plain words, a Commit
   action, and the release history.

**Decisions (2026-11-26)**

- **Local**: started with one command on the maintainer's machine. The syncs
  need ~400 MB of sources and the git repository, both local.
- **A small Python web app in this repository**, the pipeline's language, so
  it calls the pipeline directly. Datasette stays for raw SQL.
- **Commit only**: pushing, pull requests and releases stay on GitHub, where
  CI checks them.
- **One user**, the maintainer: no accounts or logins.

**Rules it keeps** (`01_philosophy.md`)

- Every action runs the existing scripts: the syncs, `curriculum.py`,
  overrides, `check.py`, `diff.py`. No second way to change the data.
- Facts are never hand-edited; a correction is an override.
- Every change goes through `tools/check.py` before it lands, and the database
  stays versioned in git.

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
