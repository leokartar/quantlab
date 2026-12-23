"""Data hub commands end to end against a fake release tree."""
import functools
import gzip
import json
import shutil
import threading
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import polars as pl
import pytest

import qlab.datahub.engine as engine
from qlab.datahub.__main__ import main
from qlab.datahub.manifest import load_manifest
from qlab.paths import workspace_root

MARKETS = {k: {"name": k, "cat": "Forex Majors", "sub": ""} for k in ("EURUSD", "GBPUSD")}


class Quiet(SimpleHTTPRequestHandler):
    seen: list[str] = []

    def log_message(self, *args: object) -> None:
        self.seen.append(self.path)


class Release:
    """A fake source on disk that tests can modify."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.index = folder, {}

    def publish(self, key: str, year: int, price: float, updated: str) -> None:
        stamp = int(datetime(year, 3, 1, 12, tzinfo=timezone.utc).timestamp() * 1000)
        text = f"timestamp,open,high,low,close,volume\n{stamp},{price},{price},{price},{price},1\n"
        tag = self.folder / "releases" / "download" / f"m1-{key}"
        tag.mkdir(parents=True, exist_ok=True)
        sizes = {}
        for side in ("bid", "ask"):
            body = gzip.compress(text.encode())
            (tag / f"{key}_{year}_{side}.csv.gz").write_bytes(body)
            sizes[side] = len(body)
        self.index.setdefault(key, {})[year] = (sizes["bid"], sizes["ask"], updated)
        rows = {k: {"y": list(v), "b": [x[0] for x in v.values()], "a": [x[1] for x in v.values()],
                    "u": [x[2] for x in v.values()]} for k, v in self.index.items()}
        meta = self.folder / "releases" / "download" / "meta"
        meta.mkdir(parents=True, exist_ok=True)
        (meta / "index.json").write_text(json.dumps({"v": 2, "gen": updated, "m": rows}))


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    served = tmp_path / "served" / "o" / "r"
    served.mkdir(parents=True)
    (served / "markets.json").write_text(json.dumps(MARKETS))
    release = Release(served)
    for key in MARKETS:
        release.publish(key, 2022, 1.0, "a")
        release.publish(key, 2023, 2.0, "a")
    handler = functools.partial(Quiet, directory=str(tmp_path / "served"))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    root = tmp_path / "ws"
    shutil.copytree(workspace_root() / "configs", root / "configs")
    (root / "configs" / "source.toml").write_text(
        f'[source]\nbase_url = "http://127.0.0.1:{httpd.server_port}"\nrepo = "o/r"\n'
        'tag_prefix = "m1-"\nmeta_tag = "meta"\ncatalog_path = "markets.json"\n')
    (root / "configs" / "watchlist.toml").write_text('[watchlist]\nmarkets = ["EURUSD", "GBPUSD"]\n')
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setenv("QL_DATA_DIR", str(tmp_path / "data"))
    Quiet.seen = []
    yield root, tmp_path / "data", release
    httpd.shutdown()
    httpd.server_close()


def _closes(data: Path, name: str = "EURUSD") -> list[float]:
    return pl.read_parquet(data / "parquet" / "FOREX" / f"{name}.parquet")["bid_close"].to_list()


def test_sync_then_update_only_changed_year(world, capsys: pytest.CaptureFixture[str]) -> None:
    root, data, release = world
    assert main(["sync"], root) == 0
    assert _closes(data) == [1.0, 2.0] and not list((data / "cache").iterdir())
    assert main(["sync"], root) == 0 and "up to date" in capsys.readouterr().out
    release.publish("EURUSD", 2023, 3.0, "b")
    Quiet.seen.clear()
    assert main(["update"], root) == 0
    assert _closes(data) == [1.0, 3.0]
    assert not any("_2022_" in line for line in Quiet.seen)
    assert set(load_manifest(data)["EURUSD"].years) == {2022, 2023}


def test_from_year_then_older_years(world) -> None:
    root, data, _ = world
    assert main(["add", "EURUSD", "--from-year", "2023"], root) == 0 and _closes(data) == [2.0]
    assert main(["update"], root) == 0 and _closes(data) == [2.0]
    assert main(["add", "EURUSD", "--from-year", "2022"], root) == 0 and _closes(data) == [1.0, 2.0]


def test_existing_file_is_kept_unless_rebuild(world) -> None:
    root, data, _ = world
    target = data / "parquet" / "FOREX" / "EURUSD.parquet"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"mine")
    assert main(["add", "EURUSD"], root) == 0 and target.read_bytes() == b"mine"
    assert main(["add", "EURUSD", "--rebuild"], root) == 0 and _closes(data) == [1.0, 2.0]


def test_one_failure_does_not_stop_the_rest(world) -> None:
    root, data, release = world
    (release.folder / "releases" / "download" / "m1-EURUSD" / "EURUSD_2023_bid.csv.gz").unlink()
    assert main(["sync"], root) == 1
    assert list(load_manifest(data)) == ["GBPUSD"]


def test_refuses_when_disk_is_full(world, monkeypatch: pytest.MonkeyPatch) -> None:
    root, data, _ = world
    monkeypatch.setattr(engine, "free_bytes", lambda folder: 0)
    assert main(["sync"], root) == 1 and not (data / "parquet").exists()


def test_remove_needs_yes(world) -> None:
    root, data, _ = world
    assert main(["sync"], root) == 0
    assert main(["remove", "EURUSD"], root) == 1 and _closes(data)
    assert main(["remove", "EURUSD", "--yes"], root) == 0
    assert list(load_manifest(data)) == ["GBPUSD"]
    assert main(["remove", "../x", "--yes"], root) == 1


def test_convert_folder(world) -> None:
    root, data, release = world
    assert main(["convert", str(release.folder / "releases")], root) == 0
    assert _closes(data) == [1.0, 2.0] and main(["status"], root) == 0
