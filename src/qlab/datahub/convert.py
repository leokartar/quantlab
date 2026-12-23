"""Dukascopy M1 CSV (plain or gzip) -> one clean parquet file per asset."""
from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

FIELDS = ("open", "high", "low", "close", "volume")
COLUMNS = ["ts_utc", "ts_ny", "session_date", *[f"{s}_{f}" for s in ("bid", "ask") for f in FIELDS]]
# Fixed on purpose: auto-detection breaks on files whose first rows are whole numbers.
SCHEMA = {"timestamp": pl.Int64, **{f: pl.Float64 for f in FIELDS}}
SESSION_SHIFT_HOURS = 7  # 17:00 New York + 7h = midnight
ZSTD_LEVEL = 6


@dataclass(frozen=True)
class Report:
    rows: int
    first_utc: str
    last_utc: str
    dups_removed: int
    only_in_bid: int
    only_in_ask: int
    crossed_bid_gt_ask: int
    bad_ohlc_bid: int
    bad_ohlc_ask: int


def _read_side(files: Sequence[Path], side: str) -> tuple[pl.DataFrame, int]:
    """All yearly files of one side as one sorted, de-duplicated frame."""
    if not files:
        raise ValueError(f"No {side} files")
    df = pl.concat([pl.read_csv(path, schema=SCHEMA) for path in files])
    df = df.rename({f: f"{side}_{f}" for f in FIELDS})
    unique = df.sort("timestamp").unique(subset="timestamp", keep="first", maintain_order=True)
    return unique, df.height - unique.height


def _ohlc_errors(df: pl.DataFrame, side: str) -> int:
    o, h, l, c = (f"{side}_{x}" for x in FIELDS[:4])
    return df.drop_nulls(c).filter(
        (pl.col(h) < pl.col(l))
        | (pl.col(h) < pl.max_horizontal(o, c))
        | (pl.col(l) > pl.min_horizontal(o, c))
        | (pl.col(c) <= 0)
    ).height


def add_times(df: pl.DataFrame) -> pl.DataFrame:
    """Add ts_utc, ts_ny and session_date from the `timestamp` column (Unix milliseconds)."""
    utc = pl.from_epoch(pl.col("timestamp"), time_unit="ms").dt.replace_time_zone("UTC")
    df = df.with_columns(utc.alias("ts_utc"))
    df = df.with_columns(pl.col("ts_utc").dt.convert_time_zone("America/New_York").alias("ts_ny"))
    shifted = pl.col("ts_ny") + pl.duration(hours=SESSION_SHIFT_HOURS)
    return df.with_columns(shifted.dt.date().alias("session_date"))


def build(bid_files: Sequence[Path], ask_files: Sequence[Path]) -> tuple[pl.DataFrame, Report]:
    """Join bid and ask on the timestamp and add the three time columns."""
    bid, bid_dups = _read_side(bid_files, "bid")
    ask, ask_dups = _read_side(ask_files, "ask")
    only_bid = bid.join(ask.select("timestamp"), on="timestamp", how="anti").height
    only_ask = ask.join(bid.select("timestamp"), on="timestamp", how="anti").height
    df = add_times(bid.join(ask, on="timestamp", how="full", coalesce=True).sort("timestamp"))
    df = df.select(COLUMNS)
    stamps = df["ts_utc"].dt.strftime("%Y-%m-%d %H:%M")
    report = Report(
        df.height, stamps.first(), stamps.last(), bid_dups + ask_dups, only_bid, only_ask,
        df.filter(pl.col("bid_close") > pl.col("ask_close")).height,
        _ohlc_errors(df, "bid"), _ohlc_errors(df, "ask"),
    )
    return df, report


def replace_years(old: pl.DataFrame, new: pl.DataFrame, years: Collection[int]) -> pl.DataFrame:
    """Swap the rows of the given UTC years for the new rows."""
    kept = old.filter(pl.col("ts_utc").dt.year().is_in(list(years)).not_())
    kept = kept.join(new.select("ts_utc"), on="ts_utc", how="anti")
    return pl.concat([kept, new]).sort("ts_utc")


def write_parquet(df: pl.DataFrame, target: Path) -> None:
    """Write to a temp file, verify what was written, then rename over the target."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".parquet.tmp")
    df.write_parquet(tmp, compression="zstd", compression_level=ZSTD_LEVEL, statistics=True)
    back = pl.read_parquet(tmp)
    ok = (
        back.height == df.height
        and back.columns == COLUMNS
        and back["ts_utc"].is_sorted()
        and back["ts_utc"].n_unique() == back.height
        and "America/New_York" in str(back.schema["ts_ny"])
        and "UTC" in str(back.schema["ts_utc"])
    )
    if not ok:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Verification failed, nothing written: {target.name}")
    tmp.replace(target)
