"""Engine: next-bar-open, exact spread/cost arithmetic, stop rules, buy-and-hold, validation."""
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from qlab.engine import Costs, run_backtest

ZERO = Costs(commission_bps=0.0, slippage_bps=0.0)
ASSET = "EURUSD"


def _ts(n: int) -> list[datetime]:
    return [datetime(2020, 1, 1) + timedelta(days=i) for i in range(n)]


def single(o, h, l, c) -> pl.DataFrame:
    """Plain OHLC bars (no spread)."""
    return pl.DataFrame({"ts": _ts(len(o)), "open": [float(x) for x in o], "high": [float(x) for x in h],
                         "low": [float(x) for x in l], "close": [float(x) for x in c]})


def both(o, h, l, c, spread: float) -> pl.DataFrame:
    """Bid/ask bars: ask = bid + spread."""
    data: dict[str, list] = {"ts": _ts(len(o))}
    for side, add in (("bid", 0.0), ("ask", spread)):
        for name, vals in (("open", o), ("high", h), ("low", l), ("close", c)):
            data[f"{side}_{name}"] = [float(v) + add for v in vals]
    return pl.DataFrame(data)


def flat(n: int, price: float = 100.0) -> list[float]:
    return [price] * n


def walk(n: int, seed: int = 1) -> tuple[np.ndarray, ...]:
    """Gentle random OHLC path; open = previous close."""
    rng = np.random.default_rng(seed)
    c = 100.0 * np.exp(np.cumsum(0.005 * rng.standard_normal(n)))
    o = np.concatenate([[100.0], c[:-1]])
    return o, np.maximum(o, c) * 1.001, np.minimum(o, c) * 0.999, c


def test_signal_fills_at_next_bar_open() -> None:
    o = [100, 101, 102, 103, 104, 105]
    bars = single(o, o, o, o)
    res = run_backtest(bars, [0, 1, 1, 0, 0, 0], ZERO, ASSET)
    t = res.trades
    assert t.height == 1
    assert t["entry_px"][0] == 102.0 and t["exit_px"][0] == 104.0
    assert t["entry_time"][0] == bars["ts"][2] and t["exit_time"][0] == bars["ts"][4]
    assert t["bars_held"][0] == 2 and t["exit_reason"][0] == "signal"
    assert t["ret"][0] == pytest.approx(104 / 102 - 1)
    assert t["mfe"][0] == pytest.approx(103 / 102 - 1) and t["mae"][0] == 0.0
    assert res.equity["position"].to_list() == [0, 0, 1, 1, 0, 0]
    assert res.equity["equity"][-1] == pytest.approx(104 / 102)


def test_first_bar_signal_enters_on_second_bar() -> None:
    o = [100, 101, 102, 103]
    res = run_backtest(single(o, o, o, o), [1, 1, 1, 1], ZERO, ASSET)
    assert res.trades["entry_px"][0] == 101.0


def test_no_lookahead_future_prices_do_not_change_past_equity() -> None:
    n, cut = 120, 60
    o, h, l, c = walk(n)
    target = np.random.default_rng(7).choice([-1.0, 0.0, 1.0], size=n)
    f = np.where(np.arange(n) >= cut, 1.5, 1.0)
    a = run_backtest(single(o, h, l, c), target, ZERO, ASSET)
    b = run_backtest(single(o * f, h * f, l * f, c * f), target, ZERO, ASSET)
    assert np.array_equal(a.equity["equity"].to_numpy()[:cut], b.equity["equity"].to_numpy()[:cut])
    assert np.array_equal(a.equity["position"].to_numpy()[:cut], b.equity["position"].to_numpy()[:cut])


def test_exact_spread_cost() -> None:
    p = flat(5)
    res = run_backtest(both(p, p, p, p, 0.2), [0, 1, 0, 0, 0], ZERO, ASSET)
    t = res.trades
    assert t["entry_px"][0] == pytest.approx(100.2) and t["exit_px"][0] == pytest.approx(100.0)
    assert t["ret"][0] == pytest.approx(100.0 / 100.2 - 1)
    assert res.equity["equity"][-1] == pytest.approx(100.0 / 100.2)


def test_commission_and_slippage_exact() -> None:
    p = flat(5)
    res = run_backtest(single(p, p, p, p), [0, 1, 0, 0, 0], Costs(commission_bps=1.0, slippage_bps=2.0), ASSET)
    expected = (1 - 1e-4) * ((1 - 2e-4) / (1 + 2e-4) - 1e-4)
    assert res.trades["entry_px"][0] == pytest.approx(100 * (1 + 2e-4))
    assert res.equity["equity"][-1] == pytest.approx(expected, rel=1e-12)
    assert res.trades["ret"][0] == pytest.approx(expected - 1, rel=1e-9)


def _stop_bars(hi3: float, lo3: float, open3: float = 100.0) -> pl.DataFrame:
    """Entry at open of bar 1 (100); bar 3 is the dramatic one."""
    o = [100, 100, 100, open3, 100, 100]
    h = [100, 100, 100, hi3, 100, 100]
    l = [100, 100, 100, lo3, 100, 100]
    return single(o, h, l, flat(6))


