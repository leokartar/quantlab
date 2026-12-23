"""Probabilistic and Deflated Sharpe ratio (Bailey and Lopez de Prado).

All Sharpe ratios here are PER-PERIOD (not annualised). DSR = probability that the true Sharpe is
above the best Sharpe one would expect from pure luck after `n_trials` tries.
"""
from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import polars as pl
from scipy import stats as sps

EULER_GAMMA = 0.5772156649015329
MIN_OBS = 10


def equity_returns(equity: pl.DataFrame) -> np.ndarray:
    """Per-bar returns of an equity curve (column `equity`)."""
    eq = equity["equity"].to_numpy().astype(np.float64)
    if eq.size < 2 or (eq[:-1] <= 0.0).any():
        raise ValueError("Need at least 2 equity points and equity must stay above 0")
    return eq[1:] / eq[:-1] - 1.0


def trial_sr_variance(annual_sharpes: Sequence[float] | np.ndarray, periods_per_year: float) -> float:
    """Variance of the per-period Sharpe across the tried parameter sets (annualised inputs)."""
    x = np.asarray(annual_sharpes, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 2:
        raise ValueError("Need at least 2 finite Sharpe values from the sweep")
    return float(np.var(x / math.sqrt(periods_per_year), ddof=1))


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """Expected best per-period Sharpe among n_trials unskilled trials (0 when n_trials == 1)."""
    if n_trials < 1 or sr_variance < 0.0:
        raise ValueError("n_trials must be >= 1 and sr_variance >= 0")
    if n_trials == 1:
        return 0.0
    ppf = sps.norm.ppf
    mix = (1.0 - EULER_GAMMA) * ppf(1.0 - 1.0 / n_trials) + EULER_GAMMA * ppf(1.0 - 1.0 / (n_trials * math.e))
    return float(math.sqrt(sr_variance) * mix)


def probabilistic_sharpe(sr: float, benchmark: float, n_obs: int, skew: float, kurtosis: float) -> float:
    """P(true Sharpe > benchmark). `kurtosis` is the non-excess kurtosis (normal = 3)."""
    den = 1.0 - skew * sr + (kurtosis - 1.0) / 4.0 * sr**2
    if den <= 0.0 or n_obs < 2:
        raise ValueError("Sharpe variance term is not positive; check returns")
    return float(sps.norm.cdf((sr - benchmark) * math.sqrt(n_obs - 1) / math.sqrt(den)))


def deflated_sharpe(returns: Sequence[float] | np.ndarray, n_trials: int, sr_variance: float) -> dict[str, float]:
    """Deflated Sharpe of per-bar returns after n_trials tries (sr_variance from trial_sr_variance)."""
    r = np.asarray(returns, dtype=np.float64)
    if r.ndim != 1 or r.size < MIN_OBS or not np.isfinite(r).all():
        raise ValueError(f"returns must be a finite 1-D array with at least {MIN_OBS} values")
    std = float(r.std(ddof=1))
    if std == 0.0:
        raise ValueError("returns have zero volatility")
    sr = float(r.mean()) / std
    skew = float(sps.skew(r))
    kurt = float(sps.kurtosis(r, fisher=False))
    sr0 = expected_max_sharpe(n_trials, sr_variance)
    return {
        "n_obs": int(r.size), "n_trials": int(n_trials), "sr_per_period": sr, "sr0_per_period": sr0,
        "skew": skew, "kurtosis": kurt,
        "psr": probabilistic_sharpe(sr, 0.0, r.size, skew, kurt),
        "dsr": probabilistic_sharpe(sr, sr0, r.size, skew, kurt),
    }
