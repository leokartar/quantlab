"""Exploration helpers: pure functions on synthetic data, plus real-data smoke tests."""
from datetime import date, datetime, timedelta

import numpy as np
import polars as pl
import pytest

from qlab.explore import (
    average_path_since_start, closes_to_returns, corr_frame, correlation_matrix, distribution_stats,
    drawdown_table, normalize_and_average, profile_table, return_profile, rolling_corr_frame,
    rolling_correlation, rolling_vol_frame, rolling_volatility, seasonal_average, seasonal_paths,
    seasonal_window,
)
from qlab.paths import parquet_path


def _need(*assets: str) -> None:
    try:
        for a in assets:
            parquet_path(a)
    except FileNotFoundError:
        pytest.skip("parquet missing")


def test_seasonal_window_and_year_crossing() -> None:
    assert seasonal_window(2020, "03-01", "05-31") == (date(2020, 3, 1), date(2020, 5, 31))
    assert seasonal_window(2020, "12-15", "01-15") == (date(2020, 12, 15), date(2021, 1, 15))
    with pytest.raises(ValueError):
        seasonal_window(2020, "03-01", "03-01")


def test_seasonal_paths_forward_fill() -> None:
    daily = pl.DataFrame({"session_date": [date(2020, 3, 1), date(2020, 3, 3), date(2020, 3, 5)],
                          "close": [100.0, 110.0, 121.0]})
    out = seasonal_paths(daily, [2020], "03-01", "03-05")
    assert out.columns == ["offset", "2020", "average"]
    assert out["offset"].to_list() == [0, 1, 2, 3, 4]
    assert out["2020"].to_list() == pytest.approx([100, 100, 110, 110, 121])
    assert out["average"].to_list() == pytest.approx(out["2020"].to_list())


def test_seasonal_paths_rebased_and_averaged() -> None:
    rows = []
    for year, k in ((2020, 1.0), (2021, 2.0)):
        mar1 = date(year, 3, 1)
        for i in range(-29, 61):
            d = mar1 + timedelta(days=i)
            rows.append({"session_date": d, "close": k * (50.0 + i)})
    out = seasonal_paths(pl.DataFrame(rows), [2020, 2021], "03-01", "03-31")
    expected = [100.0 + 2.0 * i for i in range(31)]
    assert out.height == 31
    assert out["2020"].to_list() == pytest.approx(expected)
    assert out["2021"].to_list() == pytest.approx(expected)
    assert out["average"].to_list() == pytest.approx(expected)
    with pytest.raises(ValueError):
        seasonal_paths(pl.DataFrame(rows), [1999], "03-01", "03-31")


def test_normalize_and_average() -> None:
    wide = pl.DataFrame({"session_date": [date(2020, 1, d) for d in (1, 2, 3)],
                         "a": [1.0, 2.0, 4.0], "b": [10.0, 10.0, 5.0]})
    out = normalize_and_average(wide)
    assert out["a"].to_list() == pytest.approx([100, 200, 400])
    assert out["b"].to_list() == pytest.approx([100, 100, 50])
    assert out["average"].to_list() == pytest.approx([100, 150, 225])


def test_profile_table_hand_computed() -> None:
    df = pl.DataFrame({"k": [1, 1, 2, 2, 2], "ret": [0.1, 0.3, -0.1, -0.2, 0.0]})
    out = profile_table(df, "k")
    assert out["k"].to_list() == [1, 2] and out["n"].to_list() == [2, 3]
    assert out["mean"].to_list() == pytest.approx([0.2, -0.1])
    assert out["std"].to_list() == pytest.approx([0.02 ** 0.5, 0.1])
    assert out["hit_rate"].to_list() == pytest.approx([1.0, 0.0])
    assert out["t_stat"].to_list() == pytest.approx([2.0, -(3 ** 0.5)])


def test_distribution_stats_known_values() -> None:
    s = distribution_stats([1, 2, 3, 4, 5, float("nan")])
    assert s["n"] == 5 and s["mean"] == 3.0 and s["q50"] == 3.0
    assert s["std"] == pytest.approx(1.5811388)
    assert s["skew"] == pytest.approx(0.0, abs=1e-12)
    assert s["excess_kurtosis"] == pytest.approx(-1.3)
    assert s["min"] == 1.0 and s["max"] == 5.0 and 0.0 <= s["jarque_bera_p"] <= 1.0
    with pytest.raises(ValueError):
        distribution_stats([1.0, 2.0])


