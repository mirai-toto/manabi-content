# Stable vocabulary ids

The one part of the September 2026 vocabulary plan that never shipped. Rewritten
2026-11-04, after the problem it predicted happened.

## The problem

`srs_cards` keys on `(item_type, item_id)`, where `item_id` is
`vocabulary_entries.id` — an `AUTOINCREMENT` rowid assigned in insertion order.
Those ids move whenever the roster changes, so the app cannot use them across a
content update.

`user_data_preservation.dart` works around it by rebuilding the mapping from
`(word, reading)`:

```dart
identity[row['id']] = vocabularyKey(row['word'], row['reading']);
```

That holds only while a word's spelling never changes.

## It stopped holding

Schema 28 separates homographs by writing the rarer one in kanji: 要る is no
longer written いる, so that card's key changed from `いる|いる` to `要る|いる`
and its review history did not match. 17 words moved that way in one release.

The original note warned that a roster change could silently repoint progress at
a *different* word. The spelling fix is the milder version — history is dropped,
not misattributed — but both have the same cause.

## The fix

JMdict entries carry a stable unique id (`ent_seq`, e.g. `1546640`) whose whole
purpose is surviving releases. The pipeline already reads it: every roster entry
holds `jmdictId`, and `vocabulary_senses` is keyed on it. It is simply not
carried into the database's own `vocabulary_entries`.

- [ ] Add `jmdict_id` to `vocabulary_entries`, populated from the roster
- [ ] Migration mapping existing `srs_cards.item_id` to it, via the current
      `(word, reading)` pair — the last release where that pair still resolves
- [ ] Do the same for `progress_entries`, which has the same keying problem
- [ ] Ship it alone, verify progress survives a content update, and only then
      change the roster again

This is a schema change, so it needs a matching content release. It is also the
only one of these with a risk of losing user data, which is the argument for
doing it before the next roster change rather than after.
