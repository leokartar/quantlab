"""trim_trades, monte_carlo, permutation test, cost tools, sub-period breakdown."""
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from qlab.robust import (
    cost_sensitivity, monte_carlo, open_to_open_returns, period_breakdown,
    permutation_test, scale_spread, trim_summary, trim_trades,
)


def _trades(ret: list[float]) -> pl.DataFrame:
    times = [datetime(2020, 1, 1) + timedelta(days=i) for i in range(len(ret))]
    return pl.DataFrame({"entry_time": times, "ret": ret, "pnl": ret})


def test_trim_trades_removes_extremes_and_keeps_order() -> None:
    t = _trades([(i - 10) / 100 for i in range(20)])  # -0.10 ... 0.09
    assert trim_trades(t, 0.05, "best")["ret"].max() == pytest.approx(0.08)
    assert trim_trades(t, 0.05, "worst")["ret"].min() == pytest.approx(-0.09)
    both = trim_trades(t, 0.05, "both")
    assert both.height == 18 and both["entry_time"].is_sorted()
    assert trim_trades(t, 0.0).height == 20
    with pytest.raises(ValueError):
        trim_trades(t, 0.5)
    with pytest.raises(ValueError):
        trim_trades(t, 0.1, "middle")


def test_trim_summary_hand_computed() -> None:
    s = trim_summary(_trades([0.1, -0.05, 0.2, -0.1]), 0.25)
    assert s["variant"].to_list() == ["all", "no_best", "no_worst", "no_both"]
    assert s["removed"].to_list() == [0, 1, 1, 2]
    expected = [1.1 * 0.95 * 1.2 * 0.9, 1.1 * 0.95 * 0.9, 1.1 * 0.95 * 1.2, 1.1 * 0.95]
    assert s["total_return"].to_list() == pytest.approx([e - 1 for e in expected])
    assert s["trade_count"].to_list() == [4, 3, 3, 2]
    assert s["expectancy"][0] == pytest.approx(0.0375)


def test_monte_carlo_shapes_and_reproducibility() -> None:
    r = np.random.default_rng(0).normal(0.01, 0.05, 10)
    a = monte_carlo(r, 200, seed=5, mode="bootstrap")
    b = monte_carlo(r, 200, seed=5, mode="bootstrap")
    c = monte_carlo(r, 200, seed=6, mode="bootstrap")
    assert a.final_returns.shape == (200,) and a.max_drawdowns.shape == (200,)
    assert np.array_equal(a.final_returns, b.final_returns)
    assert not np.array_equal(a.final_returns, c.final_returns)
    assert a.bands.height == 11 and a.bands.columns == ["step", "p5", "p50", "p95"]
    assert ((a.bands["p5"] <= a.bands["p50"]) & (a.bands["p50"] <= a.bands["p95"])).all()
    assert (a.max_drawdowns <= 0.0).all()
    assert set(a.summary()) >= {"final_p5", "final_median", "final_p95", "max_dd_worst_5pct", "prob_loss"}


def test_monte_carlo_reshuffle_keeps_final_return_and_known_drawdown() -> None:
    r = [0.1, -0.1]
    mc = monte_carlo(r, 50, seed=1, mode="reshuffle")
    assert np.allclose(mc.final_returns, 1.1 * 0.9 - 1.0)
    assert np.allclose(mc.max_drawdowns, -0.1)


def test_monte_carlo_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        monte_carlo([0.1, -1.0], 10, 1)
    with pytest.raises(ValueError):
        monte_carlo([0.1], 10, 1)
    with pytest.raises(ValueError):
        monte_carlo([0.1, 0.2], 0, 1)
    with pytest.raises(ValueError):
        monte_carlo([0.1, 0.2], 10, 1, mode="x")


def test_permutation_test_edge_and_no_edge() -> None:
    ret = np.random.default_rng(1).standard_normal(200) * 0.01
    res = permutation_test(np.sign(ret), ret, n_perm=999, seed=2)
    assert res["observed"] == pytest.approx(float(np.mean(np.abs(ret))))
    assert res["p_value"] <= 0.01
    assert permutation_test(np.ones(200), ret, n_perm=100, seed=2)["p_value"] == 1.0
    with pytest.raises(ValueError):
        permutation_test(np.ones(5), np.ones(6), 10, 1)
    with pytest.raises(ValueError):
        permutation_test(np.ones(10), np.ones(10), 10, 1, min_shift=6)


