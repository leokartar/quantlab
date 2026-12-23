"""A big one-day jump is counted but is not a WARN (real market events are common)."""
from datetime import date, datetime, timedelta

import numpy as np
from frames import NY, make_frame

from qlab.assets import Asset
from qlab.check_data import check_asset


def test_jump_is_counted_but_not_warned(tmp_path) -> None:
    rng = np.random.default_rng(1)
    vals = 100.0 * np.cumprod(1.0 + 0.001 * rng.standard_normal(55))
    vals[30:] *= 1.05
    times = [datetime(2017, 1, 9, 10, 0, tzinfo=NY) + timedelta(days=i) for i in range(55)]
    path = tmp_path / "TEST.parquet"
    make_frame(times, vals).write_parquet(path)
    asset = Asset("TEST", "FOREX", "fx", date(2017, 1, 1), 0.0001, "tight", False, False)
    row, events = check_asset(path, asset)
    assert row["jumps"] == 1 and events.height == 1
    assert row["status"] == "PASS"
