# Vocabulary Overhaul — Plan of Action

Working notes, 2026-09-27. Characters are considered done; this is the vocabulary
and sentence side. Findings behind it are in `ATTRIBUTION_AUDIT.md`.

---

## Decisions taken

**Drop Bluskyo.** Its only contribution is a level number, it is a 25★ conversion
of a hand-made list, and it is why こんにちは sits in N1. Nothing else depends on it.

**Difficulty is computed, not sourced.** There is no authoritative JLPT vocabulary
list — the exam stopped publishing one in 2010, so every list is a reconstruction.
KANJIDIC2 already ships measured difficulty the pipeline currently discards:
`grade` (Ministry of Education curriculum order) and `freq` (newspaper rank).

**Analyser: Janome.** Apache-2.0, pure Python, no build step, 917★, active. Its
`NOTICE.txt` names its dictionary's copyright (NAIST / ICOT) — which matters given
what the audit turned up. MeCab has **no licence file at all**; adopting it would
knowingly repeat the pykakasi mistake. Sudachi needs a JVM and its Python binding
was archived in 2022. IPADIC being from 2007 is Janome's real weakness and the
reason to revisit later.

**Everything runs at build time.** The app reads columns; no analyser ships in the
bundle.

---

## Phase 0 — Rename `scripts/` to `tools/`

First because it only gets harder. Every phase below edits files in that tree, so
renaming afterwards means rebasing a rename across in-flight work.

The name undersells the contents — `gen_design_reference.dart` is a Dart program,
`content_pipeline/` is a build system, `sonar/` is a docker-compose setup. `tools/`
is the usual convention for developer tooling.

- [ ] `git mv scripts tools`
- [ ] Rewrite **73 references** across `.md`, `.yml`, `.dart`, `.sh` and `.py`
- [ ] Verify CI, `build_design_reference.sh` and `widget_inventory.py` — the two
      generators resolve their own paths relative to this tree

Mechanical and low risk, but it buys tidiness and nothing else. Skip it if the
name does not bother you; do not do it halfway through Phase 4.

---

## Phase 1 — Stable vocabulary ids (prerequisite, do not skip)

`srs_cards` keys on `(item_type, item_id)` where `item_id` is
`vocabulary_entries.id` — an `AUTOINCREMENT` rowid assigned in insertion order.
`user_data_preservation.dart` copies those rows across a content refresh by that
key.

**So changing the roster silently repoints every user's vocabulary progress at a
different word.** Not lost — worse: wrong, and undetectably so.

JMdict entries carry stable unique ids (`ent_seq`, e.g. `1000000`) whose whole
purpose is surviving releases. Key vocabulary on those.

- [ ] Add `jmdict_id` to `vocabulary_entries`, populated by the pipeline
- [ ] Drift migration mapping existing `srs_cards.item_id` → the new id, via the
      current `(word, reading)` pair
- [ ] Preserve `progress_entries` the same way — same keying problem
- [ ] Ship this **alone**, verify progress survives, and only then touch the roster

This is the only step with a risk of data loss. Everything after it is additive.

---

## Phase 2 — Replace the roster and the level

- [ ] Roster from JMdict `common` entries. 22 610 candidates against today's 8 013
- [ ] Difficulty from the highest school grade among a word's kanji, with
      non-jōyō above grade 8 and kana-only at the bottom
- [ ] Tier ordering must be correct: kana → grades 1-6 → grade 8 (secondary) →
      grade 9 (jinmeiyō) → unlisted. A probe got 7-8-9 out of order; the concept
      held but the implementation must not
- [ ] Sanity check: 今日は must land with お母さん (今 is grade 2, 日 is grade 1)

**Open decisions — yours, not technical:**

- **Level naming.** "N5" is a promise learners recognise and search for; "Grade 2"
  is not. Mapping tiers onto N5–N1 names claims a JLPT alignment nobody verified.
  Picking honest names costs recognisability.
- **Roster size.** 22 610 is 2.8× today and includes アメリカ合衆国 and シーア派.
  Common is not the same as worth teaching. Needs a cut-off, or hand curation.

---

## Phase 3 — Sentence difficulty, precomputed

Today `sentences` has no difficulty column at all. A sentence inherits the level
of whichever word it was found by, so one mislabelled word drags its examples with
it.

- [ ] Add `sentences.difficulty`, computed in the pipeline
- [ ] Weight **length** and **word rarity** above kanji grade. The app already
      renders furigana, so a hard kanji costs a learner far less than it looks —
      grade alone calls 誰？ hard and a colloquial 〜って sentence easy
