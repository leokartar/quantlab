"""Data hub source layer against a local fake server."""
import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError

import pytest

from qlab.datahub.catalog import build_catalog, load_catalog, select, watchlist
from qlab.datahub.estimate import PARQUET_PER_BID_BYTE, estimate, free_bytes
from qlab.datahub.manifest import Entry, changed_years, load_manifest, save_manifest
from qlab.datahub.source import Source, check_key, fetch, fetch_json, load_source, parse_index
from qlab.paths import workspace_root

INDEX = {"v": 2, "gen": "2026-12-02T00:00:00Z", "done": [], "m": {
    "EURUSD": {"y": [2022, 2023], "b": [10, 20], "a": [10, 20], "u": ["2026-10-30", "2026-11-17"]},
    "SPYUSUSD": {"y": [2023], "b": [5], "a": [5], "u": ["2026-10-30"]},
}}
MARKETS = {
    "EURUSD": {"name": "Euro", "cat": "Forex Majors", "sub": ""},
    "SPYUSUSD": {"name": "SPDR", "cat": "ETFs", "sub": "United States"},
    "SONYJPJPY": {"name": "Sony", "cat": "Stocks", "sub": "Japan"},
    "bad/key": {"name": "x", "cat": "Stocks", "sub": ""},
}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture()
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("no_proxy", "*")
    meta = tmp_path / "o" / "r" / "releases" / "download" / "meta"
    meta.mkdir(parents=True)
    (meta / "index.json").write_text(json.dumps(INDEX), encoding="utf-8")
    handler = functools.partial(Quiet, directory=str(tmp_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield Source(f"http://127.0.0.1:{httpd.server_port}", "o/r", "m1-", "meta", "markets.json")
    httpd.shutdown()
    httpd.server_close()


def test_fetch_and_parse_index(server: Source) -> None:
    index = parse_index(fetch_json(server.index_url(), delay=0))
    assert list(index.years("EURUSD", 2023)) == [2023] and index.years("NOPE") == {}
    assert index.years("EURUSD")[2022].bid_bytes == 10
    with pytest.raises(HTTPError):
        fetch(server.catalog_url(), delay=0)
    with pytest.raises(ValueError):
        parse_index({"v": 3})


def test_source_config_and_urls() -> None:
    source = load_source(workspace_root())
    assert source.year_url("EURUSD", 2023, "bid") == (
        "https://github.com/leokartar/dukascopy-data/releases/download/m1-EURUSD/EURUSD_2023_bid.csv.gz")
    for bad in ("../x", "..", "a b", ""):
        with pytest.raises(ValueError):
            check_key(bad)


def test_names_classes_and_sessions() -> None:
    catalog = load_catalog(MARKETS, workspace_root())
    spy, sony = catalog.resolve("spy"), catalog.resolve("SONYJPJPY")
    assert (spy.key, spy.asset_class, spy.session) == ("SPYUSUSD", "ETF", "regular")
    assert (sony.name, sony.asset_class, sony.session) == ("SONYJPJPY", "STOCKS", "fx")
    assert catalog.rejected == ("bad/key",)


def test_rename_rules() -> None:
    renamed = build_catalog(MARKETS, {}, {"SONYJPJPY": {"name": "SONY"}}, {"EURUSD"})
    assert renamed.resolve("SONY").key == "SONYJPJPY"
    for override in ({"EURUSD": {"name": "X"}}, {"SONYJPJPY": {"name": "EURUSD"}},
                     {"SONYJPJPY": {"name": "spyususd"}}, {"SONYJPJPY": {"name": "../x"}}):
        with pytest.raises(ValueError):
            build_catalog(MARKETS, {}, override, {"EURUSD"})


def test_profiles() -> None:
    catalog = load_catalog(MARKETS, workspace_root())
    with_data = set(INDEX["m"])
    assert [m.name for m in select(catalog, with_data, "all").markets] == ["EURUSD", "SPY"]
    assert select(catalog, with_data, "all").no_data == ("SONYJPJPY",)
    assert [m.name for m in select(catalog, with_data, "forex").markets] == ["EURUSD"]
    assert len(select(catalog, with_data, "custom", ["SPY", "SPYUSUSD"]).markets) == 1
    with pytest.raises(ValueError, match="NOPE"):
        select(catalog, with_data, "custom", ["NOPE"])
    assert len(watchlist(workspace_root())) >= 1


def test_manifest_roundtrip_and_update_diff(tmp_path: Path) -> None:
    years = parse_index(INDEX).years("EURUSD")
    entry = Entry("EURUSD", "FOREX", {2022: years[2022]}, None, 10, 290, "t", "g", "o/r")
    assert load_manifest(tmp_path) == {}
    save_manifest(tmp_path, {"EURUSD": entry})
    assert load_manifest(tmp_path) == {"EURUSD": entry}
    assert changed_years(entry, years) == [2023]
    assert changed_years(None, years) == [2022, 2023]


def test_estimate(tmp_path: Path) -> None:
    index = parse_index(INDEX)
    got = estimate([index.years("EURUSD"), index.years("SPYUSUSD")])
    final = round(30 * PARQUET_PER_BID_BYTE) + round(5 * PARQUET_PER_BID_BYTE)
    largest = round(30 * PARQUET_PER_BID_BYTE)
    assert (got.download_bytes, got.parquet_bytes) == (70, final)
    assert got.required_bytes == final + largest + 60
    assert estimate([index.years("EURUSD")], keep_raw=True).required_bytes == 2 * largest + 60
    assert free_bytes(tmp_path / "not" / "there") > 0