def test_stop_first_when_both_hit_long() -> None:
    res = run_backtest(_stop_bars(110, 90), [1] * 6, ZERO, ASSET, stop_loss=0.05, take_profit=0.05)
    t = res.trades
    assert t.height == 1  # no re-entry while the target is unchanged
    assert t["exit_px"][0] == pytest.approx(95.0) and t["exit_reason"][0] == "stop"


def test_take_profit_only() -> None:
    res = run_backtest(_stop_bars(110, 99), [1] * 6, ZERO, ASSET, stop_loss=0.05, take_profit=0.05)
    assert res.trades["exit_px"][0] == pytest.approx(105.0)
    assert res.trades["exit_reason"][0] == "take_profit"


def test_gap_through_stop_fills_at_open() -> None:
    res = run_backtest(_stop_bars(91, 88, open3=90), [1] * 6, ZERO, ASSET, stop_loss=0.05)
    assert res.trades["exit_px"][0] == pytest.approx(90.0)


def test_short_stop_first() -> None:
    res = run_backtest(_stop_bars(110, 90), [-1] * 6, ZERO, ASSET, stop_loss=0.05, take_profit=0.05)
    assert res.trades["exit_px"][0] == pytest.approx(105.0)
    assert res.trades["exit_reason"][0] == "stop" and res.trades["side"][0] == -1


def test_reentry_only_after_target_changes() -> None:
    l = [100, 100, 100, 90, 100, 100, 100, 100]
    bars = single(flat(8), flat(8), l, flat(8))
    res = run_backtest(bars, [1, 1, 1, 1, 0, 1, 1, 1], ZERO, ASSET, stop_loss=0.05)
    assert res.trades["exit_reason"].to_list() == ["stop", "end"]
    assert res.trades["entry_time"][1] == bars["ts"][6]


def test_buy_and_hold_equals_price_ratio() -> None:
    o, h, l, c = walk(250)
    res = run_backtest(single(o, h, l, c), np.ones(250), ZERO, ASSET)
    eq = res.equity["equity"].to_numpy()
    assert eq[0] == 1.0
    assert np.allclose(eq[1:], c[1:] / o[1])
    assert res.trades.height == 1 and res.trades["exit_reason"][0] == "end"
    assert res.trades["ret"][0] == pytest.approx(c[-1] / o[1] - 1)


def test_short_and_leverage_arithmetic() -> None:
    o, h, l, c = walk(100)
    bars = single(o, h, l, c)
    ratio = c[-1] / o[1] - 1
    short = run_backtest(bars, -np.ones(100), ZERO, ASSET)
    assert short.equity["equity"][-1] == pytest.approx(1 - ratio)
    half = run_backtest(bars, np.ones(100), ZERO, ASSET, leverage=0.5)
    assert half.equity["equity"][-1] == pytest.approx(1 + 0.5 * ratio)


def test_unadjusted_assets_refused_unless_allowed() -> None:
    bars = single(flat(5), flat(5), flat(5), flat(5))
    target = [0, 1, 1, 1, 1]
    for asset in ("AAPL", "BRENT"):
        with pytest.raises(ValueError, match="allow_unadjusted"):
            run_backtest(bars, target, ZERO, asset)
    assert run_backtest(bars, target, ZERO, "AAPL", allow_unadjusted=True).trades.height == 1


def test_trade_table_columns() -> None:
    res = run_backtest(single(flat(4), flat(4), flat(4), flat(4)), [1, 1, 1, 1], ZERO, ASSET)
    assert res.trades.columns == [
        "entry_time", "exit_time", "side", "size", "entry_px", "exit_px",
        "pnl", "ret", "bars_held", "mae", "mfe", "exit_reason",
    ]
    assert res.equity.columns == ["ts", "equity", "position"]


def test_no_trades_gives_empty_table() -> None:
    res = run_backtest(single(flat(4), flat(4), flat(4), flat(4)), [0, 0, 0, 0], ZERO, ASSET)
    assert res.trades.height == 0 and res.equity["equity"].to_list() == [1.0] * 4


def test_invalid_inputs_raise() -> None:
    bars = single(flat(4), flat(4), flat(4), flat(4))
    with pytest.raises(ValueError):
        run_backtest(bars, [1, 1, 1], ZERO, ASSET)
    with pytest.raises(ValueError):
        run_backtest(bars, [1, 1, 1, 1.5], ZERO, ASSET)
    with pytest.raises(ValueError):
        run_backtest(bars, [1, 1, 1, float("nan")], ZERO, ASSET)
    with pytest.raises(ValueError):
        run_backtest(bars, [1] * 4, ZERO, ASSET, stop_loss=0.0)
    with pytest.raises(ValueError):
        run_backtest(bars, [1] * 4, ZERO, ASSET, take_profit=-1.0)
    with pytest.raises(ValueError):
        run_backtest(bars, [1] * 4, ZERO, ASSET, leverage=0.0)
    with pytest.raises(ValueError):
        run_backtest(bars.select("ts", "open"), [1] * 4, ZERO, ASSET)
    with pytest.raises(ValueError):
        Costs(commission_bps=-1.0, slippage_bps=0.0)
    with pytest.raises(KeyError):
        run_backtest(bars, [1] * 4, ZERO, "NOPE")
