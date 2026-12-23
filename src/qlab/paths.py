"""Workspace and data path helpers."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

DATA_ENV = "QL_DATA_DIR"
LOCAL_SETTINGS = ".ql_local.toml"


def workspace_root(start: Path | None = None) -> Path:
    """Walk up from `start` (default: this file) to the folder holding pyproject.toml."""
    here = (start or Path(__file__)).resolve()
    for folder in (here, *here.parents):
        if (folder / "pyproject.toml").is_file():
            return folder
    raise FileNotFoundError(f"No pyproject.toml found above {here}")


def data_dir(root: Path | None = None) -> Path:
    """Data folder: env QL_DATA_DIR, else data_dir in .ql_local.toml, else <workspace>/data."""
    base = root or workspace_root()
    value: object = os.environ.get(DATA_ENV)
    settings = base / LOCAL_SETTINGS
    if not value and settings.is_file():
        with settings.open("rb") as fh:
            value = tomllib.load(fh).get("data_dir")
    if value is None or value == "":
        return base / "data"
    if not isinstance(value, str):
        raise ValueError(f"data_dir in {settings} must be a string")
    return (base / Path(value).expanduser()).resolve()


def installed_parquet() -> dict[str, Path]:
    """Every <data>/parquet/<CLASS>/<name>.parquet, keyed by asset name."""
    found: dict[str, Path] = {}
    for path in sorted((data_dir() / "parquet").glob("*/*.parquet")):
        if path.stem in found:
            raise ValueError(f"Two parquet files for {path.stem}: {found[path.stem]} and {path}")
        found[path.stem] = path
    return found


def parquet_path(asset: str) -> Path:
    """Return <data>/parquet/<CLASS>/<asset>.parquet (class folder found by glob)."""
    matches = sorted((data_dir() / "parquet").glob(f"*/{asset}.parquet"))
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected exactly one parquet file for {asset}, found {len(matches)}")
    return matches[0]
