"""DST-proof resampling of 1-minute bid/ask bars.

Intraday bar id = (session_date, floor(minutes since session open / N)), where minutes
come from New York WALL-CLOCK time. Daily = session_date. Weekly = ISO week (Monday key).
Bar timestamp = first 1-minute row of the bar. First and last bars are dropped by default.
"""
from __future__ import annotations

import polars as pl

TIME_COLS = ("ts_utc", "ts_ny", "session_date")
INTRADAY_MINUTES = {"5min": 5, "15min": 15, "30min": 30, "1h": 60, "4h": 240}
TIMEFRAMES = ("1min", *INTRADAY_MINUTES, "1d", "1w")
MINUTES_PER_DAY = 24 * 60
SESSION_OPEN_MINUTE = {"fx": 17 * 60, "regular": 9 * 60 + 30}


def _agg(col: str) -> pl.Expr:
    """Aggregation rule chosen from the column suffix (open/high/low/close/volume)."""
    kind = col.rsplit("_", 1)[-1]
    c = pl.col(col)
    if kind == "open":
        expr = c.drop_nulls().first()
    elif kind == "high":
        expr = c.max()
    elif kind == "low":
        expr = c.min()
    elif kind == "close":
        expr = c.drop_nulls().last()
    elif kind == "volume":
        expr = c.sum()
    else:
        raise ValueError(f"Cannot aggregate column {col!r}")
    return expr.alias(col)


def _bar_keys(tf: str, session: str) -> list[pl.Expr]:
    """Group-by key expressions; the first one is always named bar_date."""
    if tf == "1d":
        return [pl.col("session_date").alias("bar_date")]
    if tf == "1w":
        return [pl.col("session_date").dt.truncate("1w").alias("bar_date")]
    wall = pl.col("ts_ny").dt.hour().cast(pl.Int32) * 60 + pl.col("ts_ny").dt.minute().cast(pl.Int32)
    since_open = (wall - SESSION_OPEN_MINUTE[session] + MINUTES_PER_DAY) % MINUTES_PER_DAY
    return [
        pl.col("session_date").alias("bar_date"),
        (since_open // INTRADAY_MINUTES[tf]).alias("bar_idx"),
    ]


def resample_lazy(lf: pl.LazyFrame, tf: str, session: str, drop_edges: bool = True) -> pl.LazyFrame:
    """Resample 1-minute rows (ts_utc, ts_ny, session_date + *_open/high/low/close/volume)."""
    if tf not in TIMEFRAMES:
        raise ValueError(f"tf must be one of {TIMEFRAMES}, got {tf!r}")
    if session not in SESSION_OPEN_MINUTE:
        raise ValueError(f"session must be one of {tuple(SESSION_OPEN_MINUTE)}, got {session!r}")
    if tf == "1min":
        return lf
    values = [c for c in lf.collect_schema().names() if c not in TIME_COLS]
    out = (
        lf.group_by(_bar_keys(tf, session), maintain_order=True)
        .agg(pl.col("ts_utc").first(), pl.col("ts_ny").first(), *[_agg(c) for c in values])
        .rename({"bar_date": "session_date"})
        .sort("ts_utc")
        .select(["ts_utc", "ts_ny", "session_date", *values])
    )
    if drop_edges:
        idx = pl.col("_i")
        out = out.with_row_index("_i").filter((idx > 0) & (idx < idx.max())).drop("_i")
    return out


def resample(df: pl.DataFrame, tf: str, session: str, drop_edges: bool = True) -> pl.DataFrame:
    """Eager wrapper around resample_lazy."""
    return resample_lazy(df.lazy(), tf, session, drop_edges).collect()
