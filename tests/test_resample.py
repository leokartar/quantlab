"""Resampling vs hand-computed values, DST days and session rules."""
from datetime import date, datetime

import pytest
from frames import NY, make_frame, minute_times

from qlab.resample import resample


def test_30min_values_hand_computed() -> None:
    df = make_frame(minute_times(datetime(2017, 1, 9, 17, 0, tzinfo=NY), 120), range(120))
    out = resample(df, "30min", "fx", drop_edges=False)
    assert out["bid_open"].to_list() == [0.0, 30.0, 60.0, 90.0]
    assert out["bid_high"].to_list() == [29.5, 59.5, 89.5, 119.5]
    assert out["bid_low"].to_list() == [-0.5, 29.5, 59.5, 89.5]
    assert out["bid_close"].to_list() == [29.25, 59.25, 89.25, 119.25]
    assert out["bid_volume"].to_list() == [30.0] * 4
    assert out["ask_open"][0] == 1.0
    assert out["ts_ny"][0].hour == 17


def test_edges_dropped_by_default_and_bad_tf_raises() -> None:
    df = make_frame(minute_times(datetime(2017, 1, 9, 17, 0, tzinfo=NY), 120), range(120))
    assert resample(df, "30min", "fx")["bid_open"].to_list() == [30.0, 60.0]
    with pytest.raises(ValueError):
        resample(df, "2h", "fx")


def test_spring_forward_2017_03_12_hourly_bars_follow_wall_clock() -> None:
    df = make_frame(minute_times(datetime(2017, 3, 11, 17, 0, tzinfo=NY), 1380), [0.0] * 1380)
    out = resample(df, "1h", "fx", drop_edges=False)
    assert [t.hour for t in out["ts_ny"]] == [*range(17, 24), 0, 1, *range(3, 17)]
    assert out["bid_volume"].to_list() == [60.0] * 23
    assert out["session_date"].unique().to_list() == [date(2017, 3, 12)]


def test_fall_back_2017_11_05_repeated_hour_merges() -> None:
    df = make_frame(minute_times(datetime(2017, 11, 4, 17, 0, tzinfo=NY), 1500), [0.0] * 1500)
    out = resample(df, "1h", "fx", drop_edges=False)
    assert out.height == 24
    assert sorted(out["bid_volume"].to_list())[-1] == 120.0
    assert out["session_date"].unique().to_list() == [date(2017, 11, 5)]
    daily = resample(df, "1d", "fx", drop_edges=False)
    assert daily["bid_volume"].to_list() == [1500.0]


def test_sunday_evening_belongs_to_monday_week() -> None:
    times = [
        datetime(2017, 1, 8, 17, 30, tzinfo=NY),  # Sunday evening -> Monday session
        datetime(2017, 1, 13, 16, 0, tzinfo=NY),  # Friday
        datetime(2017, 1, 16, 10, 0, tzinfo=NY),  # next Monday
    ]
    df = make_frame(times, [1, 2, 3])
    daily = resample(df, "1d", "fx", drop_edges=False)
    assert daily["session_date"].to_list() == [date(2017, 1, 9), date(2017, 1, 13), date(2017, 1, 16)]
    weekly = resample(df, "1w", "fx", drop_edges=False)
    assert weekly["session_date"].to_list() == [date(2017, 1, 9), date(2017, 1, 16)]
    assert weekly["bid_open"].to_list() == [1.0, 3.0]
    assert weekly["bid_close"].to_list() == [2.25, 3.25]
    assert weekly["bid_volume"].to_list() == [2.0, 1.0]


def test_regular_session_bars_start_at_0930() -> None:
    df = make_frame(minute_times(datetime(2017, 6, 5, 9, 30, tzinfo=NY), 390), [0.0] * 390)
    out = resample(df, "1h", "regular", drop_edges=False)
    assert out["bid_volume"].to_list() == [60.0] * 6 + [30.0]
    assert (out["ts_ny"][0].hour, out["ts_ny"][0].minute) == (9, 30)
