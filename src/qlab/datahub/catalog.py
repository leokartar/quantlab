"""Market list: friendly names, class folders, sessions and install profiles."""
from __future__ import annotations

import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from qlab.datahub.source import check_key

CLASS_BY_CAT = {
    "Forex Majors": "FOREX", "Forex Crosses": "FOREX", "Metals": "METALS", "Indices": "INDICES",
    "Energy": "ENERGY", "Bonds": "BONDS", "Crypto": "CRYPTO", "ETFs": "ETF", "Funds": "FUNDS",
    "Stocks": "STOCKS", "Agriculture": "AGRICULTURE", "Other": "OTHER",
}
REGULAR_CATS = ("Stocks", "ETFs", "Funds")
REGULAR_COUNTRY = "United States"
PROFILE_CLASS = {"forex": "FOREX", "crypto": "CRYPTO"}
PROFILES = ("watchlist", "all", *PROFILE_CLASS, "custom")


@dataclass(frozen=True)
class Market:
    """One market of the source catalog with its local name."""

    key: str
    name: str
    asset_class: str
    session: str
    label: str
    cat: str
    sub: str


@dataclass(frozen=True)
class Catalog:
    markets: dict[str, Market]
    rejected: tuple[str, ...]  # keys with an unsafe name or an unknown category

    def resolve(self, token: str) -> Market | None:
        """Find a market by KEY or by local name (any letter case)."""
        if token in self.markets:
            return self.markets[token]
        wanted = token.casefold()
        return next((m for m in self.markets.values() if m.name.casefold() == wanted), None)


def build_catalog(
    raw: Mapping[str, Mapping[str, object]],
    renames: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    curated: Collection[str],
) -> Catalog:
    """Apply naming rules. Curated names are locked; all names must be unique."""
    markets: dict[str, Market] = {}
    rejected: list[str] = []
    for key, item in raw.items():
        fixed = renames.get(key, {})
        cat, sub = str(item["cat"]), str(item.get("sub", ""))
        asset_class = fixed.get("class") or CLASS_BY_CAT.get(cat)
        try:
            check_key(key)
        except ValueError:
            asset_class = None
        if asset_class is None:
            rejected.append(key)
            continue
        name = fixed.get("name", key)
        if key in overrides:
            if name in curated:
                raise ValueError(f"{name} is a curated market; its name cannot be changed")
            name = check_key(overrides[key]["name"])
            if name in curated:
                raise ValueError(f"{key}: the name {name} belongs to a curated market")
        regular = cat in REGULAR_CATS and sub == REGULAR_COUNTRY
        session = fixed.get("session") or ("regular" if regular else "fx")
        markets[key] = Market(key, name, asset_class, session, str(item["name"]), cat, sub)
    seen: dict[str, str] = {}
    for market in markets.values():
        other = seen.setdefault(market.name.casefold(), market.key)
        if other != market.key:
            raise ValueError(f"Name {market.name} is used by both {other} and {market.key}")
    return Catalog(markets, tuple(rejected))


def _table(path: Path, table: str) -> dict:
    with path.open("rb") as fh:
        return tomllib.load(fh).get(table, {})


def user_dir(root: Path) -> Path:
    """Settings that follow the user to a new computer."""
    return root / "projects" / "_user"


def load_catalog(raw: Mapping[str, Mapping[str, object]], root: Path) -> Catalog:
    renames = _table(root / "configs" / "catalog.toml", "markets")
    user_file = user_dir(root) / "catalog.toml"
    overrides = _table(user_file, "markets") if user_file.is_file() else {}
    curated = _table(root / "configs" / "assets.toml", "assets")
    return build_catalog(raw, renames, overrides, curated)


def watchlist(root: Path) -> list[str]:
    """The user's watchlist, else the shipped one."""
    user_file = user_dir(root) / "watchlist.toml"
    path = user_file if user_file.is_file() else root / "configs" / "watchlist.toml"
    return list(_table(path, "watchlist")["markets"])


@dataclass(frozen=True)
class Selection:
    markets: tuple[Market, ...]
    no_data: tuple[str, ...]  # names that the source has no data for


def select(catalog: Catalog, with_data: Collection[str], profile: str, names: Sequence[str] = ()) -> Selection:
    """Markets of a profile. `names` is used by the watchlist and custom profiles."""
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of {PROFILES}, got {profile!r}")
    if profile in ("watchlist", "custom"):
        found = {name: catalog.resolve(name) for name in names}
        unknown = [name for name, market in found.items() if market is None]
        if unknown:
            raise ValueError(f"Unknown markets: {', '.join(unknown)}")
        picked = list({m.key: m for m in found.values() if m is not None}.values())
    else:
        wanted = PROFILE_CLASS.get(profile)
        picked = [m for m in catalog.markets.values() if wanted in (None, m.asset_class)]
    return Selection(
        tuple(m for m in picked if m.key in with_data),
        tuple(m.name for m in picked if m.key not in with_data),
    )
