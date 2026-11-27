#!/usr/bin/env python3
"""Download the sources, pinned by `sources.lock`.

Every file in `data/` is checked against the checksum recorded in
`sources.lock`, so a source cannot change underneath the pipeline. Before this,
a cache miss quietly fetched whatever upstream served that day, and nothing
recorded which JMdict or Tatoeba a database was built from.

Run from the repo root:
    python3 pipeline/fetch.py                     # fetch what is missing, verify everything
    python3 pipeline/fetch.py --upgrade           # take the latest of every source
    python3 pipeline/fetch.py --upgrade tatoeba   # just one source
    python3 pipeline/fetch.py --upgrade tatoeba/links   # or one of its files
    python3 pipeline/fetch.py --check             # which sources have something newer

A source paused in content/sources.json (see tools/pause_source.py) is skipped
by all three, and asking for its file fails.

A normal run never changes the lock. Taking a newer source is an upgrade:
deliberate, and visible as a diff of `sources.lock`.

Four sources publish no fixed versions (raw JMdict, KANJIDIC2 and Tatoeba
serve only their latest file; BCCWJ never changes). For those the lock holds a
checksum alone, and once upstream moves on, the locked file can no longer be
downloaded again: a fresh clone has to upgrade. That is accepted, because the
committed database already holds what they gave us.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date
from typing import Callable

from sources import SWITCHES_PATH, download_url, is_paused

LOCK_PATH = "sources.lock"
DATA_DIR = "data"


@dataclass(frozen=True)
class Download:
    """One file in `data/` and how to get it.

    `latest` resolves the newest upstream version to (version, url); it is only
    called on an upgrade. `unpack` turns the downloaded bytes into what is
    cached, and the checksum is taken on the cached file.
    """

    path: str
    latest: Callable[[], tuple[str, str]]
    unpack: Callable[[bytes], bytes] = lambda raw: raw


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "manabi-content/fetch"})
    with urllib.request.urlopen(req, timeout=300) as r:
        total = int(r.headers.get("Content-Length", 0))
        buf = io.BytesIO()
        done = 0
        while chunk := r.read(1 << 16):
            buf.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r    {done * 100 // total:3d}%  {done // 1024:,} KB ", end="", flush=True)
        print()
    return buf.getvalue()


def _github(key: str, name: str) -> dict:
    return json.loads(_get(download_url(key, name)))


def _unversioned(key: str, name: str) -> Callable[[], tuple[str, str]]:
    """A source with no versions: the version is the day it was fetched."""
    return lambda: (date.today().isoformat(), download_url(key, name))


def _jmdict_latest() -> tuple[str, str]:
    release = _github("jmdict", "release_api")
    url = next(
        a["browser_download_url"] for a in release["assets"]
        if a["name"].startswith("jmdict-all") and a["name"].endswith(".json.zip")
    )
    return release["tag_name"], url


def _kanji_data_latest() -> tuple[str, str]:
    sha: str = _github("kanji_data", "commits_api")["sha"]
    return sha, download_url("kanji_data", "json").format(ref=sha)


def _kanjivg_latest() -> tuple[str, str]:
    release = _github("kanjivg", "release_api")
    url = next(a["browser_download_url"] for a in release["assets"] if a["name"].endswith("-main.zip"))
    return release["tag_name"], url


def _unzip_json(raw: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        return zf.read(next(n for n in zf.namelist() if n.endswith(".json")))


DOWNLOADS: dict[str, Download] = {
    "jmdict/json": Download(f"{DATA_DIR}/jmdict.json", _jmdict_latest, _unzip_json),
    "jmdict/raw_xml": Download(f"{DATA_DIR}/jmdict_e.xml.gz", _unversioned("jmdict", "raw_xml")),
    "kanjidic2/xml_gz": Download(f"{DATA_DIR}/kanjidic2.xml", _unversioned("kanjidic2", "xml_gz"), gzip.decompress),
    "kanji_data/json": Download(f"{DATA_DIR}/kanji_data.json", _kanji_data_latest),
    "bccwj/main_goihyo": Download(f"{DATA_DIR}/bccwj_goihyo.zip", _unversioned("bccwj", "main_goihyo")),
    "tatoeba/sentences": Download(f"{DATA_DIR}/tatoeba/sentences.tar.bz2", _unversioned("tatoeba", "sentences")),
    "tatoeba/links": Download(f"{DATA_DIR}/tatoeba/links.tar.bz2", _unversioned("tatoeba", "links")),
    "tatoeba/jpn_indices": Download(f"{DATA_DIR}/tatoeba/jpn_indices.tar.bz2", _unversioned("tatoeba", "jpn_indices")),
    "kanjivg/main_zip": Download(f"{DATA_DIR}/kanjivg-main.zip", _kanjivg_latest),
}
"""Every cached file. The key is `<source>/<download>` from `sources.py`."""

def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_lock() -> dict[str, dict[str, str]]:
    if not os.path.exists(LOCK_PATH):
        return {}
    with open(LOCK_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_lock(lock: dict[str, dict[str, str]]) -> None:
    with open(LOCK_PATH, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(lock.items())), f, indent=2)
        f.write("\n")


def _download_to(download: Download, url: str) -> None:
    print(f"  ↓ {url}")
    data = download.unpack(_get(url))
    os.makedirs(os.path.dirname(download.path), exist_ok=True)
    tmp = download.path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, download.path)


def ensure(key: str) -> str:
    """The cached path of a download, fetched if missing, always verified.

    Fails when the source is not in the lock, or when the file does not match
    its checksum: either the cache was touched, or upstream now serves a
    different file than the one locked.
    """
    if is_paused(key.split("/")[0]):
        raise SystemExit(f"fetch: {key.split('/')[0]} is paused in {SWITCHES_PATH}; nothing may read it")
    download = DOWNLOADS[key]
    entry = load_lock().get(key)
    if entry is None:
        raise SystemExit(
            f"fetch: {key} is not in {LOCK_PATH}. "
            f"Run: python3 pipeline/fetch.py --upgrade {key.split('/')[0]}"
        )
    if not os.path.exists(download.path):
        _download_to(download, entry["url"])
    actual = _sha256(download.path)
    if actual != entry["sha256"]:
        raise SystemExit(
            f"fetch: {download.path} does not match {LOCK_PATH} "
            f"({key} {entry['version']}).\n"
            f"  locked  {entry['sha256']}\n"
            f"  found   {actual}\n"
            f"Upstream has probably published a new version. To take it, run "
            f"python3 pipeline/fetch.py --upgrade {key.split('/')[0]} and review "
            f"the change to {LOCK_PATH}."
        )
    print(f"  ✓ {key} {entry['version']}")
    return download.path


def upgrade(sources: set[str]) -> None:
    lock = load_lock()
    for key, download in DOWNLOADS.items():
        if sources and key.split("/")[0] not in sources and key not in sources:
            continue
        if is_paused(key.split("/")[0]):
            print(f"  paused, not upgraded: {key}")
            continue
        version, url = download.latest()
        _download_to(download, url)
        old = lock.get(key, {}).get("sha256")
        lock[key] = {
            "version": version,
            "url": url,
            "sha256": _sha256(download.path),
            "fetched": date.today().isoformat(),
        }
        print(f"  {'unchanged' if old == lock[key]['sha256'] else 'updated'}: {key} {version}")
    save_lock(lock)


def check() -> None:
    """Print each source's pin beside what upstream has now (pipeline/upstream.py)."""
    import upstream  # it imports this module, so not at the top

    lock = load_lock()
    results = upstream.check().results
    width = max(len(key) for key in results)

    def short(text: str) -> str:
        return text if len(text) <= 22 else text[:21] + "…"

    for key, result in results.items():
        pinned = short(lock[key].get("version") or lock[key].get("fetched", ""))
        if is_paused(key.split("/")[0]):
            print(f"  {key:<{width}}  pinned {pinned:<22}  paused, not synced")
            continue
        if result.newer is None:
            verdict = f"check failed: {result.error}" if result.error else "nothing cached to compare"
        else:
            verdict = f"newer: {short(result.latest)}" if result.newer else f"up to date ({short(result.latest)})"
        print(f"  {key:<{width}}  pinned {pinned:<22}  {verdict}")
    newer = sorted({key.split('/')[0] for key, result in results.items()
                    if result.newer and not is_paused(key.split('/')[0])})
    if newer:
        print(f"Upgrade with: python3 pipeline/fetch.py --upgrade {' '.join(newer)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and verify the pinned sources.")
    parser.add_argument(
        "--upgrade",
        nargs="*",
        metavar="SOURCE",
        help="take the latest version of these sources (all when none given) and rewrite the lock",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="say which sources have something newer than their pin, without changing anything",
    )
    args = parser.parse_args()

    if args.check:
        check()
        return
    if args.upgrade is not None:
        known = {key.split("/")[0] for key in DOWNLOADS} | set(DOWNLOADS)
        unknown = set(args.upgrade) - known
        if unknown:
            sys.exit(f"fetch: unknown source {', '.join(sorted(unknown))}; known: {', '.join(sorted(known))}")
        upgrade(set(args.upgrade))
        return

    for key in DOWNLOADS:
        if is_paused(key.split("/")[0]):
            print(f"  paused: {key}")
        else:
            ensure(key)


if __name__ == "__main__":
    main()
