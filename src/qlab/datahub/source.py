"""The download source: configuration, URLs, HTTP with retries, and the data index."""
from __future__ import annotations

import http.client
import json
import re
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from qlab.paths import LOCAL_SETTINGS

KEY_RE = re.compile(r"[A-Za-z0-9._-]+")
INDEX_VERSION = 2
ATTEMPTS = 4
BACKOFF_S = 1.0
TIMEOUT_S = 60
RETRY_STATUS = (408, 416, 429)
SERVER_ERROR = 500
T = TypeVar("T")


def check_key(key: str) -> str:
    """Return the key if it is safe to use in a URL and a file name."""
    if not KEY_RE.fullmatch(key) or key in (".", ".."):
        raise ValueError(f"Unsafe market key: {key!r}")
    return key


@dataclass(frozen=True)
class Source:
    """Where the data comes from (configs/source.toml)."""

    base_url: str
    repo: str
    tag_prefix: str
    meta_tag: str
    catalog_path: str

    def release_url(self, tag: str, file: str) -> str:
        return f"{self.base_url}/{self.repo}/releases/download/{tag}/{file}"

    def index_url(self) -> str:
        return self.release_url(self.meta_tag, "index.json")

    def catalog_url(self) -> str:
        return f"{self.base_url}/{self.repo}/{self.catalog_path}"

    def year_url(self, key: str, year: int, side: str) -> str:
        check_key(key)
        return self.release_url(f"{self.tag_prefix}{key}", f"{key}_{year}_{side}.csv.gz")


def load_source(root: Path) -> Source:
    """configs/source.toml; `source_repo` in .ql_local.toml replaces the repository."""
    with (root / "configs" / "source.toml").open("rb") as fh:
        values = tomllib.load(fh)["source"]
    local = root / LOCAL_SETTINGS
    if local.is_file():
        with local.open("rb") as fh:
            values["repo"] = tomllib.load(fh).get("source_repo", values["repo"])
    return Source(**values)


def with_retries(action: Callable[[], T], attempts: int = ATTEMPTS, delay: float = BACKOFF_S) -> T:
    """Run a network action; retry errors and busy servers with exponential backoff."""
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except (OSError, http.client.HTTPException) as error:
            permanent = (isinstance(error, urllib.error.HTTPError)
                         and error.code < SERVER_ERROR and error.code not in RETRY_STATUS)
            if permanent or attempt == attempts:
                raise
        time.sleep(delay * 2 ** (attempt - 1))
    raise ValueError("attempts must be at least 1")


def fetch(url: str, attempts: int = ATTEMPTS, delay: float = BACKOFF_S) -> bytes:
    """GET a URL and return the whole body."""

    def get() -> bytes:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:
            return response.read()

    return with_retries(get, attempts, delay)


def fetch_json(url: str, delay: float = BACKOFF_S) -> dict:
    return json.loads(fetch(url, delay=delay))


@dataclass(frozen=True)
class YearData:
    """Download sizes (the index's b and a are file bytes, not rows) and update date of one year."""

    bid_bytes: int
    ask_bytes: int
    updated: str


@dataclass(frozen=True)
class Index:
    """Parsed index.json: what data exists."""

    generated: str
    markets: dict[str, dict[int, YearData]]

    def years(self, key: str, from_year: int | None = None) -> dict[int, YearData]:
        """Years of one market that have data, oldest first."""
        return {
            year: data
            for year, data in sorted(self.markets.get(key, {}).items())
            if (data.bid_bytes or data.ask_bytes) and (from_year is None or year >= from_year)
        }


def parse_index(raw: dict) -> Index:
    if raw.get("v") != INDEX_VERSION:
        raise ValueError(f"Unsupported index version {raw.get('v')!r}, expected {INDEX_VERSION}")
    markets = {
        key: {
            int(y): YearData(int(b), int(a), str(u))
            for y, b, a, u in zip(item["y"], item["b"], item["a"], item["u"], strict=True)
        }
        for key, item in raw["m"].items()
    }
    return Index(str(raw["gen"]), markets)