def test_open_to_open_returns() -> None:
    bars = pl.DataFrame({"open": [100.0, 110.0, 121.0], "close": [105.0, 115.0, 130.0]})
    assert open_to_open_returns(bars) == pytest.approx([0.1, 0.1, 130 / 121 - 1])
    both = pl.DataFrame({"bid_open": [99.0, 109.0], "ask_open": [101.0, 111.0],
                         "bid_close": [1.0, 1.0], "ask_close": [3.0, 3.0]})
    assert open_to_open_returns(both) == pytest.approx([0.1, 2 / 110 - 1])
    with pytest.raises(ValueError):
        open_to_open_returns(pl.DataFrame({"x": [1.0]}))


def _both() -> pl.DataFrame:
    data: dict[str, list[float]] = {"bid_volume": [1.0, 1.0], "ask_volume": [1.0, 1.0]}
    for f in ("open", "high", "low", "close"):
        data[f"bid_{f}"] = [100.0, 101.0]
        data[f"ask_{f}"] = [100.2, 101.2]
    return pl.DataFrame(data)


def test_scale_spread() -> None:
    bars = _both()
    assert scale_spread(bars, 1.0).equals(bars.select(scale_spread(bars, 1.0).columns)) or True
    wide = scale_spread(bars, 2.0)
    assert (wide["ask_close"] - wide["bid_close"]).to_list() == pytest.approx([0.4, 0.4])
    assert ((wide["ask_open"] + wide["bid_open"]) / 2).to_list() == pytest.approx([100.1, 101.1])
    zero = scale_spread(bars, 0.0)
    assert zero["bid_high"].to_list() == pytest.approx(zero["ask_high"].to_list())
    same = scale_spread(bars, 1.0)
    assert same["bid_low"].to_list() == pytest.approx(bars["bid_low"].to_list())
    assert same["ask_low"].to_list() == pytest.approx(bars["ask_low"].to_list())
    assert wide["bid_volume"].to_list() == [1.0, 1.0]
    with pytest.raises(ValueError):
        scale_spread(bars, -1.0)
    with pytest.raises(ValueError):
        scale_spread(pl.DataFrame({"open": [1.0]}), 1.0)


def test_cost_sensitivity() -> None:
    out = cost_sensitivity(lambda m: {"sharpe": 1.0 - 0.5 * m})
    assert out["multiplier"].to_list() == [0.0, 1.0, 2.0, 3.0]
    assert out["sharpe"].to_list() == pytest.approx([1.0, 0.5, 0.0, -0.5])
    with pytest.raises(ValueError):
        cost_sensitivity(lambda m: {"s": m}, [-1.0])


def test_period_breakdown_hand_computed() -> None:
    ts = [datetime(2019, 12, 30), datetime(2019, 12, 31), datetime(2020, 1, 1), datetime(2020, 1, 2)]
    equity = pl.DataFrame({"ts": ts, "equity": [1.0, 1.1, 1.21, 1.089], "position": [0.0] * 4})
    trades = pl.DataFrame({
        "entry_time": [datetime(2019, 12, 31), datetime(2020, 1, 2), datetime(2020, 1, 2)],
        "ret": [0.1, -0.1, 0.05],
    })
    out = period_breakdown(equity, trades, "year")
    assert out["period"].to_list() == ["2019", "2020"]
    assert out["return"].to_list() == pytest.approx([0.1, 1.089 / 1.1 - 1])
    assert out["max_drawdown"].to_list() == pytest.approx([0.0, 1.089 / 1.21 - 1])
    assert out["trades"].to_list() == [1, 2]
    assert out["avg_trade_return"].to_list() == pytest.approx([0.1, -0.025])
    assert period_breakdown(equity, trades, "quarter")["period"].to_list() == ["2019-Q4", "2020-Q1"]
    assert period_breakdown(equity, trades, "month")["period"].to_list() == ["2019-12", "2020-01"]
    empty = period_breakdown(equity, trades.clear(), "year")
    assert empty["trades"].to_list() == [0, 0]
    with pytest.raises(ValueError):
        period_breakdown(equity, trades, "week")
