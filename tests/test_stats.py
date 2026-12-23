"""Stats on hand-computable series, plus engine -> stats end to end."""
import math
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from qlab.engine import Costs, run_backtest
from qlab.stats import compute_stats, periods_per_year

EMPTY_TRADES = pl.DataFrame({"pnl": [], "ret": []}, schema={"pnl": pl.Float64, "ret": pl.Float64})
PPY = 365.25  # 3 daily intervals over 3 days


def _curve(eq: list[float], pos: list[float]) -> pl.DataFrame:
    ts = [datetime(2020, 1, 1) + timedelta(days=i) for i in range(len(eq))]
    return pl.DataFrame({"ts": ts, "equity": eq, "position": pos})


def test_periods_per_year_from_timestamps() -> None:
    ts = pl.Series([datetime(2020, 1, 1) + timedelta(days=i) for i in range(731)])
    assert periods_per_year(ts) == pytest.approx(365.25)


def test_known_series() -> None:
    s = compute_stats(_curve([1.0, 1.1, 0.99, 1.089], [0, 1, 1, 0]), EMPTY_TRADES)
    assert s["periods_per_year"] == pytest.approx(PPY)
    assert s["total_return"] == pytest.approx(0.089)
    assert s["cagr"] == pytest.approx(1.089 ** (PPY / 3) - 1)
    assert s["sharpe"] == pytest.approx(1 / (2 * math.sqrt(3)) * math.sqrt(PPY))
    assert s["sortino"] == pytest.approx(1 / math.sqrt(3) * math.sqrt(PPY))
    assert s["volatility"] == pytest.approx(math.sqrt(0.04 / 3) * math.sqrt(PPY))
    assert s["max_drawdown"] == pytest.approx(-0.1)
    assert s["max_drawdown_bars"] == 2 and s["max_drawdown_days"] == pytest.approx(2.0)
    assert s["calmar"] == pytest.approx((1.089 ** (PPY / 3) - 1) / 0.1)
    assert s["exposure"] == 0.5
    assert s["turnover_per_year"] == pytest.approx(2 / (3 / 365.25))


def test_trade_statistics() -> None:
    ret = [0.1, -0.05, 0.2, -0.1]
    s = compute_stats(_curve([1.0, 1.1, 0.99, 1.089], [0, 1, 1, 0]), pl.DataFrame({"pnl": ret, "ret": ret}))
    assert s["trade_count"] == 4 and s["win_rate"] == 0.5
    assert s["profit_factor"] == pytest.approx(2.0)
    assert s["expectancy"] == pytest.approx(0.0375)
    assert s["avg_win"] == pytest.approx(0.15) and s["avg_loss"] == pytest.approx(-0.075)


def test_undefined_values_are_none() -> None:
    s = compute_stats(_curve([1.0, 1.0, 1.0, 1.0], [0, 0, 0, 0]), EMPTY_TRADES)
    assert s["sharpe"] is None and s["sortino"] is None and s["calmar"] is None
    assert s["trade_count"] == 0 and s["win_rate"] is None and s["profit_factor"] is None
    assert s["max_drawdown"] == 0.0 and s["total_return"] == 0.0
    winners = pl.DataFrame({"pnl": [0.1], "ret": [0.1]})
    assert compute_stats(_curve([1.0, 1.1, 1.2, 1.3], [0, 1, 1, 1]), winners)["profit_factor"] is None


def test_too_short_curve_raises() -> None:
    with pytest.raises(ValueError):
        compute_stats(_curve([1.0, 1.1], [0, 1]), EMPTY_TRADES)


def test_engine_to_stats_buy_and_hold() -> None:
    n = 200
    rng = np.random.default_rng(3)
    c = 100.0 * np.exp(np.cumsum(0.004 * rng.standard_normal(n)))
    o = np.concatenate([[100.0], c[:-1]])
    ts = [datetime(2020, 1, 1) + timedelta(days=i) for i in range(n)]
    bars = pl.DataFrame({"ts": ts, "open": o, "high": c * 1.001 + o * 0.0, "low": c * 0.999, "close": c})
    res = run_backtest(bars, np.ones(n), Costs(commission_bps=0.0, slippage_bps=0.0), "EURUSD")
    s = compute_stats(res.equity, res.trades)
    assert s["total_return"] == pytest.approx(c[-1] / o[1] - 1)
    assert s["trade_count"] == 1
    assert s["exposure"] == pytest.approx((n - 1) / n)
    assert s["max_drawdown"] <= 0.0
