"""Load, clean and resample the 1-minute parquet data."""
from __future__ import annotations

import warnings
from collections.abc import Sequence
from datetime import date
from typing import NamedTuple

import polars as pl

from qlab.assets import get_asset
from qlab.paths import parquet_path
from qlab.resample import TIME_COLS, resample_lazy

PRICE_MODES = ("mid", "bid", "ask", "both")
TZ_COLUMNS = {"ny": "ts_ny", "utc": "ts_utc"}
ON_BAD_MODES = ("drop", "keep")
FIELDS = ("open", "high", "low", "close", "volume")
PRICE_FIELDS = FIELDS[:4]
DAILY_TFS = ("1d", "1w")
SHORT_WINDOW_DAYS = 365


class Window(NamedTuple):
    """Common overlapping date window of several assets."""

    start: date
    end: date
    days: int


def _to_date(value: date | str) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def scan(asset: str, start: date | str | None = None, end: date | str | None = None) -> pl.LazyFrame:
    """Lazy 1-minute frame of one asset, filtered by session_date (inclusive)."""
    get_asset(asset)
    lf = pl.scan_parquet(str(parquet_path(asset)))
    if start is not None:
        lf = lf.filter(pl.col("session_date") >= _to_date(start))
    if end is not None:
        lf = lf.filter(pl.col("session_date") <= _to_date(end))
    return lf


def build_bars(
    lf: pl.LazyFrame,
    session: str,
    tf: str = "1min",
    price: str = "mid",
    tz: str = "ny",
    on_bad: str = "drop",
    label: str = "data",
) -> pl.DataFrame:
    """Clean (missing/crossed quotes), resample and shape a 1-minute lazy frame."""
    if price not in PRICE_MODES:
        raise ValueError(f"price must be one of {PRICE_MODES}, got {price!r}")
    if tz not in TZ_COLUMNS:
        raise ValueError(f"tz must be one of {tuple(TZ_COLUMNS)}, got {tz!r}")
    if on_bad not in ON_BAD_MODES:
        raise ValueError(f"on_bad must be one of {ON_BAD_MODES}, got {on_bad!r}")
    sides = {"bid": ("bid",), "ask": ("ask",)}.get(price, ("bid", "ask"))
    value_cols = [f"{s}_{f}" for s in sides for f in FIELDS]
    price_cols = [f"{s}_{f}" for s in sides for f in PRICE_FIELDS]

    bad = pl.any_horizontal([pl.col(c).is_null() for c in price_cols])
    if len(sides) == 2:
        bad = bad | (pl.col("bid_close") > pl.col("ask_close")).fill_null(False)
    lf = lf.select(*TIME_COLS, *value_cols)
    counts = lf.select(pl.len().alias("n"), bad.sum().alias("bad")).collect()
    total, n_bad = counts["n"][0], counts["bad"][0]
    if total == 0:
        raise ValueError(f"{label}: no rows in the requested window")
    verb = "dropped" if on_bad == "drop" else "kept"
    print(f"[qlab.data] {label}: {verb} {n_bad} of {total} 1-min rows with missing/crossed quotes ({100 * n_bad / total:.3f}%)")
    if on_bad == "drop":
        lf = lf.filter(~bad)

    bars = resample_lazy(lf, tf, session)
    if price == "both":
        cols = [pl.col(c) for c in value_cols]
    elif price == "mid":
        cols = [pl.mean_horizontal(f"bid_{f}", f"ask_{f}").alias(f) for f in FIELDS]
    else:
        cols = [pl.col(f"{price}_{f}").alias(f) for f in FIELDS]
    out = bars.select(pl.col(TZ_COLUMNS[tz]).alias("ts"), pl.col("session_date"), *cols).collect()
    if out.is_empty():
        raise ValueError(f"{label}: no complete {tf} bars (first and last bars are dropped; widen the window)")
    return out


def load(
    asset: str,
    start: date | str | None = None,
    end: date | str | None = None,
    tf: str = "1min",
    price: str = "mid",
    tz: str = "ny",
    on_bad: str = "drop",
) -> pl.DataFrame:
    """Load one asset as bars. Columns: ts, session_date, open/high/low/close/volume
    (price mid|bid|ask) or bid_* and ask_* (price both). Mid volume = mean of bid and ask volume."""
    return build_bars(scan(asset, start, end), get_asset(asset).session, tf, price, tz, on_bad, label=asset)


def common_window(assets: Sequence[str]) -> Window:
    """Overlapping session_date range of all assets; warns when it is short."""
    if not assets:
        raise ValueError("assets is empty")
    spans = [
        pl.scan_parquet(str(parquet_path(a)))
        .select(pl.col("session_date").min().alias("lo"), pl.col("session_date").max().alias("hi"))
        .collect()
        .row(0)
        for a in assets
    ]
    start, end = max(lo for lo, _ in spans), min(hi for _, hi in spans)
    if start > end:
        raise ValueError(f"No common window for {list(assets)}")
    days = (end - start).days
    if days < SHORT_WINDOW_DAYS:
        warnings.warn(f"Common window of {list(assets)} is only {days} days", UserWarning, stacklevel=2)
    return Window(start, end, days)


def aligned_closes(
    assets: Sequence[str],
    start: date | str | None = None,
    end: date | str | None = None,
    tf: str = "1d",
    price: str = "mid",
    tz: str = "ny",
) -> pl.DataFrame:
    """Wide frame of closes on the common window (inner join: 1d/1w on session_date, else on ts)."""
    if tf == "1min" and len(assets) > 1:
        raise ValueError("Refusing to load several assets at 1min; use a coarser tf")
    if price == "both":
        raise ValueError("aligned_closes needs price mid, bid or ask")
    window = common_window(assets)
    lo = window.start if start is None else max(window.start, _to_date(start))
    hi = window.end if end is None else min(window.end, _to_date(end))
    key = "session_date" if tf in DAILY_TFS else "ts"
    wide: pl.DataFrame | None = None
    for a in assets:
        frame = load(a, lo, hi, tf, price, tz).select(pl.col(key), pl.col("close").alias(a))
        wide = frame if wide is None else wide.join(frame, on=key, how="inner")
    assert wide is not None
    return wide.sort(key)
