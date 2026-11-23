# Backlog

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
