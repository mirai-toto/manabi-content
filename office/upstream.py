"""Whether a source has something newer than its pin, without downloading it.

A versioned source (jmdict-simplified, kanji-data, KanjiVG) is asked for its
latest version. An unversioned one (raw JMdict, KANJIDIC2, Tatoeba, BCCWJ)
serves only its latest file, so its Last-Modified date is compared with the
day the pin was fetched.
"""

import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

from office.state import fetch

VERSIONED: frozenset[str] = frozenset({"jmdict/json", "kanji_data/json", "kanjivg/main_zip"})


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
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "manabi-content/office"})
    with urllib.request.urlopen(request, timeout=20) as response:
        header = response.headers.get("Last-Modified")
    if not header:
        raise ValueError("no Last-Modified header")
    return parsedate_to_datetime(header).date().isoformat()


def _check(key: str, entry: dict[str, str]) -> Upstream:
    try:
        if key in VERSIONED:
            latest = fetch.DOWNLOADS[key].latest()[0]
            return Upstream(key, latest, latest != entry["version"])
        modified = _modified(entry["url"])
        return Upstream(key, modified, modified > entry.get("fetched", ""))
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
