"""Exploration: seasonality, return profiles, distributions, correlations, drawdown episodes."""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

import numpy as np
import polars as pl
from scipy import stats as sps

from qlab.data import aligned_closes, load
from qlab.stats import periods_per_year

BASE_LEVEL = 100.0
PROFILE_KEYS = ("weekday", "hour", "month")
QUANTILES = (1, 5, 50, 95, 99)
MIN_OBS = 3


def seasonal_window(year: int, md_from: str, md_to: str) -> tuple[date, date]:
    """Calendar window starting in `year` ('MM-DD' strings); crosses New Year when md_to < md_from."""
    (m1, d1), (m2, d2) = (tuple(int(x) for x in s.split("-")) for s in (md_from, md_to))
    start = date(year, m1, d1)
    end = date(year + ((m2, d2) < (m1, d1)), m2, d2)
    if end <= start:
        raise ValueError(f"Empty window {md_from}..{md_to}")
    return start, end


def seasonal_paths(daily: pl.DataFrame, years: Sequence[int], md_from: str, md_to: str) -> pl.DataFrame:
    """Per-year paths of a calendar window, each = 100 at the first close in the window.

    x = calendar days since the window start; days without a bar carry the last close forward.
    Columns: offset, one column per year, average.
    """
    frames, spans = [], []
    for y in years:
        start, end = seasonal_window(y, md_from, md_to)
        win = daily.filter((pl.col("session_date") >= start) & (pl.col("session_date") <= end)).sort("session_date")
        if win.is_empty():
            raise ValueError(f"No data in window {start}..{end}")
        base = win["close"][0]
        frames.append(win.select(
            (pl.col("session_date") - pl.lit(start)).dt.total_days().alias("offset"),
            (pl.col("close") / base * BASE_LEVEL).alias(str(y)),
        ))
        spans.append((end - start).days)
    out = pl.DataFrame({"offset": list(range(min(spans) + 1))})
    for f in frames:
        out = out.join_asof(f, on="offset")
    cols = [str(y) for y in years]
    return out.with_columns(pl.col(cols).fill_null(BASE_LEVEL)).with_columns(pl.mean_horizontal(*cols).alias("average"))


def seasonal_average(asset: str, md_from: str, md_to: str, years: Sequence[int], price: str = "mid") -> pl.DataFrame:
    """Average path of a calendar window across years (see seasonal_paths)."""
    if price not in ("mid", "bid", "ask"):
        raise ValueError("price must be mid, bid or ask")
    daily = load(asset, date(min(years), 1, 1), date(max(years) + 1, 12, 31), tf="1d", price=price)
    return seasonal_paths(daily, years, md_from, md_to)


def normalize_and_average(wide: pl.DataFrame) -> pl.DataFrame:
    """Rebase every value column to 100 at its first row and add the equal-weight average line."""
    cols = wide.columns[1:]
    out = wide.with_columns([(pl.col(c) / pl.col(c).first() * BASE_LEVEL).alias(c) for c in cols])
    return out.with_columns(pl.mean_horizontal(*cols).alias("average"))


def average_path_since_start(
    assets: Sequence[str], start: date | str | None = None, end: date | str | None = None,
    tf: str = "1d", price: str = "mid",
) -> pl.DataFrame:
    """Closes of several assets on their common window, rebased to 100, plus the average."""
    return normalize_and_average(aligned_closes(assets, start, end, tf, price))


def profile_table(df: pl.DataFrame, key: str, ret: str = "ret") -> pl.DataFrame:
    """Per-key count, mean, std, hit rate (share of returns > 0) and t-stat of the mean."""
    return (
        df.group_by(key)
        .agg(
            pl.len().alias("n"),
            pl.col(ret).mean().alias("mean"),
            pl.col(ret).std().alias("std"),
            (pl.col(ret) > 0).mean().alias("hit_rate"),
        )
        .with_columns((pl.col("mean") / (pl.col("std") / pl.col("n").sqrt())).alias("t_stat"))
        .sort(key)
    )


def return_profile(asset: str, by: str = "weekday", start: date | str | None = None,
                   end: date | str | None = None) -> pl.DataFrame:
    """Return profile by weekday (1=Mon, session_date), month (session_date) or hour (NY time, 1h bar return)."""
    if by not in PROFILE_KEYS:
        raise ValueError(f"by must be one of {PROFILE_KEYS}, got {by!r}")
    if by == "hour":
        bars = load(asset, start, end, tf="1h", tz="ny").with_columns(
            (pl.col("close") / pl.col("open") - 1.0).alias("ret"), pl.col("ts").dt.hour().alias("hour"))
        return profile_table(bars, "hour")
    bars = load(asset, start, end, tf="1d").with_columns(
        (pl.col("close") / pl.col("close").shift(1) - 1.0).alias("ret")).drop_nulls("ret")
    key = pl.col("session_date").dt.weekday() if by == "weekday" else pl.col("session_date").dt.month()
    return profile_table(bars.with_columns(key.alias(by)), by)


