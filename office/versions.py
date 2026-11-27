"""The Versions page: what changed since the last commit, committing it,
reverting it, and the release history. Only the content paths are ever
staged, committed or reverted; code changes are left alone."""

import re
import subprocess
import sys
from dataclasses import dataclass

from markupsafe import Markup, escape

from office.state import ROOT

CONTENT_PATHS: list[str] = ["db", "content", "sources.lock", "schema"]

# @commitlint/config-conventional, as CI runs it.
TYPES: tuple[str, ...] = (
    "build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor", "revert", "style", "test",
)
HEADER = re.compile(r"^(?P<type>[a-z]+)(\((?P<scope>[^()]+)\))?!?: (?P<subject>.+)$")


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


@dataclass(frozen=True)
class Change:
    status: str
    path: str


def changes() -> list[Change]:
    out = _git("status", "--porcelain", "--untracked-files=all", "--", *CONTENT_PATHS).stdout
    return [Change(line[:2].strip(), line[3:]) for line in out.splitlines() if line.strip()]


def diff_report() -> Markup:
    """tools/diff.py on HEAD against the working database, as HTML."""
    out = subprocess.run(
        [sys.executable, "tools/diff.py"], cwd=ROOT, capture_output=True, text=True
    ).stdout
    return render(out)


def _inline(text: str) -> str:
    """Escape, then show `code` and **bold** as HTML."""
    html = str(escape(text))
    html = re.sub(r"`([^`]*)`", r"<code>\1</code>", html)
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", html)


def render(markdown: str) -> Markup:
    """The small Markdown subset tools/diff.py writes: headings, bold lines,
    bullets and tables."""
    html: list[str] = []
    table: list[list[str]] = []
    bullets: list[str] = []

    def flush() -> None:
        if bullets:
            html.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
            bullets.clear()
        if table:
            head, *body = [row for row in table if not set("".join(row)) <= set("-: ")]
            body = [row for row in body if row[-1] != "-"]  # unchanged tables say nothing

            def cells(row: list[str], tag: str) -> str:
                return "".join(f"<{tag}>{_inline(c)}</{tag}>" for c in row)

            if not body:
                table.clear()
                return
            html.append(
                f"<table><thead><tr>{cells(head, 'th')}</tr></thead><tbody>"
                + "".join(f"<tr>{cells(row, 'td')}</tr>" for row in body)
                + "</tbody></table>"
            )
            table.clear()

    for line in markdown.splitlines():
        if line.startswith("|"):
            if bullets:
                flush()
            table.append([cell.strip() for cell in line.strip().strip("|").split("|")])
            continue
        if line.startswith("- "):
            if table:
                flush()
            bullets.append(_inline(line[2:]))
            continue
        flush()
        if line.startswith("# ") or line.startswith("`"):
            continue  # the page has its own title; the compared files are temporary
        if line.startswith("## "):
            html.append(f"<h3>{_inline(line[3:])}</h3>")
        elif line.strip():
            html.append(f"<p>{_inline(line)}</p>")
    flush()
    return Markup("\n".join(html))


def check_message(message: str) -> str:
    """Why commitlint would reject `message`, or "" when it would pass."""
    header = message.strip().splitlines()[0] if message.strip() else ""
    match = HEADER.match(header)
    if not match:
        return "Use type(scope): subject, e.g. feat(curriculum): add めっちゃ to level 5"
    if match["type"] not in TYPES:
        return f"Unknown type {match['type']}; use one of {', '.join(TYPES)}"
    if len(header) > 100:
        return f"The header is {len(header)} characters; commitlint allows 100"
    subject = match["subject"]
    if subject[0].isupper():
        return "Start the subject in lower case"
    if subject.endswith("."):
        return "Drop the full stop at the end"
    return ""


def commit(message: str) -> tuple[bool, str]:
    """Commit the content paths only, whatever else is staged."""
    _git("add", "--all", "--", *CONTENT_PATHS)
    result = _git("commit", "-m", message.strip(), "--", *CONTENT_PATHS)
    return result.returncode == 0, (result.stdout + result.stderr).strip()


def revert() -> list[str]:
    """Put the content paths back as committed. Returns what it did."""
    before = changes()
    _git("restore", "--source=HEAD", "--staged", "--worktree", "--", *CONTENT_PATHS)
    _git("clean", "-fd", "--", *CONTENT_PATHS)
    return [f"{c.status} {c.path}" for c in before]


@dataclass(frozen=True)
class Entry:
    name: str
    date: str
    subject: str


def releases() -> list[Entry]:
    out = _git("for-each-ref", "refs/tags/v*.*", "--sort=-creatordate",
               "--format=%(refname:short)|%(creatordate:short)|%(subject)").stdout
    return [Entry(*line.split("|", 2)) for line in out.splitlines() if line.count("|") >= 2]


def history() -> list[Entry]:
    out = _git("log", "-n", "15", "--format=%h|%cs|%s", "--", *CONTENT_PATHS).stdout
    return [Entry(*line.split("|", 2)) for line in out.splitlines()]


def repository_url() -> str:
    url = _git("remote", "get-url", "origin").stdout.strip()
    match = re.search(r"github\.com[:/](.+?)(\.git)?$", url)
    return f"https://github.com/{match.group(1)}" if match else ""
