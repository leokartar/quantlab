"""Generated asset entries, data provenance in meta.json, and --from-year in check_data."""
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from frames import NY, make_frame

import qlab.check_data as check_data
from qlab.assets import get_asset, load_assets, reload_assets
from qlab.datahub.generated import estimate_tick, refresh, risk_flags
from qlab.datahub.manifest import Entry, save_manifest
from qlab.datahub.source import YearData
from qlab.meta import data_fingerprint


@pytest.fixture()
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("QL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(check_data, "workspace_root", lambda: tmp_path)
    reload_assets()
    yield tmp_path / "data"
    reload_assets()


def _parquet(data: Path, name: str, asset_class: str) -> Path:
    times = [datetime(2023, 1, 3, 10, 0, tzinfo=NY) + timedelta(days=i) for i in range(5)]
    path = data / "parquet" / asset_class / f"{name}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    make_frame(times, [100.0] * 5).write_parquet(path)
    return path


def _entry(name: str, asset_class: str, from_year: int | None, session: str = "fx") -> Entry:
    years = {2023: YearData(1, 1, "2023-12-31")}
    return Entry(name, asset_class, years, from_year, 5, 100, "built", "gen", "o/r", session)


@pytest.mark.parametrize("key, asset_class, flags", [
    ("SONYJPJPY", "STOCKS", (True, False)), ("IWMUSUSD", "ETF", (True, False)),
    ("XAUEUR", "METALS", (False, False)), ("XALCMDUSD", "METALS", (False, True)),
    ("COFFEE", "AGRICULTURE", (False, True)), ("EURNOK", "FOREX", (False, False)),
])
def test_risk_flags(key: str, asset_class: str, flags: tuple[bool, bool]) -> None:
    assert risk_flags(key, asset_class) == flags


def test_estimate_tick() -> None:
    assert estimate_tick(pl.Series([1.23456, 1.2, None])) == pytest.approx(0.00001)
    assert estimate_tick(pl.Series([5489.0, 5490.0])) == 1.0


def test_refresh_adds_only_non_curated(data: Path) -> None:
    _parquet(data, "EURUSD", "FOREX")
    extra = _parquet(data, "SONY.JP", "STOCKS")
    assert refresh(data) == 1
    sony = get_asset("SONY.JP")
    assert (sony.curated, sony.session, sony.split_risk, sony.tick) == (False, "fx", True, 0.01)
    assert f"{sony.start:%Y-%m}" == "2023-01" and get_asset("EURUSD").curated
    assert refresh(data, {"SONY.JP": "regular"}) == 1 and get_asset("SONY.JP").session == "regular"
    assert refresh(data) == 1 and get_asset("SONY.JP").session == "regular"
    extra.unlink()
    assert refresh(data) == 0 and "SONY.JP" not in load_assets()


def test_meta_records_provenance(data: Path) -> None:
    _parquet(data, "EURUSD", "FOREX")
    assert "built_at" not in data_fingerprint(["EURUSD"])["EURUSD"]
    save_manifest(data, {"EURUSD": _entry("EURUSD", "FOREX", None)})
    got = data_fingerprint(["EURUSD"])["EURUSD"]
    assert (got["updated"], got["built_at"], got["index_generated"]) == ({2023: "2023-12-31"}, "built", "gen")


def test_check_accepts_later_start_after_from_year(data: Path) -> None:
    _parquet(data, "EURUSD", "FOREX")
    assert check_data.main(["EURUSD"]) == 1
    save_manifest(data, {"EURUSD": _entry("EURUSD", "FOREX", 2023)})
    assert check_data.main(["EURUSD"]) == 0
