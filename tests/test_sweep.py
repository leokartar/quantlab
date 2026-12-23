"""param_sweep, stability_summary, oos_split, walk_forward."""
from datetime import date, datetime, timedelta

import polars as pl
import pytest

from qlab.sweep import grid_size, oos_split, param_sweep, stability_summary, walk_forward

GRID3 = {"a": [1, 2, 3], "b": [1, 2, 3]}


def test_param_sweep_values_and_nulls() -> None:
    grid = {"a": [1, 2, 3], "b": [10, 20]}
    out = param_sweep(lambda a, b: a * b, grid)
    assert grid_size(grid) == 6 and out.columns == ["a", "b", "metric"] and out.height == 6
    assert out.filter((pl.col("a") == 3) & (pl.col("b") == 20))["metric"][0] == 60.0
    out = param_sweep(lambda a, b: None if a == 1 else (float("nan") if a == 2 else 1.0), grid)
    assert out["metric"].null_count() == 4
    with pytest.raises(ValueError):
        param_sweep(lambda: 1.0, {})
    with pytest.raises(ValueError):
        param_sweep(lambda a: 1.0, {"a": []})


def test_stability_plateau() -> None:
    sweep = param_sweep(lambda a, b: 10.0 - (a - 2) ** 2 - (b - 2) ** 2, GRID3)
    s = stability_summary(sweep)
    assert s["cells"] == 9 and s["best"] == 10.0 and s["best_params"] == {"a": 2, "b": 2}
    assert s["neighbour_mean"] == pytest.approx(8.5) and s["neighbour_ratio"] == pytest.approx(0.85)
    assert s["median"] == pytest.approx(9.0) and s["share_positive"] == 1.0


def test_stability_spike() -> None:
    s = stability_summary(param_sweep(lambda a, b: 10.0 if (a, b) == (2, 2) else 0.0, GRID3))
    assert s["neighbour_ratio"] == 0.0 and s["share_positive"] == pytest.approx(1 / 9)
    flat_loss = stability_summary(param_sweep(lambda a, b: -1.0, GRID3))
    assert flat_loss["neighbour_ratio"] is None
    with pytest.raises(ValueError):
        stability_summary(param_sweep(lambda a, b: None, GRID3))


def test_oos_split_date_and_datetime_columns() -> None:
    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(10)]
    df = pl.DataFrame({"session_date": days})
    ins, oos = oos_split(df, "2020-01-06")
    assert ins.height == 5 and oos.height == 5 and oos["session_date"].min() == date(2020, 1, 6)
    dt = pl.DataFrame({"ts": [datetime(2020, 1, 1) + timedelta(days=i) for i in range(10)]})
    ins2, oos2 = oos_split(dt, date(2020, 1, 4), col="ts")
    assert ins2.height == 3 and oos2.height == 7


def test_walk_forward_windows_do_not_overlap_and_train_precedes_test() -> None:
    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(366)]
    bars = pl.DataFrame({"session_date": days})
    train_max, test_min, train_heights = [], [], []

    def fit(train: pl.DataFrame) -> dict[str, int]:
        train_max.append(train["session_date"].max())
        train_heights.append(train.height)
        return {"p": train.height}

    def evaluate(test: pl.DataFrame, params: dict[str, int]) -> dict[str, float]:
        test_min.append(test["session_date"].min())
        return {"metric": float(test.height)}

    out = walk_forward(bars, fit, evaluate, train_days=100, test_days=50)
    assert out.height == 6 and out["window"].to_list() == list(range(6))
    assert all(a < b for a, b in zip(train_max, test_min))
    assert train_heights == [100] * 6
    assert out["test_start"].diff().drop_nulls().to_list() == [timedelta(days=50)] * 5
    assert out["test_bars"].to_list() == [50] * 5 + [16]
    assert {"params", "metric", "train_start"} <= set(out.columns)
    with pytest.raises(ValueError):
        walk_forward(bars, fit, evaluate, train_days=0, test_days=10)
    with pytest.raises(ValueError):
        walk_forward(bars, fit, evaluate, train_days=1000, test_days=10)
