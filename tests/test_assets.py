"""Tests for the curated config files and the parquet files on disk."""
import tomllib

import pytest

from qlab.assets import get_asset, load_assets, read_assets
from qlab.paths import installed_parquet, workspace_root

CONFIGS = workspace_root() / "configs"
CURATED = read_assets(CONFIGS / "assets.toml", curated=True)
ROLL_ASSETS = {"BRENT", "NATGAS", "USOIL", "COPPER", "BUND", "USTBOND", "VIX"}


def _toml(name: str) -> dict:
    with (CONFIGS / name).open("rb") as fh:
        return tomllib.load(fh)


def test_config_has_48_valid_assets() -> None:
    assert len(CURATED) == 48
    assert all(a.curated for a in CURATED.values())


def test_session_follows_class() -> None:
    for a in CURATED.values():
        assert (a.session == "regular") == (a.asset_class in {"ETF", "STOCKS"})


def test_risk_flags() -> None:
    assert {n for n, a in CURATED.items() if a.roll_risk} == ROLL_ASSETS
    assert {n for n, a in CURATED.items() if a.split_risk} == {
        n for n, a in CURATED.items() if a.asset_class == "STOCKS"
    }


def test_watchlist_is_the_curated_set() -> None:
    markets = _toml("watchlist.toml")["watchlist"]["markets"]
    assert len(markets) == len(set(markets)) and set(markets) == set(CURATED)


def test_catalog_agrees_with_curated_config() -> None:
    entries = _toml("catalog.toml")["markets"].values()
    assert len({e["name"] for e in entries}) == len(entries) == 21
    for e in entries:
        assert (e["class"], e["session"]) == (CURATED[e["name"]].asset_class, CURATED[e["name"]].session)


def test_unknown_asset_raises() -> None:
    with pytest.raises(KeyError):
        get_asset("NOPE")


def test_parquet_files_are_configured() -> None:
    files = set(installed_parquet())
    if not files:
        pytest.skip("no parquet data")
    assert files <= set(load_assets())