def test_returns_and_correlation_frame() -> None:
    wide = pl.DataFrame({"session_date": [date(2020, 1, d) for d in (1, 2, 3)], "a": [100.0, 110.0, 121.0]})
    assert closes_to_returns(wide)["a"].to_list() == pytest.approx([0.1, 0.1])
    rets = pl.DataFrame({"a": [1.0, 2.0, 3.0, 4.0], "b": [2.0, 4.0, 6.0, 8.0], "c": [4.0, 3.0, 2.0, 1.0]})
    corr = corr_frame(rets)
    assert corr.columns == ["asset", "a", "b", "c"] and corr["asset"].to_list() == ["a", "b", "c"]
    assert corr["b"].to_list() == pytest.approx([1.0, 1.0, -1.0])
    with pytest.raises(ValueError):
        corr_frame(rets.select("a"))


def test_rolling_helpers_match_numpy() -> None:
    rng = np.random.default_rng(4)
    a, b = rng.standard_normal(50), rng.standard_normal(50)
    rets = pl.DataFrame({"ts": [datetime(2020, 1, 1) + timedelta(days=i) for i in range(50)], "a": a, "b": b})
    out = rolling_corr_frame(rets, "a", "b", 10)
    assert out.columns == ["ts", "corr"] and out["corr"].null_count() == 9
    assert out["corr"][-1] == pytest.approx(np.corrcoef(a[-10:], b[-10:])[0, 1])
    vol = rolling_vol_frame(rets, "a", 10, 2.0)
    assert vol["vol"][-1] == pytest.approx(np.std(a[-10:], ddof=1) * 2.0)


def test_drawdown_table_hand_computed() -> None:
    values = [1.0, 1.2, 0.9, 1.0, 1.3, 1.1, 1.05]
    ts = [datetime(2020, 1, 1) + timedelta(days=i) for i in range(7)]
    out = drawdown_table(pl.DataFrame({"ts": ts, "equity": values}))
    assert out.columns == ["peak_time", "trough_time", "recovery_time", "depth", "bars_to_trough", "bars_underwater"]
    assert out["depth"].to_list() == pytest.approx([0.9 / 1.2 - 1, 1.05 / 1.3 - 1])
    assert out["peak_time"].to_list() == [ts[1], ts[4]]
    assert out["recovery_time"].to_list() == [ts[4], None]
    assert out["bars_to_trough"].to_list() == [1, 2] and out["bars_underwater"].to_list() == [3, 2]
    assert drawdown_table(pl.DataFrame({"ts": ts, "equity": values}), top=1).height == 1
    assert drawdown_table(pl.DataFrame({"ts": ts[:3], "equity": [1.0, 1.1, 1.2]})).height == 0


def test_real_data_smoke() -> None:
    _need("EURUSD", "GBPUSD", "USDJPY")
    paths = seasonal_average("EURUSD", "03-01", "03-31", [2019, 2020, 2021])
    assert paths.columns == ["offset", "2019", "2020", "2021", "average"] and paths.height == 31
    assert paths.row(0)[1:] == (100.0, 100.0, 100.0, 100.0)
    assert paths["average"].is_between(80.0, 120.0).all()
    weekday = return_profile("EURUSD", "weekday", "2020-01-01", "2020-12-31")
    assert weekday["weekday"].to_list() == [1, 2, 3, 4, 5]
    assert return_profile("EURUSD", "month", "2020-01-01", "2020-12-31").height == 12
    assert return_profile("EURUSD", "hour", "2020-01-01", "2020-03-31").height == 24
    assets = ["EURUSD", "GBPUSD", "USDJPY"]
    corr = correlation_matrix(assets, "2020-01-01", "2020-12-31")
    m = corr.select(assets).to_numpy()
    assert corr.columns == ["asset", *assets] and np.allclose(np.diag(m), 1.0) and np.allclose(m, m.T)
    assert (np.abs(m) <= 1.0 + 1e-9).all()
    avg = average_path_since_start(["EURUSD", "GBPUSD"], "2020-01-01", "2020-12-31")
    assert avg.columns == ["session_date", "EURUSD", "GBPUSD", "average"]
    assert avg.row(0)[1:] == (100.0, 100.0, 100.0)
    rc = rolling_correlation("EURUSD", "GBPUSD", 20, "2020-01-01", "2020-12-31")
    assert -1.0 <= rc["corr"][-1] <= 1.0
    rv = rolling_volatility("EURUSD", 20, "2020-01-01", "2020-12-31")
    assert 0.0 < rv["vol"][-1] < 0.5
