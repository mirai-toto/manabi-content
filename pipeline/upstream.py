"""Whether a source has something newer than its pin, without downloading it.

A versioned source (jmdict-simplified, kanji-data, KanjiVG) is asked for its
latest version. An unversioned one (raw JMdict, KANJIDIC2, Tatoeba, BCCWJ)
serves only its latest file, so its Last-Modified date is compared with the
day the pin was fetched.

EDRDG rebuilds raw JMdict and KANJIDIC2 every night, and each build stamps its
date inside the file, so neither the date nor a plain checksum says whether
anything changed. Those two are small enough to download: their content,
without the stamp, is compared with the cached file's.
"""

import gzip
import hashlib
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path

import fetch

ROOT = Path(__file__).resolve().parent.parent

VERSIONED: frozenset[str] = frozenset({"jmdict/json", "kanji_data/json", "kanjivg/main_zip"})


@dataclass(frozen=True)
class Retrieval:
    label: str
    how: str
    """How the file is downloaded and how a newer one is found."""


RETRIEVAL: dict[str, Retrieval] = {
    "jmdict/json": Retrieval("GitHub release", "A release asset; the GitHub API names the latest release."),
    "kanjivg/main_zip": Retrieval("GitHub release", "A release asset; the GitHub API names the latest release."),
    "kanji_data/json": Retrieval("GitHub raw file", "The file at a pinned commit; the GitHub API names the latest commit."),
    "jmdict/raw_xml": Retrieval("FTP mirror", "EDRDG's latest file, no versions; its Last-Modified date tells if it changed."),
    "kanjidic2/xml_gz": Retrieval("Website file", "EDRDG's latest file, no versions; its Last-Modified date tells if it changed."),
    "tatoeba/sentences": Retrieval("Weekly export", "Tatoeba's latest export, no versions; its Last-Modified date tells if it changed."),
    "tatoeba/links": Retrieval("Weekly export", "Tatoeba's latest export, no versions; its Last-Modified date tells if it changed."),
    "tatoeba/jpn_indices": Retrieval("Weekly export", "Tatoeba's latest export, no versions; its Last-Modified date tells if it changed."),
    "bccwj/main_goihyo": Retrieval("Website file", "NINJAL's fixed 2011 word list; its Last-Modified date tells if it changed."),
}


@dataclass(frozen=True)
class Upstream:
    key: str
    latest: str
    """The newest version, or the upstream file's date."""
    newer: bool | None
    """None when the check failed."""
    error: str = ""


@dataclass(frozen=True)
class CheckRun:
    results: dict[str, Upstream]
    at: float


_last: CheckRun | None = None


def last() -> CheckRun | None:
    return _last


def _modified(url: str) -> str:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "manabi-content"})
    with urllib.request.urlopen(request, timeout=20) as response:
        header = response.headers.get("Last-Modified")
    if not header:
        raise ValueError("no Last-Modified header")
    return parsedate_to_datetime(header).date().isoformat()


# Rebuilt nightly with the build date inside; compared by content instead.
NIGHTLY: frozenset[str] = frozenset({"jmdict/raw_xml", "kanjidic2/xml_gz"})
STAMP = re.compile(rb"^.*(JMdict created:|<date_of_creation>|<database_version>).*$\n?", re.MULTILINE)


def _content_hash(data: bytes) -> str:
    """The checksum of a file's content without its build stamp."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return hashlib.sha256(STAMP.sub(b"", data)).hexdigest()


def _changed(key: str, url: str) -> bool | None:
    """Whether the upstream file differs from the cached one beyond its build
    stamp. None when nothing is cached to compare with."""
    path = ROOT / fetch.DOWNLOADS[key].path
    if not path.exists():
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "manabi-content"})
    with urllib.request.urlopen(request, timeout=120) as response:
        upstream = response.read()
    return _content_hash(upstream) != _content_hash(path.read_bytes())


def _check(key: str, entry: dict[str, str]) -> Upstream:
    try:
        if key in VERSIONED:
            latest = fetch.DOWNLOADS[key].latest()[0]
            return Upstream(key, latest, latest != entry["version"])
        modified = _modified(entry["url"])
        newer = modified > entry.get("fetched", "")
        if newer and key in NIGHTLY:
            changed = _changed(key, entry["url"])
            if changed is not None:
                return Upstream(key, modified if changed else f"{modified}, same content", changed)
        return Upstream(key, modified, newer)
    except Exception as error:  # a network failure is a result to show, not a crash
        return Upstream(key, "", None, str(error)[:120])


def check() -> CheckRun:
    """Ask every source, in parallel, and remember the answer."""
    global _last
    lock = fetch.load_lock()
    with ThreadPoolExecutor(max_workers=len(lock)) as pool:
        results = dict(zip(lock, pool.map(lambda key: _check(key, lock[key]), lock)))
    _last = CheckRun(results, time.time())
    return _last
