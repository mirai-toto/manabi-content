# Pipeline hygiene

What is left of the October 2026 cleanup notes. Checked 2026-11-04; everything
that had been done was removed rather than ticked.

- [ ] **`gen_translations.py` is redundant.** `sync_content.py` already writes
      every language, and this script's own language map is older, so running
      `--translations` narrows the set rather than widening it. Deleting it
      removes 162 lines and one way to get a worse result.
- [ ] **No `pipeline/__init__.py`**, so `python3 -m pipeline.x` fails. Every
      script is run by path instead.
- [ ] **Language sets and level lists are declared more than once.** One
      `langs.py` would hold them.
- [ ] **Silent drops are counted, not listed.** `sync_content.py` reports how
      many entries it skipped for want of a meaning or a usable form, but never
      which, so a systematic loss looks like a number that happens to be large.

Two items from the original notes were dropped rather than carried over: the
inverted sentence index landed as the Janome rewrite in schema 27, and renaming
`scripts/` to `tools/` in the app repo was never worth 73 reference changes.
