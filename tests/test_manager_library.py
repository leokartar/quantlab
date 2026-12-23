"""Manager: rename, check, convert, projects and settings."""
import shutil

import polars as pl
import pytest
from test_datahub_engine import world  # noqa: F401  (fixture)
from test_manager import call, manager, wait_idle  # noqa: F401  (fixture)

import qlab.check_data as check_data
from qlab.assets import reload_assets
from qlab.datahub.source import load_source
from qlab.manager.server import ManagerServer
from qlab.paths import workspace_root

LAYOUT = {"time": "when", "open": "o", "high": "h", "low": "l", "close": "c"}
CSV = "when,o,h,l,c\n2023-01-03 10:00:00,1,2,0.5,1.5\n2023-01-03 10:01:00,1.5,2,1,1.25\n"


@pytest.fixture(autouse=True)
def fresh_config():
    reload_assets()
    yield
    reload_assets()


def _import(manager: ManagerServer, name: str = "MYDATA", **extra: object) -> tuple[int, dict]:
    folder = manager.app.data / "import"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "my.csv").write_text(CSV)
    body = {"path": "my.csv", "columns": LAYOUT, "unit": "text", "timezone": "Asia/Dhaka",
            "name": name, "class": "OTHER", "session": "fx", **extra}
    return call(manager, "/api/convert", body)


def test_import_generic_csv(manager: ManagerServer) -> None:
    assert _import(manager)[0] == 200
    df = pl.read_parquet(manager.app.data / "parquet" / "OTHER" / "MYDATA.parquet")
    assert df["ts_utc"].dt.strftime("%H:%M")[0] == "04:00" and df["bid_close"].equals(df["ask_close"], check_names=False)
    assert call(manager, "/api/imports")[1]["items"] == [{"path": "my.csv", "is_folder": False}]
    assert call(manager, "/api/imports/columns", {"path": "my.csv"})[1]["columns"] == ["when", "o", "h", "l", "c"]
    assert _import(manager)[0] == 400 and _import(manager, force=True)[0] == 200
    assert _import(manager, "EURUSD")[0] == 400 and _import(manager, "B", timezone="No/Where")[0] == 400
    assert call(manager, "/api/convert", {"path": "../../ws"})[0] == 400


def test_convert_folder(manager: ManagerServer) -> None:
    served = manager.app.root.parent / "served" / "o" / "r" / "releases"
    shutil.copytree(served, manager.app.data / "import" / "dk")
    status, body = call(manager, "/api/convert", {"path": "dk"})
    assert status == 200 and body["failed"] == 0 and len(body["lines"]) == 2


def test_rename_and_check(manager: ManagerServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_data, "workspace_root", lambda: manager.app.root)
    _import(manager)
    assert call(manager, "/api/rename", {"name": "MYDATA", "new": "EURUSD"})[0] == 400
    assert call(manager, "/api/rename", {"name": "MYDATA", "new": "../x"})[0] == 400
    assert call(manager, "/api/rename", {"name": "MYDATA", "new": "MINE"})[0] == 200
    status, report = call(manager, "/api/check", {})
    assert status == 200 and report["passed"] and report["rows"][0]["asset"] == "MINE"
    assert call(manager, "/api/check", {"names": ["MYDATA"]})[0] == 400


def test_settings(manager: ManagerServer) -> None:
    good = {"concurrency": 2, "from_year": 2023, "watchlist": ["EURUSD"], "source_repo": "a/b"}
    status, saved = call(manager, "/api/settings", good)
    assert status == 200 and all(saved[k] == v for k, v in good.items())
    assert load_source(manager.app.root).repo == "a/b"
    for bad in ({"port": 70000}, {"nope": 1}, {"source_repo": "a b"}):
        assert call(manager, "/api/settings", bad)[0] == 400
    assert call(manager, "/api/settings", {"source_repo": "", "from_year": None})[1]["source_repo"] == "o/r"


def test_projects(manager: ManagerServer, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copytree(workspace_root() / "templates", manager.app.root / "templates")
    assert call(manager, "/api/projects", {"name": "idea"})[1]["projects"] == ["idea"]
    assert call(manager, "/api/projects", {"name": "idea"})[0] == 400
    assert call(manager, "/api/projects", {"name": "../x"})[0] == 400
    monkeypatch.setattr("qlab.manager.library.shutil.which", lambda name: None)
    assert call(manager, "/api/projects/open", {"name": "idea", "editor": True})[0] == 400
    assert call(manager, "/api/projects/open", {"name": "nope"})[0] == 400
    wait_idle(manager)
