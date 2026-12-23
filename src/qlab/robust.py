"""Robustness tools: trade trimming, Monte Carlo, permutation test, cost sensitivity, sub-periods."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from qlab.stats import trade_stats

MC_MODES = ("reshuffle", "bootstrap")
BAND_PCTS = (5.0, 50.0, 95.0)
FINAL_PCTS = (5.0, 50.0, 95.0)
DD_WORST_PCT = 5.0
MEDIAN_PCT = 50.0
TRIM_SIDES = ("best", "worst", "both")
MAX_TRIM_FRACTION = 0.5
COST_MULTIPLIERS = (0.0, 1.0, 2.0, 3.0)
PERIODS = ("year", "quarter", "month")
PRICE_FIELDS = ("open", "high", "low", "close")


def trim_trades(trades: pl.DataFrame, pct: float, side: str = "both") -> pl.DataFrame:
    """Remove the best and/or worst `pct` (fraction, e.g. 0.05) of trades by `ret`.

    Each side removes round(pct * n_trades) trades. Original trade order is kept.
    """
    if side not in TRIM_SIDES:
        raise ValueError(f"side must be one of {TRIM_SIDES}, got {side!r}")
    if not 0.0 <= pct < MAX_TRIM_FRACTION:
        raise ValueError(f"pct must be in [0, {MAX_TRIM_FRACTION}), got {pct}")
    k = round(pct * trades.height)
    start = k if side in ("worst", "both") else 0
    stop = trades.height - (k if side in ("best", "both") else 0)
    ordered = trades.with_row_index("_i").sort("ret")
    return ordered.slice(start, max(0, stop - start)).sort("_i").drop("_i")


def trim_summary(trades: pl.DataFrame, pct: float) -> pl.DataFrame:
    """Stats of all trades vs. without the best / worst / both extremes."""
    variants = {
        "all": trades,
        "no_best": trim_trades(trades, pct, "best"),
        "no_worst": trim_trades(trades, pct, "worst"),
        "no_both": trim_trades(trades, pct, "both"),
    }
    rows = []
    for name, t in variants.items():
        total = float(np.prod(1.0 + t["ret"].to_numpy()) - 1.0) if t.height else 0.0
        rows.append({"variant": name, "removed": trades.height - t.height, "total_return": total, **trade_stats(t)})
    return pl.DataFrame(rows, infer_schema_length=None)


@dataclass(frozen=True)
class MonteCarlo:
    """final_returns / max_drawdowns: one value per simulation. bands: equity percentile paths."""

    final_returns: np.ndarray
    max_drawdowns: np.ndarray
    bands: pl.DataFrame

    def summary(self) -> dict[str, float]:
        """Key percentiles of the simulated outcomes."""
        lo, mid, hi = np.percentile(self.final_returns, FINAL_PCTS)
        return {
            "final_p5": float(lo),
            "final_median": float(mid),
            "final_p95": float(hi),
            "max_dd_median": float(np.percentile(self.max_drawdowns, MEDIAN_PCT)),
            "max_dd_worst_5pct": float(np.percentile(self.max_drawdowns, DD_WORST_PCT)),
            "prob_loss": float(np.mean(self.final_returns < 0.0)),
        }


def monte_carlo(
    ret: Sequence[float] | np.ndarray,
    n_sims: int,
    seed: int,
    mode: str = "reshuffle",
    band_pcts: Sequence[float] = BAND_PCTS,
) -> MonteCarlo:
    """Simulate trade sequences: reshuffle (same trades, new order) or bootstrap (draw with replacement)."""
    r = np.asarray(ret, dtype=np.float64)
    if r.ndim != 1 or r.size < 2:
        raise ValueError("ret must be a 1-D array with at least 2 trades")
    if not np.isfinite(r).all() or (r <= -1.0).any():
        raise ValueError("ret must be finite and > -1")
    if n_sims < 1:
        raise ValueError("n_sims must be >= 1")
    if mode not in MC_MODES:
        raise ValueError(f"mode must be one of {MC_MODES}, got {mode!r}")
    rng = np.random.default_rng(seed)
    if mode == "reshuffle":
        sims = rng.permuted(np.tile(r, (n_sims, 1)), axis=1)
    else:
        sims = rng.choice(r, size=(n_sims, r.size), replace=True)
    equity = np.concatenate([np.ones((n_sims, 1)), np.cumprod(1.0 + sims, axis=1)], axis=1)
    drawdown = equity / np.maximum.accumulate(equity, axis=1) - 1.0
    paths = np.percentile(equity, list(band_pcts), axis=0)
    bands = pl.DataFrame({"step": np.arange(equity.shape[1]), **{f"p{p:g}": paths[i] for i, p in enumerate(band_pcts)}})
    return MonteCarlo(equity[:, -1] - 1.0, drawdown.min(axis=1), bands)


def _mid(bars: pl.DataFrame, field: str) -> pl.Expr:
    """Plain column, or the bid/ask average when the bars have both sides."""
    if field in bars.columns:
        return pl.col(field)
    if f"bid_{field}" in bars.columns and f"ask_{field}" in bars.columns:
        return (pl.col(f"bid_{field}") + pl.col(f"ask_{field}")) / 2.0
    raise ValueError(f"bars have no {field!r} (or bid_/ask_ {field}) column")


def open_to_open_returns(bars: pl.DataFrame) -> np.ndarray:
    """Return earned by holding during each bar: open[i+1]/open[i]-1 (last bar: close/open-1)."""
    opens = bars.select(_mid(bars, "open").alias("v"))["v"].to_numpy()
    last_close = bars.select(_mid(bars, "close").alias("v"))["v"].to_numpy()[-1]
    nxt = np.append(opens[1:], last_close)
    return nxt / opens - 1.0


def permutation_test(
    position: Sequence[float] | np.ndarray,
    returns: Sequence[float] | np.ndarray,
    n_perm: int,
    seed: int,
    min_shift: int = 1,
) -> dict[str, float]:
    """Circularly shift positions against returns; p = share of shifts doing at least as well.

    Statistic = mean(position * returns). position[i] must be the position held while returns[i] is earned.
    """
    pos = np.asarray(position, dtype=np.float64)
    ret = np.asarray(returns, dtype=np.float64)
    if pos.shape != ret.shape or pos.ndim != 1:
        raise ValueError("position and returns must be 1-D arrays of equal length")
    if n_perm < 1 or min_shift < 1 or 2 * min_shift > pos.size:
        raise ValueError("need n_perm >= 1 and 1 <= min_shift <= len/2")
    observed = float(np.mean(pos * ret))
    shifts = np.random.default_rng(seed).integers(min_shift, pos.size - min_shift + 1, size=n_perm)
    perm = np.array([np.mean(np.roll(pos, int(s)) * ret) for s in shifts])
    return {
        "observed": observed,
        "p_value": float((1 + np.sum(perm >= observed)) / (n_perm + 1)),
        "perm_mean": float(perm.mean()),
        "perm_std": float(perm.std(ddof=1)) if n_perm > 1 else float("nan"),
        "n_perm": n_perm,
    }


def scale_spread(bars: pl.DataFrame, factor: float) -> pl.DataFrame:
    """Multiply the bid/ask spread of every OHLC field by `factor` (mid prices unchanged)."""
    if factor < 0.0:
        raise ValueError("factor must be >= 0")
    missing = [f"{s}_{f}" for s in ("bid", "ask") for f in PRICE_FIELDS if f"{s}_{f}" not in bars.columns]
    if missing:
        raise ValueError(f"bars need bid/ask OHLC columns, missing {missing}")
    exprs = []
    for f in PRICE_FIELDS:
        mid = (pl.col(f"bid_{f}") + pl.col(f"ask_{f}")) / 2.0
        half = (pl.col(f"ask_{f}") - pl.col(f"bid_{f}")) / 2.0
        exprs += [(mid - factor * half).alias(f"bid_{f}"), (mid + factor * half).alias(f"ask_{f}")]
    return bars.with_columns(exprs)


def cost_sensitivity(
    run: Callable[[float], Mapping[str, float | int | None]],
    multipliers: Sequence[float] = COST_MULTIPLIERS,
) -> pl.DataFrame:
    """Call run(multiplier) -> stats dict for each multiplier; one row per multiplier."""
    if any(m < 0 for m in multipliers):
        raise ValueError("multipliers must be >= 0")
    rows = [{"multiplier": float(m), **run(float(m))} for m in multipliers]
    return pl.DataFrame(rows, infer_schema_length=None)


def _label(col: str, by: str) -> pl.Expr:
    if by == "year":
        return pl.col(col).dt.strftime("%Y")
    if by == "month":
        return pl.col(col).dt.strftime("%Y-%m")
    return pl.format("{}-Q{}", pl.col(col).dt.year(), pl.col(col).dt.quarter())


def period_breakdown(equity: pl.DataFrame, trades: pl.DataFrame, by: str = "year") -> pl.DataFrame:
    """Return, max drawdown and trade count per calendar year / quarter / month (time of the equity ts)."""
    if by not in PERIODS:
        raise ValueError(f"by must be one of {PERIODS}, got {by!r}")
    curve = (
        equity.select(pl.col("equity"), _label("ts", by).alias("period"))
        .group_by("period", maintain_order=True)
        .agg(
            pl.col("equity").first().alias("first"),
            pl.col("equity").last().alias("end"),
            (pl.col("equity") / pl.col("equity").cum_max() - 1.0).min().alias("max_drawdown"),
        )
        .with_columns(
            (pl.col("end") / pl.col("end").shift(1).fill_null(pl.col("first")) - 1.0).alias("return")
        )
        .select("period", "return", "max_drawdown")
    )
    if trades.height:
        counts = (
            trades.select(_label("entry_time", by).alias("period"), "ret")
            .group_by("period")
            .agg(pl.len().alias("trades"), pl.col("ret").mean().alias("avg_trade_return"))
        )
    else:
        counts = pl.DataFrame(schema={"period": pl.String, "trades": pl.UInt32, "avg_trade_return": pl.Float64})
    return curve.join(counts, on="period", how="left").with_columns(pl.col("trades").fill_null(0))
