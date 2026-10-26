# Cleanup and release state

Working notes, 2026-10-26. Two repos: `manabi-do` (app), `manabi-content` (pipeline + data).

---

## Release pipeline — done and working

- `manabi-content` is private, pushed, 3 commits.
- Release `v22.1` is published. Assets: the 21.7 MB database and its sha256.
- Workflow runs on a `v<schema>.<revision>` tag. First run took 4m5s.
- It refuses: a tag whose schema differs from `schema/version.txt`, a stale `ATTRIBUTION.md`, an empty build.
- It builds committed content only. No `--sync`, so a release cannot ship unreviewed data.
- No PAT needed. It uses the built-in token.
- `scripts/content/fetch_content.sh` + `manabi_do/content.lock` work. Checksum verified against the release.

**Cut a release when** the schema changes, or the content changes and users should get it. Never for local iteration — `dist/` is gitignored.

**Open:** Tatoeba is downloaded live on every build, so the same commit gives different output on different days. CI counted 20,144 sentences, local counted 20,143. A tag does not yet identify fixed content.

---

## 1. Real bugs

- [ ] `sync_content.py:60` maps JMdict language `nld`. JMdict uses `dut`. Dutch has never shipped. Confirmed: the file holds `dut`, and the data holds 8 locales with no `nl`.
- [ ] `sources.py:7-10` claims the download sites read the registry. They do not. `get()` is dead. Wire the URLs in `sync_content.py:46-49`, `build_content_db.py:141-142` and `download_kanjivg.py:12` through it.
- [ ] `generate.py:35` runs children with no `cwd`, against its own comment. Pass `cwd=ROOT`.
- [ ] `docs/03_database.md:198` gives Bluskyo the CC BY-SA 4.0 licence. It is MIT over Waller's CC BY.
- [ ] `build_content_db.py:54` turns ー (U+30FC) into ゜. Real, but no furigana failure reproduced. Low priority.

## 2. Leaked or dead files in the app repo

- [ ] Untrack `manabi_do/web/drift_worker.js.deps` — 800 lines of `/home/wsluser/` paths.
- [ ] Untrack `manabi_do/web/drift_worker.js.map` — 496 KB build output. Keep `drift_worker.js`, the app loads it.
- [ ] `.claude/skills/run/SKILL.md:20` hardcodes `/home/wsluser/manabi-do/manabi_do`.
- [ ] `scripts/screenshot/screenshot_grammar_n5.js` is documented but nothing calls it.

## 3. Delete the duplicated pipeline

Two editable copies exist. Nothing in CI, Dart or tests reads `content/`.

- [ ] Rewrite `docker-compose.yml` — delete the `content` service (39-59) and `content-data` volume (84); fix comments at 21-27 and 61-66. **Only executable breakage.**
- [ ] `scripts/README.md` — drop the `content_pipeline/` tree block and the Content pipeline section; add `scripts/content/`.
- [ ] `docs/02_architecture.md:78-90, 186, 192`.
- [ ] `docs/03_database.md:24, 28, 142, 149, 200, 202, 288, 300`, and rewrite 204-219 — it promises content survives a DB loss via `content/`, which stops being true.
- [ ] `.gitignore:52` and `schema.drift:4` reference `tools/`, which never existed.
- [ ] Then `git rm -r content/ scripts/content_pipeline/`.
- [ ] Commit `scripts/content/fetch_content.sh` and `manabi_do/content.lock`. Fix the script header: it says the DB is untracked; it still is tracked.
- [ ] Move `VOCABULARY_PLAN.md`, `ATTRIBUTION_AUDIT.md`, `vocabulary_strategies.html` out of the app root.

## 4. Pipeline refactor — separate project, not cleanup

- [ ] Delete `gen_translations.py` (162 lines). `sync_content.py` already writes all languages, and its language map is older, so `--translations` narrows the set.
- [ ] One `langs.py` and one `jlpt.py`. Four language sets and three level lists exist today.
- [ ] One `fetch.py`. Three separate download helpers exist.
- [ ] Split into `sources/` — one module per source. Makes dropping Bluskyo and pykakasi a one-file change each.
- [ ] Replace `if word in text` with an inverted index plus a global claimed-sentence set. Fixes 3,434 duplicate rows and a billions-of-operations loop.
- [ ] Log every silent drop. 462 words vanish today with only a count, and `missing` is never written out.
- [ ] Add `pipeline/__init__.py`. `python3 -m pipeline.x` fails today.
- [ ] Add type annotations. Most module constants and locals in the four moved files have none.

## 5. Before the app stops tracking the database

- [ ] CI needs a fine-grained PAT with read access to `manabi-content`, as `GH_TOKEN`. Or make that repo public.
- [ ] Add the fetch step to `ci.yml`, `build-android.yml` and the docker-compose services. `flutter build` fails outright on a missing declared asset.
