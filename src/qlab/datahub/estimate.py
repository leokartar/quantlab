"""Disk space needed before a download starts."""
from __future__ import annotations

import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from qlab.datahub.source import YearData

# Final parquet size per byte of compressed bid file, measured on EURUSD and the 48-market watchlist.
PARQUET_PER_BID_BYTE = 2.3


@dataclass(frozen=True)
class Estimate:
    download_bytes: int
    parquet_bytes: int
    required_bytes: int


def estimate(markets: Iterable[Mapping[int, YearData]], keep_raw: bool = False) -> Estimate:
    """Download size, final size, and free space needed while the largest market is being built."""
    raw: list[int] = []
    final: list[int] = []
    for years in markets:
        raw.append(sum(y.bid_bytes + y.ask_bytes for y in years.values()))
        final.append(round(sum(y.bid_bytes for y in years.values()) * PARQUET_PER_BID_BYTE))
    cache = sum(raw) if keep_raw else max(raw, default=0)
    return Estimate(sum(raw), sum(final), sum(final) + max(final, default=0) + cache)


def free_bytes(folder: Path) -> int:
    """Free space on the disk that holds `folder` (which may not exist yet)."""
    existing = next(p for p in (folder, *folder.parents) if p.exists())
    return shutil.disk_usage(existing).free
