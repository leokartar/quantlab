"""Asset configuration: curated configs/assets.toml plus generated <data>/assets.generated.toml."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from qlab.paths import data_dir, workspace_root

SESSIONS = ("fx", "regular")
GENERATED_FILE = "assets.generated.toml"


@dataclass(frozen=True)
class Asset:
    """Static facts about one instrument."""

    name: str
    asset_class: str
    session: str
    start: date
    tick: float
    spread_note: str
    split_risk: bool
    roll_risk: bool
    curated: bool = True


def read_assets(path: Path, curated: bool) -> dict[str, Asset]:
    """Read and validate one assets TOML file."""
    with path.open("rb") as fh:
        raw = tomllib.load(fh).get("assets", {})
    assets: dict[str, Asset] = {}
    for name, item in raw.items():
        if item["session"] not in SESSIONS:
            raise ValueError(f"{name}: session must be one of {SESSIONS}, got {item['session']!r}")
        assets[name] = Asset(
            name=name,
            asset_class=item["class"],
            session=item["session"],
            start=date.fromisoformat(item["start"] + "-01"),
            tick=float(item["tick"]),
            spread_note=item["spread"],
            split_risk=bool(item["split_risk"]),
            roll_risk=bool(item["roll_risk"]),
            curated=curated,
        )
    return assets


@lru_cache(maxsize=1)
def load_assets() -> dict[str, Asset]:
    """All configured assets; a curated entry wins over a generated one."""
    generated_path = data_dir() / GENERATED_FILE
    generated = read_assets(generated_path, curated=False) if generated_path.is_file() else {}
    return {**generated, **read_assets(workspace_root() / "configs" / "assets.toml", curated=True)}


def reload_assets() -> None:
    """Forget the cached config so the next load_assets() reads the files again."""
    load_assets.cache_clear()


def get_asset(name: str) -> Asset:
    """Return one asset or raise a clear error."""
    assets = load_assets()
    if name not in assets:
        raise KeyError(f"Unknown asset {name!r}. Known: {sorted(assets)}")
    return assets[name]
