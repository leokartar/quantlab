"""data/manifest.json: what is installed and from which version of the source."""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from qlab.datahub.source import YearData

MANIFEST_FILE = "manifest.json"


@dataclass(frozen=True)
class Entry:
    """One installed market."""

    name: str
    asset_class: str
    years: dict[int, YearData]
    from_year: int | None
    rows: int
    parquet_bytes: int
    built_at: str
    index_generated: str
    source_repo: str
    session: str = "fx"


def load_manifest(data: Path) -> dict[str, Entry]:
    """Entries by KEY; empty when nothing was installed by the data hub yet."""
    path = data / MANIFEST_FILE
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))["markets"]
    return {
        key: Entry(**{**item, "years": {int(y): YearData(**d) for y, d in item["years"].items()}})
        for key, item in raw.items()
    }


def save_manifest(data: Path, entries: Mapping[str, Entry]) -> None:
    """Write atomically so that a crash never leaves a broken manifest."""
    data.mkdir(parents=True, exist_ok=True)
    body = {"markets": {key: asdict(entry) for key, entry in sorted(entries.items())}}
    tmp = data / f"{MANIFEST_FILE}.tmp"
    tmp.write_text(json.dumps(body, indent=2), encoding="utf-8")
    tmp.replace(data / MANIFEST_FILE)


def changed_years(entry: Entry | None, available: Mapping[int, YearData]) -> list[int]:
    """Years that are new or differ from what was installed."""
    installed = {} if entry is None else entry.years
    return [year for year, data in sorted(available.items()) if installed.get(year) != data]
