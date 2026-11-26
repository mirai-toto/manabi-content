"""Background jobs: pipeline scripts run one after another, their output kept
line by line for the job page. One job at a time, because every script
rewrites db/ and two at once would race."""

import codecs
import itertools
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from office.state import ROOT

HISTORY = 20


@dataclass
class Job:
    id: int
    title: str
    commands: list[list[str]]
    status: str = "running"
    """running, ok or failed."""
    lines: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    finished: float | None = None

    @property
    def seconds(self) -> int:
        return int((self.finished or time.time()) - self.started)


_jobs: dict[int, Job] = {}
_ids = itertools.count(1)
_lock = threading.Lock()


class Busy(Exception):
    """Raised when a job is already running."""


def running() -> Job | None:
    return next((job for job in _jobs.values() if job.status == "running"), None)


def get(job_id: int) -> Job | None:
    return _jobs.get(job_id)


def recent() -> list[Job]:
    return sorted(_jobs.values(), key=lambda job: -job.id)


def python(script: str, *args: str) -> list[str]:
    """A pipeline or tools script, run with this interpreter, unbuffered."""
    return [sys.executable, "-u", script, *args]


def start(title: str, commands: list[list[str]]) -> Job:
    with _lock:
        if running():
            raise Busy(running().title)
        job = Job(next(_ids), title, commands)
        _jobs[job.id] = job
        for old in sorted(_jobs)[:-HISTORY]:
            del _jobs[old]
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return job


def _run(job: Job) -> None:
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    try:
        for command in job.commands:
            job.lines.append(f"$ {' '.join(_short(part) for part in command)}")
            process = subprocess.Popen(
                command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            assert process.stdout is not None
            _read(process.stdout, job.lines)
            if process.wait() != 0:
                job.lines.append(f"✗ exited with {process.returncode}; the remaining steps did not run")
                job.status = "failed"
                return
        job.status = "ok"
    except OSError as error:
        job.lines.append(f"✗ {error}")
        job.status = "failed"
    finally:
        job.finished = time.time()


def _read(stream, lines: list[str]) -> None:
    """Append output to `lines` as a terminal would show it: text ending in a
    carriage return, a download's progress, is rewritten by what follows."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    buffer = ""
    rewritable = False
    while chunk := stream.read1(4096):
        buffer += decoder.decode(chunk)
        while True:
            cuts = [i for i in (buffer.find("\n"), buffer.find("\r")) if i != -1]
            if not cuts:
                break
            cut = min(cuts)
            text, ending, buffer = buffer[:cut], buffer[cut], buffer[cut + 1:]
            if ending == "\r":
                if text:
                    if rewritable:
                        lines[-1] = text
                    else:
                        lines.append(text)
                    rewritable = True
            else:
                if rewritable:
                    if text:
                        lines[-1] = text
                else:
                    lines.append(text)
                rewritable = False
    if buffer:
        lines.append(buffer)


def _short(part: str) -> str:
    return "python" if part == sys.executable else part