def distribution_stats(values: Sequence[float] | np.ndarray) -> dict[str, float]:
    """Moments, quantiles and a Jarque-Bera normality p-value of finite values."""
    x = np.asarray(values, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < MIN_OBS:
        raise ValueError(f"Need at least {MIN_OBS} finite values")
    out: dict[str, float] = {
        "n": int(x.size), "mean": float(x.mean()), "std": float(x.std(ddof=1)),
        "skew": float(sps.skew(x)), "excess_kurtosis": float(sps.kurtosis(x)),
        "min": float(x.min()), "max": float(x.max()),
    }
    out.update({f"q{q}": float(v) for q, v in zip(QUANTILES, np.percentile(x, QUANTILES))})
    out["jarque_bera_p"] = float(sps.jarque_bera(x).pvalue)
    return out


def closes_to_returns(wide: pl.DataFrame) -> pl.DataFrame:
    """Simple returns of every value column (first column is the key); first row dropped."""
    cols = wide.columns[1:]
    rets = wide.select(wide.columns[0], *[(pl.col(c) / pl.col(c).shift(1) - 1.0).alias(c) for c in cols])
    return rets.drop_nulls()


def corr_frame(rets: pl.DataFrame) -> pl.DataFrame:
    """Correlation matrix of the columns of `rets` as a frame: asset + one column per asset."""
    if rets.width < 2:
        raise ValueError("Need at least 2 columns")
    mat = np.corrcoef(rets.to_numpy().T)
    return pl.DataFrame({"asset": rets.columns, **{n: mat[:, j] for j, n in enumerate(rets.columns)}})


def correlation_matrix(assets: Sequence[str], start: date | str | None = None,
                       end: date | str | None = None, tf: str = "1d") -> pl.DataFrame:
    """Correlation of returns on the common window of the assets."""
    rets = closes_to_returns(aligned_closes(assets, start, end, tf))
    return corr_frame(rets.select(list(assets)))


def rolling_corr_frame(rets: pl.DataFrame, a: str, b: str, window: int) -> pl.DataFrame:
    """Rolling correlation of two return columns (first column is the key)."""
    return rets.select(rets.columns[0], pl.rolling_corr(pl.col(a), pl.col(b), window_size=window).alias("corr"))


def rolling_correlation(a: str, b: str, window: int, start: date | str | None = None,
                        end: date | str | None = None, tf: str = "1d") -> pl.DataFrame:
    """Rolling correlation of the returns of two assets."""
    return rolling_corr_frame(closes_to_returns(aligned_closes([a, b], start, end, tf)), a, b, window)


def rolling_vol_frame(rets: pl.DataFrame, col: str, window: int, ann: float) -> pl.DataFrame:
    """Add column vol = rolling std of `col` times the annualisation factor `ann`."""
    return rets.with_columns((pl.col(col).rolling_std(window_size=window) * ann).alias("vol"))


def rolling_volatility(asset: str, window: int, start: date | str | None = None,
                       end: date | str | None = None, tf: str = "1d") -> pl.DataFrame:
    """Annualised rolling volatility (periods per year measured from the data)."""
    bars = load(asset, start, end, tf)
    ann = math.sqrt(periods_per_year(bars["ts"]))
    rets = bars.select("ts", (pl.col("close") / pl.col("close").shift(1) - 1.0).alias("ret")).drop_nulls()
    return rolling_vol_frame(rets, "ret", window, ann)


def drawdown_table(equity: pl.DataFrame, top: int = 5) -> pl.DataFrame:
    """The `top` deepest drawdown episodes (peak -> trough -> recovery; recovery null if not recovered)."""
    eq = equity["equity"].to_numpy()
    n = len(eq)
    episodes: list[tuple[int, int, int | None]] = []
    peak = trough = 0
    for i in range(1, n):
        if eq[i] >= eq[peak]:
            if trough != peak:
                episodes.append((peak, trough, i))
            peak = trough = i
        elif eq[i] < eq[trough]:
            trough = i
    if trough != peak:
        episodes.append((peak, trough, None))
    ts, dtype = equity["ts"].to_list(), equity["ts"].dtype

    def stamp(name: str, idx: list[int | None]) -> pl.Series:
        return pl.Series(name, [None if i is None else ts[i] for i in idx], dtype=dtype)

    out = pl.DataFrame([
        stamp("peak_time", [e[0] for e in episodes]),
        stamp("trough_time", [e[1] for e in episodes]),
        stamp("recovery_time", [e[2] for e in episodes]),
        pl.Series("depth", [float(eq[t] / eq[p] - 1.0) for p, t, _ in episodes], dtype=pl.Float64),
        pl.Series("bars_to_trough", [t - p for p, t, _ in episodes], dtype=pl.Int64),
        pl.Series("bars_underwater", [(n - 1 if r is None else r) - p for p, _, r in episodes], dtype=pl.Int64),
    ])
    return out.sort("depth").head(top)
