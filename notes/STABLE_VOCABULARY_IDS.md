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

- [x] `jmdict_id` on `vocabulary_entries`, populated from the roster — schema 29
- [x] A row now answers to both keys, and the remap takes the first that
      resolves, so the JMdict id wins where both databases have it and the
      spelling still carries an upgrade from before 29
- [x] `progress_entries` goes through the same remap, so it is covered too
- [ ] Verify on a real device that history survives the 28 → 29 update

Shipped in schema 29. The keys are ordered, not swapped: an old database has
only `(word, reading)` to offer, so that is what the upgrade into 29 matches on,
and every upgrade after it matches on the id. `vocabulary_identity_test.dart`
covers both directions, including the case that used to fail.
