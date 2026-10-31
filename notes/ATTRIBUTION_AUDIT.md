# Attribution & Dependency Audit

Working notes, 2026-09-27. Findings from tracing why こんにちは is filed under N1.
Not a doc to keep — fold the corrections into `docs/03_database.md` and delete this.

---

## Summary

Everything that merely *supplies raw material* is credited. Everything that
*decides* content or *generates* it is not.

| Source / tool | Role | Popularity | Licence | Credited |
| --- | --- | --- | --- | --- |
| JMdict (EDRDG, via `scriptin/jmdict-simplified`) | word meanings, readings, part of speech | institutional; export 394★ | CC BY-SA 4.0 | ✅ About |
| KANJIDIC2 (EDRDG) | kanji readings and meanings | institutional | CC BY-SA 4.0 | ✅ About |
| Tatoeba | sentences and translations | institutional | CC BY 2.0 | ✅ About |
| KanjiVG (Ulrich Apel) | stroke-order SVG | 1 389★ | CC BY-SA 3.0 | ✅ About |
| 21 Dart packages | app runtime | — | various | ✅ `showLicensePage()` |
| **`davidluzgouveia/kanji-data`** | **which kanji exist, and at which level** | 237★ | MIT — data from Jonathan Waller, CC BY | ❌ |
| **`Bluskyo/JLPT_Vocabulary`** | **which words exist, and at which level** | 25★ | MIT — data from Jonathan Waller, CC BY | ❌ |
| **pykakasi 2.3.0** | **generates every furigana annotation** | — | **GPL-3.0-or-later** | ❌ and undeclared |
| **Inter, Noto Sans JP, Noto Color Emoji** | bundled fonts, 21 MB | — | **SIL OFL 1.1** | ❌ no licence text shipped |
| `google.svg`, `apple.svg` | sign-in logos | — | trademarks, brand guidelines | ⚠️ bundled, unused |

---

## 1. Fonts — SIL OFL licence text is not shipped

`manabi_do/assets/fonts/` holds three TTFs and no licence file. The OFL requires
the copyright notice and licence to travel with the font.

`showLicensePage()` does **not** cover these: `LicenseRegistry` collects pub
package licences only, not files under `assets/`.

**Fix:** add `assets/fonts/OFL.txt`, declare it in `pubspec.yaml`, and register it
with `LicenseRegistry.addLicense()` so it lands on the page that already exists.

---

## 2. Jonathan Waller — credited nowhere, and he decides the most

Both level sources trace to `tanos.co.uk`. Bluskyo's README states it: *"licenced
under Creative Commons 'BY' by Jonathan Waller."* `davidluzgouveia/kanji-data`
cites his lists too.

CC BY requires crediting the creator. He is the one input that decides **which
kanji and which words exist in the app and how hard they are**, and he is the only
data source with no in-app notice.

**Fix:** two notices in the About section, matching the existing four.

---

## 3. pykakasi — undeclared, uncredited, GPL

`scripts/content_pipeline/build_content_db.py:27,40` imports it; `_annotate()`
produces the `sentences.furigana` column for all 20 143 sentences.

- No `requirements.txt`, `pyproject.toml` or `Pipfile` anywhere. A fresh clone
  cannot run the pipeline, and nothing records which version produced the shipped
  furigana.
- GPL-3.0-or-later.

**Open question, needs a real answer.** Running a GPL tool does not normally make
its output GPL — compiling with gcc does not make your binary GPL. But pykakasi
embeds a dictionary, and the readings it emits are looked up from that dictionary
and copied into the shipped database. Whether `sentences.furigana` is therefore a
derivative of GPL data is arguable and was not decided here.

**Fix now:** add `requirements.txt` pinning the version, and credit it.
**Decide separately:** whether the furigana can ship as-is.

---

## 4. `docs/03_database.md` has Bluskyo's licence wrong

Line 198 puts `Bluskyo/JLPT_Vocabulary` in a row labelled CC BY-SA 4.0. That
licence belongs to JMdict, which shares the row. Bluskyo's repo is MIT and its
data is Waller's CC BY. The table's licence column describes the row, not each
source in it, so Bluskyo's actual terms were never recorded.

---

## Not an attribution issue, but found on the way

**こんにちは is N1 because Waller's list says so.** `sync_content.py` reads
`entry["level"]` verbatim; there is no defaulting or guessing. Bluskyo also lists
the same word twice at different levels — 今日は as N1, こんにちは as N3 — so it is
not internally consistent either.

**Sentences have no difficulty of their own.** `sentences` has no level column; a
sentence inherits the level of the vocabulary word it was found by. So a
mislabelled word drags its example sentence into the wrong level too.

**KANJIDIC2's measured difficulty is downloaded and discarded.** It carries
`grade` (Ministry of Education curriculum order) and `freq` (newspaper rank) for
every kanji. The pipeline keeps only readings and meanings. Scoring words by the
school grade of their kanji puts 今日は with お母さん immediately, with no
curation — 今 is grade 2, 日 is grade 1.

**Sentence matching is a substring test.** `build_content_db.py`: `if word in
text`. 今日 matches inside 今日は, and any word inside a longer compound.

**A morphological analyser would fix more than difficulty.** pykakasi segments
without grammatical context, so it cannot reliably tell 今日 = きょう from こんにち.
A real analyser (Janome, 917★, Apache-2.0, pure Python) would improve furigana
accuracy, enable tap-a-word lookup, and unblock the generated grammar exercises
that sit at the top of the v1 checklist. Build-time only; the app just reads
columns.
