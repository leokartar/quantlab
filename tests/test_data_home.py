"""Data folder selection, generated assets and check_data on a partial install."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from frames import NY, make_frame

import qlab.check_data as check_data
from qlab.assets import get_asset, reload_assets
from qlab.meta import data_fingerprint
from qlab.paths import data_dir, parquet_path

ENTRY = ('{name} = {{ class = "STOCKS", session = "fx", start = "1999-01", tick = 0.01, '
         'spread = "unknown", split_risk = true, roll_risk = false }}\n')


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Empty data folder; reports go to tmp_path, never to the real workspace."""
    monkeypatch.setenv("QL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(check_data, "workspace_root", lambda: tmp_path)
    (tmp_path / "data").mkdir()
    reload_assets()
    yield tmp_path / "data"
    reload_assets()


def _parquet(home: Path, name: str) -> None:
    times = [datetime(2020, 3, 2, 10, 0, tzinfo=NY) + timedelta(days=i) for i in range(5)]
    path = home / "parquet" / "STOCKS" / f"{name}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    make_frame(times, [100.0] * 5).write_parquet(path)


def _generate(home: Path, *names: str) -> None:
    text = "[assets]\n" + "".join(ENTRY.format(name=n) for n in names)
    (home / "assets.generated.toml").write_text(text, encoding="utf-8")
    reload_assets()


def test_data_dir_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QL_DATA_DIR", raising=False)
    assert data_dir(tmp_path) == tmp_path / "data"
    (tmp_path / ".ql_local.toml").write_text('data_dir = "elsewhere"\n', encoding="utf-8")
    assert data_dir(tmp_path) == (tmp_path / "elsewhere").resolve()
    monkeypatch.setenv("QL_DATA_DIR", str(tmp_path / "env"))
    assert data_dir(tmp_path) == (tmp_path / "env").resolve()


def test_generated_merge_and_curated_wins(home: Path) -> None:
    _generate(home, "ZZZ", "EURUSD")
    assert not get_asset("ZZZ").curated
    assert get_asset("EURUSD").curated and get_asset("EURUSD").asset_class == "FOREX"


def test_meta_fingerprint_outside_workspace(home: Path) -> None:
    _parquet(home, "ZZZ")
    assert data_fingerprint(["ZZZ"])["ZZZ"]["file"] == parquet_path("ZZZ").as_posix()


def test_check_skips_not_installed(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check_data.main([]) == 0
    assert "not installed" in capsys.readouterr().out


def test_check_named_but_missing_fails(home: Path) -> None:
    assert check_data.main(["EURUSD"]) == 1


def test_check_start_month_only_for_curated(home: Path) -> None:
    _generate(home, "ZZZ")
    _parquet(home, "ZZZ")
    assert check_data.main([]) == 0
    _parquet(home, "AAPL")
    assert check_data.main(["AAPL"]) == 1


def test_check_unconfigured_file_fails(home: Path) -> None:
    _parquet(home, "ZZZ")
    assert check_data.main([]) == 1
