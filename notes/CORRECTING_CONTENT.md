# Correcting content by hand

Noted 2026-11-04. Not built yet.

## The gap

Content splits in two today. `content/grammar/` and `kana.json` are authored
and safe to edit. Everything else — `vocabulary.json`, `senses.json`,
`coverage.json`, the kanji JSON — is build output. It is committed, which makes
it look editable, but the next `generate.py --sync` overwrites it.

So a wrong meaning, a bad example sentence or a word that should not be in the
roster can only be fixed by changing the rule that produced it. That has worked
so far, and several of today's fixes were exactly that: the claim-once corpus
join, the `uk` spelling rule, the homograph separation. A rule fix is the right
answer when the rule is wrong.

It is the wrong answer when one row is wrong. There is no way to say "JMdict's
gloss for this word is misleading, use this instead" without inventing a rule
that happens to catch it, and rules that exist to catch one case are how a
pipeline rots.

## What makes this tractable now

`vocabulary_entries.jmdict_id` landed in schema 29. Before it there was no
stable key to hang a correction on: row ids move on every build and
`(word, reading)` changes whenever a spelling does. A correction keyed on
either would silently attach to the wrong word, which is the same failure that
cost 17 words their review history.

## Three ways out, cheapest first

**Overrides applied after the build.** A committed
`content/overrides/vocabulary.json`, keyed by `jmdictId`, holding only the
fields to replace. `build_content_db.py` applies it last. A correction is one
small diff, it survives `--sync`, and the file doubles as a list of every place
we disagree with a source. The roster stays derived; only the exceptions are
authored.

**Fork the data.** Stop deriving and commit the full roster as authored
content. Total control, and no upstream improvements ever again — JMdict gains
senses and fixes errors continuously, and 12,000 entries is not a thing to
maintain by hand.

**Patch the sources before reading them.** Fragile: the patch has to be rebased
onto every upstream change, and a silent failure to apply looks like nothing
happening.

## The recommendation

The first. Build it when the first correction is actually needed, not before,
and keep the override file small enough to read in one sitting — if it grows
past a page, the rule behind it is probably wrong and should be fixed instead.

One licence note: JMdict and KANJIDIC2 are CC BY-SA, so corrections layered on
their data carry the same terms. Our own additions are ours, but the result is
a derived work either way, and `ATTRIBUTION.md` already says so.
