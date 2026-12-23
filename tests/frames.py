"""Synthetic 1-minute frames for tests (not a test module)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import polars as pl

NY = ZoneInfo("America/New_York")
UTC = timezone.utc
SESSION_ROLL = timedelta(hours=7)  # 17:00 NY + 7h = midnight -> next session_date


def minute_times(start_ny: datetime, n: int) -> list[datetime]:
    """n consecutive real minutes starting at a New York wall-clock time."""
    start = start_ny.astimezone(UTC)
    return [start + timedelta(minutes=i) for i in range(n)]


def make_frame(times: list[datetime], vals) -> pl.DataFrame:
    """Bid bar = (v, v+.5, v-.5, v+.25), ask = bid + 1, volume 1 per row."""
    vals = [float(v) for v in vals]
    ny = [t.astimezone(NY) for t in times]
    data: dict[str, list] = {
        "ts": [t.astimezone(UTC).replace(tzinfo=None) for t in times],
        "session_date": [(t + SESSION_ROLL).date() for t in ny],
    }
    for side, shift in (("bid", 0.0), ("ask", 1.0)):
        data[f"{side}_open"] = [v + shift for v in vals]
        data[f"{side}_high"] = [v + shift + 0.5 for v in vals]
        data[f"{side}_low"] = [v + shift - 0.5 for v in vals]
        data[f"{side}_close"] = [v + shift + 0.25 for v in vals]
        data[f"{side}_volume"] = [1.0] * len(vals)
    value_cols = [c for c in data if c not in ("ts", "session_date")]
    return (
        pl.DataFrame(data)
        .with_columns(pl.col("ts").dt.replace_time_zone("UTC").alias("ts_utc"))
        .with_columns(pl.col("ts_utc").dt.convert_time_zone("America/New_York").alias("ts_ny"))
        .select(["ts_utc", "ts_ny", "session_date", *value_cols])
    )
