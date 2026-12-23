"""Smoke test on real data (EURUSD 2020); skipped when the parquet file is missing."""
import polars as pl
import pytest

from qlab.data import aligned_closes, common_window, load, scan
from qlab.paths import parquet_path


def test_eurusd_2020_smoke() -> None:
    try:
        parquet_path("EURUSD")
        parquet_path("GBPUSD")
    except FileNotFoundError:
        pytest.skip("EURUSD/GBPUSD parquet missing")

    daily = load("EURUSD", "2020-01-01", "2020-12-31", tf="1d")
    assert 235 <= daily.height <= 265
    assert 1.0 < daily["close"].min() and daily["close"].max() < 1.3
    assert (daily["high"] >= daily["low"]).all()
    assert load("EURUSD", "2020-03-02", "2020-03-20", tf="4h").height > 50

    rows = scan("EURUSD", "2020-01-01", "2020-01-31").select("ts_ny", "session_date").collect()
    local_date = pl.col("ts_ny").dt.date()
    expected = (
        pl.when(pl.col("ts_ny").dt.hour() >= 17)
        .then(local_date.dt.offset_by("1d"))
        .otherwise(local_date)
    )
    assert rows.filter(pl.col("session_date") != expected).height == 0
    sundays = rows.filter(pl.col("ts_ny").dt.weekday() == 7)
    assert sundays.height > 0
    assert (sundays["session_date"].dt.weekday() == 1).all()

    window = common_window(["EURUSD", "GBPUSD"])
    assert window.start.year == 2003
    wide = aligned_closes(["EURUSD", "GBPUSD"], "2020-01-01", "2020-12-31")
    assert wide.columns == ["session_date", "EURUSD", "GBPUSD"]
    assert wide.height > 200