- [ ] Judge it by eye on the real corpus before committing: print the ten easiest
      and ten hardest and see whether they read that way

Grammar is the axis nothing currently measures, and it is the one that actually
makes a sentence hard. Phase 4 is what makes it measurable.

---

## Phase 4 — Janome in the pipeline

- [ ] Add `scripts/content_pipeline/requirements.txt` (absent entirely today — a
      fresh clone cannot run the pipeline) pinning Janome and pykakasi
- [ ] **Replace pykakasi for furigana.** pykakasi segments without grammatical
      context, so it cannot reliably tell 今日 = きょう from こんにち, or
      行った = いった from おこなった. Every furigana annotation in 20 143 sentences
      rests on that. Compare both over the same corpus before switching
- [ ] **Store token boundaries per sentence.** This is what unlocks Phase 5
- [ ] **Fix the substring match.** `build_content_db.py` uses `if word in text`,
      so 今日 matches inside 今日は and any word inside a compound. Token matching
      makes every sentence exercise correct rather than approximately correct
- [ ] Feed clause count and conjugation depth into the Phase 3 score and re-judge

Dropping pykakasi also retires the GPL question in `ATTRIBUTION_AUDIT.md`.

---

## Phase 5 — In-app dictionary and sentence analyser

The feature that needs all of the above.

- [ ] **Tap a word in a sentence → its dictionary entry.** Needs the token
      boundaries from Phase 4. Highest-value feature on this list for a reading app
- [ ] **A real dictionary lookup**, not just the taught roster. Today only the
      vocabulary rows exist in the DB; a dictionary means storing far more of
      JMdict's 217 768 entries
- [ ] **Blank any token** in a cloze, not only the word the sentence was found by —
      several exercises from one sentence, including particles and conjugations
- [ ] **Search by base form**, so 食べる finds 食べました
- [ ] **"Sentences you can read"** — given the user's known words, surface
      sentences where everything but one word is familiar. The sentence-mining
      workflow, impossible without segmentation

**Constraint:** the DB is already 22 MB (53 406 translation rows, 20 143
sentences, and the kanji SVGs). A fuller dictionary grows the shipped asset and
the copy-on-first-run. Needs a size budget before Phase 5 starts.

---

## Where the Python lives, and why it does not reach the app

```
scripts/content_pipeline/   Python, runs on a developer machine only
        ↓  produces
manabi_do_content.db        committed to git
        ↓  bundled as a Flutter asset
the app                     never runs Python
```

CI never touches Python — no `pip`, no `python`, no reference to the pipeline in
any workflow. It builds Flutter against the committed DB. So the analyser choice
costs nothing in app size, runtime or CI, does not belong on the in-app licences
page, and can be swapped freely.

The exception is **generated content**. pykakasi is not shipped but the furigana it
produced is, sitting in `sentences.furigana` inside the committed DB. That is the
one thing crossing from build time into what users receive, and the reason the GPL
question in `ATTRIBUTION_AUDIT.md` is not simply answered by "it is only a build
tool".

`requirements.txt` belongs in `scripts/content_pipeline/`, not the repo root: that
is the only directory with third-party Python deps. `scripts/design/
widget_inventory.py` is pure stdlib.

---


## Sequencing

Phase 1 → 2 → 3 can ship independently and each is useful alone. Phase 4 improves
3 and is a prerequisite for 5. Phase 5 is a feature project, not a data one.

Order: **Phase 0, then the `ATTRIBUTION_AUDIT.md` fixes, then Phase 1 onward.**

The attribution work is unrelated to everything else, cheap, and one item (fonts)
is a licence obligation rather than a courtesy — so it goes early. But it lands
*after* Phase 0, because one of its steps creates
`scripts/content_pipeline/requirements.txt`, and Phase 0 moves that directory.

Note that removing a dependency does not retire its attribution:

- **Fonts** are not being replaced; the OFL obligation is unaffected.
- **Waller** is still owed after Phase 2, because `davidluzgouveia/kanji-data` is
  his lists too and stays. Only the reason narrows.
- **pykakasi** clears once Janome ships *and* the DB is rebuilt — Phase 4, weeks
  out. Every release until then contains its output.
- Releases already published were built from both without credit. Removing the
  dependency later does not license what already shipped.

---

## Not in scope

Grammar exercises (v1 checklist item 1) become far cheaper once Phase 4 lands,
since tokens plus base forms let them be generated rather than hand-authored. Worth
revisiting then, not now.
