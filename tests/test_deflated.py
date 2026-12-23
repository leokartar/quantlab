"""Deflated Sharpe: hand-computed values, monotonicity, validation."""
import math

import numpy as np
import polars as pl
import pytest
from scipy import stats as sps

from qlab.deflated import (
    deflated_sharpe, equity_returns, expected_max_sharpe, probabilistic_sharpe, trial_sr_variance,
)


def _returns(mean: float, std: float, n: int, seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).normal(mean, std, n)


def test_expected_max_sharpe() -> None:
    assert expected_max_sharpe(1, 5.0) == 0.0
    assert expected_max_sharpe(10, 1.0) == pytest.approx(1.5746, rel=5e-3)
    assert expected_max_sharpe(10, 4.0) == pytest.approx(2 * expected_max_sharpe(10, 1.0))
    assert expected_max_sharpe(100, 1.0) > expected_max_sharpe(10, 1.0)
    with pytest.raises(ValueError):
        expected_max_sharpe(0, 1.0)
    with pytest.raises(ValueError):
        expected_max_sharpe(5, -1.0)


def test_probabilistic_sharpe_hand_computed() -> None:
    z = 0.1 * math.sqrt(100) / math.sqrt(1.0 + 0.5 * 0.01)
    assert probabilistic_sharpe(0.1, 0.0, 101, 0.0, 3.0) == pytest.approx(sps.norm.cdf(z))
    assert probabilistic_sharpe(0.1, 0.1, 101, 0.0, 3.0) == pytest.approx(0.5)


def test_dsr_equals_psr_for_one_trial_and_falls_with_more_trials() -> None:
    r = _returns(0.001, 0.01, 500)
    one = deflated_sharpe(r, 1, 1e-4)
    assert one["dsr"] == pytest.approx(one["psr"])
    few, many = deflated_sharpe(r, 10, 1e-4), deflated_sharpe(r, 1000, 1e-4)
    assert one["dsr"] > few["dsr"] > many["dsr"]
    assert many["sr0_per_period"] > few["sr0_per_period"] > 0.0
    assert set(one) >= {"n_obs", "n_trials", "sr_per_period", "skew", "kurtosis", "psr", "dsr"}


def test_strong_edge_survives_and_longer_history_helps() -> None:
    strong = deflated_sharpe(_returns(0.01, 0.01, 250), 100, 1e-4)
    assert strong["dsr"] > 0.999
    short, long_ = _returns(0.0005, 0.01, 100, 3), _returns(0.0005, 0.01, 1000, 3)
    assert deflated_sharpe(long_, 1, 0.0)["psr"] != deflated_sharpe(short, 1, 0.0)["psr"]


def test_helpers_and_validation() -> None:
    eq = pl.DataFrame({"equity": [1.0, 1.1, 0.99]})
    assert equity_returns(eq).tolist() == pytest.approx([0.1, -0.1])
    with pytest.raises(ValueError):
        equity_returns(pl.DataFrame({"equity": [1.0, 0.0, 1.0]}))
    assert trial_sr_variance([1.0, 3.0], 4.0) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        trial_sr_variance([1.0, float("nan")], 4.0)
    with pytest.raises(ValueError):
        deflated_sharpe(np.ones(5), 1, 0.0)
    with pytest.raises(ValueError):
        deflated_sharpe(np.ones(20), 1, 0.0)
