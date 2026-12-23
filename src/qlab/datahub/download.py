"""Resumable, verified downloads of the yearly .csv.gz files."""
from __future__ import annotations

import gzip
import urllib.error
import urllib.request
import zlib
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from qlab.datahub.source import ATTEMPTS, BACKOFF_S, TIMEOUT_S, with_retries

CHUNK_BYTES = 1 << 20
WORKERS = 6
RESUMED = 206
RANGE_NOT_SATISFIABLE = 416


@dataclass(frozen=True)
class Job:
    url: str
    target: Path
    expected_bytes: int  # size listed in the index


class Monitor:
    """Receives download progress; a subclass may block (pause) or raise (cancel)."""

    def advance(self, size: int) -> None:
        """`size` more bytes are on disk."""

    def finished(self, job: Job) -> None:
        """One file is complete and verified."""


def gzip_ok(path: Path) -> bool:
    """True when the whole gzip stream can be read and its checksum matches."""
    try:
        with gzip.open(path, "rb") as fh:
            while fh.read(CHUNK_BYTES):
                pass
    except (OSError, EOFError, zlib.error):
        return False
    return True


def _transfer(url: str, part: Path, monitor: Monitor) -> None:
    """Fetch into `part`, continuing where an earlier attempt stopped."""
    have = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            resumed = response.status == RESUMED
            length = response.headers.get("Content-Length")
            with part.open("ab" if resumed else "wb") as fh:
                if resumed:
                    monitor.advance(have)
                while chunk := response.read(CHUNK_BYTES):
                    fh.write(chunk)
                    monitor.advance(len(chunk))
    except urllib.error.HTTPError as error:
        if error.code == RANGE_NOT_SATISFIABLE:
            part.unlink(missing_ok=True)
        raise
    if length is not None and part.stat().st_size != (have if resumed else 0) + int(length):
        raise ConnectionError(f"Incomplete download: {url}")


def download(job: Job, attempts: int = ATTEMPTS, delay: float = BACKOFF_S,
             monitor: Monitor = Monitor()) -> Path:
    """Return the verified file, reusing a cached copy of the listed size."""
    target = job.target
    if target.exists() and target.stat().st_size == job.expected_bytes and gzip_ok(target):
        monitor.advance(job.expected_bytes)
        monitor.finished(job)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{target.name}.part")

    def attempt() -> Path:
        _transfer(job.url, part, monitor)
        if not gzip_ok(part):
            part.unlink()
            raise OSError(f"Damaged gzip file: {job.url}")
        part.replace(target)
        monitor.finished(job)
        return target

    return with_retries(attempt, attempts, delay)


def download_all(jobs: Sequence[Job], workers: int = WORKERS, delay: float = BACKOFF_S,
                 monitor: Monitor = Monitor()) -> list[Path]:
    """Download several files at once; the first error is raised."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda job: download(job, delay=delay, monitor=monitor), jobs))
