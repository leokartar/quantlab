"""Convert local files: Dukascopy-style yearly CSVs, or one generic OHLCV CSV."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from qlab.assets import SESSIONS, read_assets
from qlab.datahub.catalog import CLASS_BY_CAT, load_catalog
from qlab.datahub.convert import COLUMNS, FIELDS, add_times, build, write_parquet
from qlab.datahub.engine import FAILURES
from qlab.datahub.generated import refresh
from qlab.datahub.source import check_key, fetch_json, load_source
from qlab.paths import data_dir, installed_parquet

CSV_NAME = re.compile(r"(.+)_\d{4}_(bid|ask)\.csv(\.gz)?")
TO_MILLISECONDS = {"s": 1000.0, "ms": 1.0, "us": 0.001}
TIME_UNITS = (*TO_MILLISECONDS, "text")


def convert_folder(root: Path, folder: Path, force: bool) -> tuple[list[str], int]:
    """Convert every <KEY>_<year>_<side>.csv[.gz] group; returns report lines and failures."""
    catalog = load_catalog(fetch_json(load_source(root).catalog_url()), root)
    groups: dict[str, dict[str, list[Path]]] = {}
    for path in sorted(folder.rglob("*.csv*")):
        match = CSV_NAME.fullmatch(path.name)
        if match:
            groups.setdefault(match[1], {"bid": [], "ask": []})[match[2]].append(path)
    if not groups:
        raise ValueError(f"No <KEY>_<year>_<bid|ask>.csv files under {folder}")
    lines: list[str] = []
    failed = 0
    sessions: dict[str, str] = {}
    for token, files in groups.items():
        market = catalog.resolve(token)
        try:
            if market is None:
                raise ValueError("unknown market")
            target = data_dir(root) / "parquet" / market.asset_class / f"{market.name}.parquet"
            if target.exists() and not force:
                lines.append(f"{market.name}: exists, skipped (use --force)")
                continue
            df, _ = build(files["bid"], files["ask"])
            write_parquet(df, target)
            sessions[market.name] = market.session
            lines.append(f"{market.name}: OK {df.height:,} rows")
        except FAILURES as error:
            failed += 1
            lines.append(f"{token}: FAILED: {error}")
    refresh(data_dir(root), sessions)
    return lines, failed


@dataclass(frozen=True)
class CsvLayout:
    """Which column holds what. Times without an offset are read in `timezone`."""

    columns: Mapping[str, str]  # time, open, high, low, close and optionally volume
    unit: str  # s, ms, us (Unix epoch, always UTC) or text
    timezone: str = "UTC"


def csv_columns(path: Path) -> list[str]:
    return pl.read_csv(path, n_rows=1, infer_schema=False).columns


def _milliseconds(raw: pl.Series, layout: CsvLayout) -> pl.Series:
    if layout.unit != "text":
        return (raw.cast(pl.Float64) * TO_MILLISECONDS[layout.unit]).round().cast(pl.Int64)
    parsed = raw.str.to_datetime(time_unit="ms")
    if parsed.dtype.time_zone is None:  # the repeated autumn hour is read as the first one
        parsed = parsed.dt.replace_time_zone(layout.timezone, ambiguous="earliest")
    return parsed.dt.timestamp("ms")


def read_ohlcv(path: Path, layout: CsvLayout) -> pl.DataFrame:
    """A generic CSV in the standard schema. It has one price, so bid equals ask (zero spread)."""
    if layout.unit not in TIME_UNITS:
        raise ValueError(f"unit must be one of {TIME_UNITS}")
    raw = pl.read_csv(path, infer_schema=False)
    wanted = ["time", *FIELDS[:4], *(["volume"] if layout.columns.get("volume") else [])]
    missing = [w for w in wanted if layout.columns.get(w) not in raw.columns]
    if missing:
        raise ValueError(f"Choose a column for: {', '.join(missing)}")
    values = {f: raw[layout.columns[f]].cast(pl.Float64) for f in wanted[1:]}
    volume = values.get("volume", pl.Series([None] * raw.height, dtype=pl.Float64))
    frame = pl.DataFrame({"timestamp": _milliseconds(raw[layout.columns["time"]], layout)}).with_columns(
        values.get(f, volume).alias(f"{side}_{f}") for side in ("bid", "ask") for f in FIELDS
    )
    if frame.drop_nulls(["timestamp", *[f"bid_{f}" for f in FIELDS[:4]]]).height != frame.height:
        raise ValueError("Some rows have an empty time or price")
    frame = frame.sort("timestamp").unique(subset="timestamp", keep="first", maintain_order=True)
    return add_times(frame).select(COLUMNS)


def import_csv(root: Path, path: Path, layout: CsvLayout, name: str, asset_class: str,
               session: str, replace: bool = False) -> int:
    """Store a generic CSV as a new local asset; returns the row count."""
    check_key(name)
    if asset_class not in CLASS_BY_CAT.values() or session not in SESSIONS:
        raise ValueError("Unknown class or session")
    if name in read_assets(root / "configs" / "assets.toml", curated=True):
        raise ValueError(f"{name} is a curated market; choose another name")
    target = data_dir(root) / "parquet" / asset_class / f"{name}.parquet"
    existing = {n.casefold(): p for n, p in installed_parquet().items()}.get(name.casefold())
    if existing is not None and not (replace and existing == target):
        raise ValueError(f"{existing.stem} already exists")
    df = read_ohlcv(path, layout)
    write_parquet(df, target)
    refresh(data_dir(root), {name: session})
    return df.height
