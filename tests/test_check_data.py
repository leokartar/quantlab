"""check_data: split/jump detection and per-file checks on synthetic parquet files."""
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
from frames import NY, make_frame

from qlab.assets import Asset
from qlab.check_data import check_asset, find_events, html_table


def _asset(split_risk: bool = False, start: date = date(2017, 1, 1)) -> Asset:
    return Asset("TEST", "FOREX", "fx", start, 0.0001, "tight", split_risk, False)


def test_find_events_split_reverse_split_and_jump() -> None:
    rng = np.random.default_rng(0)
    shocks = {50: 1.05, 100: 0.25, 150: 2.0}
    close, closes = 100.0, []
    for i, g in enumerate(1.0 + 0.001 * rng.standard_normal(200)):
        close *= g * shocks.get(i, 1.0)
        closes.append(close)
    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(200)]
    out = find_events(pl.DataFrame({"session_date": days, "close": closes}))
    assert out["kind"].to_list() == ["jump", "split", "reverse_split"]
    assert out["session_date"].to_list() == [days[50], days[100], days[150]]
    assert out["factor"].to_list() == [None, 4.0, 2.0]
    quiet = pl.DataFrame({"session_date": days, "close": closes[:50] + [closes[49]] * 150})
    assert find_events(quiet).height == 0
    assert find_events(quiet.head(2)).height == 0


def _write(tmp_path: Path, split: bool, defects: bool) -> Path:
    rng = np.random.default_rng(1)
    n = 55
    vals = 100.0 * np.cumprod(1.0 + 0.001 * rng.standard_normal(n))
    if split:
        vals[30:] *= 0.25
    times = [datetime(2017, 1, 9, 10, 0, tzinfo=NY) + timedelta(days=i) for i in range(n)]
    df = make_frame(times, vals)
    if defects:
        idx = pl.int_range(pl.len())
        df = df.with_columns(
            pl.when(idx == 5).then(None).otherwise(pl.col("bid_open")).alias("bid_open"),
            pl.when(idx == 6).then(pl.col("ask_close")).otherwise(pl.col("bid_close")).alias("bid_close"),
            pl.when(idx == 6).then(pl.col("bid_close")).otherwise(pl.col("ask_close")).alias("ask_close"),
        )
    path = tmp_path / "TEST.parquet"
    df.write_parquet(path)
    return path


def test_clean_file_passes(tmp_path: Path) -> None:
    row, events = check_asset(_write(tmp_path, False, False), _asset())
    assert row["status"] == "PASS" and row["rows"] == 55 and events.height == 0
    assert row["null_rows"] == 0 and row["crossed_rows"] == 0 and row["max_gap_days"] == 1
    assert row["first_utc"] == "2017-01-09 15:00"


def test_split_warns_unless_flagged(tmp_path: Path) -> None:
    path = _write(tmp_path, True, False)
    row, events = check_asset(path, _asset(split_risk=False))
    assert row["status"] == "WARN" and row["splits"] == 1 and "split_risk" in str(row["notes"])
    assert events["kind"].to_list() == ["split"]
    assert check_asset(path, _asset(split_risk=True))[0]["status"] == "PASS"


def test_defects_start_month_and_missing_file_fail(tmp_path: Path) -> None:
    row, _ = check_asset(_write(tmp_path, False, True), _asset())
    assert row["status"] == "FAIL" and row["null_rows"] == 1 and row["crossed_rows"] == 1
    assert "missing bid/ask" in str(row["notes"]) and "crossed" in str(row["notes"])
    clean = _write(tmp_path, False, False)
    late, _ = check_asset(clean, _asset(start=date(2017, 2, 1)))
    assert late["status"] == "FAIL" and "first data month" in str(late["notes"])
    assert check_asset(None, _asset())[0]["status"] == "FAIL"


def test_html_table_escapes() -> None:
    out = html_table(pl.DataFrame({"a": ["<b>"], "b": [None]}))
    assert "&lt;b&gt;" in out and "<b>" not in out
