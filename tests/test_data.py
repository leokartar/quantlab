"""build_bars: cleaning, price modes, timezone, errors (synthetic data)."""
from datetime import datetime

import polars as pl
import pytest
from frames import NY, make_frame, minute_times

from qlab.data import build_bars

START = datetime(2017, 1, 9, 17, 0, tzinfo=NY)


def _quotes() -> pl.DataFrame:
    """Row 1 has a missing bid, row 2 has bid_close > ask_close."""
    df = make_frame(minute_times(START, 3), [0.0, 1.0, 2.0])
    df = df.with_columns(
        pl.when(pl.col("bid_close") == 1.25).then(None).otherwise(pl.col("bid_close")).alias("bid_close")
    )
    return df.with_columns(
        pl.when(pl.col("bid_open") == 2.0)
        .then(pl.col("bid_close") - 1.0)
        .otherwise(pl.col("ask_close"))
        .alias("ask_close")
    )


def test_drop_removes_missing_and_crossed(capsys: pytest.CaptureFixture[str]) -> None:
    out = build_bars(_quotes().lazy(), "fx", "1min", "mid", "ny", "drop", "T")
    assert out.height == 1
    assert out["open"][0] == 0.5
    assert "dropped 2 of 3" in capsys.readouterr().out


def test_keep_retains_all_rows() -> None:
    out = build_bars(_quotes().lazy(), "fx", "1min", "mid", "ny", "keep", "T")
    assert out.height == 3


def test_price_modes_and_columns() -> None:
    lf = make_frame(minute_times(START, 20), range(20)).lazy()
    ohlcv = ["ts", "session_date", "open", "high", "low", "close", "volume"]
    bid = build_bars(lf, "fx", "5min", "bid")
    ask = build_bars(lf, "fx", "5min", "ask")
    mid = build_bars(lf, "fx", "5min", "mid")
    assert bid.columns == ask.columns == mid.columns == ohlcv
    assert bid["open"].to_list() == [5.0, 10.0]
    assert ask["open"].to_list() == [6.0, 11.0]
    assert mid["open"].to_list() == [5.5, 10.5]
    assert mid["volume"].to_list() == [5.0, 5.0]
    both = build_bars(lf, "fx", "5min", "both")
    assert both.columns[:2] == ["ts", "session_date"]
    assert {"bid_close", "ask_close", "bid_volume", "ask_volume"} <= set(both.columns)


def test_timezone_option() -> None:
    lf = make_frame(minute_times(START, 20), range(20)).lazy()
    assert build_bars(lf, "fx", "5min", tz="ny").schema["ts"].time_zone == "America/New_York"
    assert build_bars(lf, "fx", "5min", tz="utc").schema["ts"].time_zone == "UTC"


def test_invalid_arguments_and_empty_result_raise() -> None:
    lf = make_frame(minute_times(START, 3), [0.0, 1.0, 2.0]).lazy()
    with pytest.raises(ValueError):
        build_bars(lf, "fx", price="foo")
    with pytest.raises(ValueError):
        build_bars(lf, "fx", tz="foo")
    with pytest.raises(ValueError):
        build_bars(lf, "fx", on_bad="foo")
    with pytest.raises(ValueError):
        build_bars(lf, "fx", tf="1d")  # one bar only -> edges dropped -> empty
