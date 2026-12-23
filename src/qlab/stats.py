"""Performance statistics from an equity curve and a trade table.

Per-bar returns come from the equity curve; risk-free rate is 0. Undefined ratios
(zero volatility, no losses, no trades) are returned as None, never as a made-up number.
"""
from __future__ import annotations

import math

import numpy as np
import polars as pl

SECONDS_PER_DAY = 86400.0
SECONDS_PER_YEAR = 365.25 * SECONDS_PER_DAY
MIN_POINTS = 3


def periods_per_year(ts: pl.Series) -> float:
    """Bars per calendar year, measured from the timestamps themselves."""
    secs = ts.dt.epoch("s").to_numpy()
    if len(secs) < 2 or secs[-1] <= secs[0]:
        raise ValueError("Need at least 2 increasing timestamps")
    return (len(secs) - 1) / ((secs[-1] - secs[0]) / SECONDS_PER_YEAR)


def _ratio(num: float, den: float) -> float | None:
    return None if den == 0.0 else float(num / den)


def _drawdown(eq: np.ndarray, secs: np.ndarray) -> tuple[float, int, float]:
    """(max drawdown <= 0, longest underwater run in bars, longest in days)."""
    peak = np.maximum.accumulate(eq)
    idx = np.arange(len(eq))
    peak_idx = np.maximum.accumulate(np.where(eq >= peak, idx, 0))
    under = eq < peak
    bars = np.where(under, idx - peak_idx, 0)
    days = np.where(under, secs - secs[peak_idx], 0) / SECONDS_PER_DAY
    return float((eq / peak - 1.0).min()), int(bars.max()), float(days.max())


def trade_stats(trades: pl.DataFrame) -> dict[str, float | int | None]:
    n = trades.height
    out: dict[str, float | int | None] = {
        "trade_count": n, "win_rate": None, "profit_factor": None,
        "expectancy": None, "avg_win": None, "avg_loss": None,
    }
    if n == 0:
        return out
    pnl = trades["pnl"].to_numpy()
    ret = trades["ret"].to_numpy()
    wins, losses = pnl > 0, pnl < 0
    out["win_rate"] = float(wins.mean())
    out["profit_factor"] = _ratio(pnl[wins].sum(), -pnl[losses].sum())
    out["expectancy"] = float(ret.mean())
    out["avg_win"] = float(ret[wins].mean()) if wins.any() else None
    out["avg_loss"] = float(ret[losses].mean()) if losses.any() else None
    return out


def compute_stats(equity: pl.DataFrame, trades: pl.DataFrame) -> dict[str, float | int | None]:
    """Stats of a backtest. equity needs ts, equity, position; trades needs pnl, ret."""
    if equity.height < MIN_POINTS:
        raise ValueError(f"Need at least {MIN_POINTS} equity points")
    eq = equity["equity"].to_numpy().astype(np.float64)
    pos = equity["position"].to_numpy().astype(np.float64)
    secs = equity["ts"].dt.epoch("s").to_numpy()
    ppy = periods_per_year(equity["ts"])
    years = float(secs[-1] - secs[0]) / SECONDS_PER_YEAR
    prev = eq[:-1]
    r = np.divide(eq[1:], prev, out=np.ones_like(prev), where=prev > 0) - 1.0
    mean, std = float(r.mean()), float(r.std(ddof=1))
    downside = math.sqrt(float(np.mean(np.minimum(r, 0.0) ** 2)))
    ann = math.sqrt(ppy)
    growth = eq[-1] / eq[0]
    cagr = float(growth ** (1.0 / years) - 1.0) if growth > 0 else -1.0
    max_dd, dd_bars, dd_days = _drawdown(eq, secs)
    sharpe = _ratio(mean, std)
    sortino = _ratio(mean, downside)
    stats: dict[str, float | int | None] = {
        "periods_per_year": ppy,
        "years": years,
        "total_return": float(growth - 1.0),
        "cagr": cagr,
        "volatility": std * ann,
        "sharpe": None if sharpe is None else sharpe * ann,
        "sortino": None if sortino is None else sortino * ann,
        "max_drawdown": max_dd,
        "max_drawdown_bars": dd_bars,
        "max_drawdown_days": dd_days,
        "calmar": _ratio(cagr, -max_dd),
        "exposure": float(np.mean(pos != 0.0)),
        "turnover_per_year": float(np.abs(np.diff(pos, prepend=0.0)).sum() / years),
    }
    stats.update(trade_stats(trades))
    return stats
