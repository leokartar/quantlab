"""Manager endpoints for settings: machine-local and user settings."""
from __future__ import annotations

import re
from collections.abc import Callable

from qlab.datahub.catalog import user_dir, watchlist
from qlab.datahub.download import WORKERS
from qlab.datahub.settings import read_toml, write_toml
from qlab.datahub.source import load_source
from qlab.manager.api import App, Busy
from qlab.paths import LOCAL_SETTINGS, data_dir

REPO_NAME = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
MAX_WORKERS = 32
MAX_PORT = 65535
FIRST_YEAR, LAST_YEAR = 1990, 2100


def _whole(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


# key -> (stored in the user settings, validator); None or "" removes the setting
RULES: dict[str, tuple[bool, Callable[[object], bool]]] = {
    "source_repo": (False, lambda v: isinstance(v, str) and REPO_NAME.fullmatch(v) is not None),
    "data_dir": (False, lambda v: isinstance(v, str)),
    "concurrency": (False, lambda v: _whole(v, 1, MAX_WORKERS)),
    "port": (False, lambda v: _whole(v, 0, MAX_PORT)),
    "from_year": (True, lambda v: _whole(v, FIRST_YEAR, LAST_YEAR)),
    "keep_raw": (True, lambda v: type(v) is bool),
    "auto_backup": (True, lambda v: type(v) is bool),
}


def settings(app: App, body: dict) -> dict:
    local = read_toml(app.root / LOCAL_SETTINGS)
    user = read_toml(user_dir(app.root) / "settings.toml")
    return {
        "source_repo": load_source(app.root).repo, "data_dir": local.get("data_dir", ""),
        "effective_data_dir": str(app.data), "concurrency": local.get("concurrency", WORKERS),
        "port": local.get("port", 0), "from_year": user.get("from_year"),
        "keep_raw": user.get("keep_raw", False), "auto_backup": user.get("auto_backup", True),
        "watchlist": watchlist(app.root),
    }


def save_settings(app: App, body: dict) -> dict:
    """Validate everything first, then write; only the given keys change."""
    if app.queue.busy():
        raise Busy("Wait for the downloads to finish or cancel them first")
    names = body.get("watchlist")
    for key, value in body.items():
        if key == "watchlist":
            continue
        if key not in RULES or (value not in (None, "") and not RULES[key][1](value)):
            raise ValueError(f"Invalid setting: {key}")
    if names is not None:
        catalog = app.context().catalog
        if not isinstance(names, list) or any(
                not isinstance(n, str) or catalog.resolve(n) is None for n in names):
            raise ValueError("The watchlist contains unknown markets")
    for is_user, path in ((False, app.root / LOCAL_SETTINGS), (True, user_dir(app.root) / "settings.toml")):
        changed = {k: v for k, v in body.items() if k in RULES and RULES[k][0] is is_user}
        if changed:
            merged = {**read_toml(path), **changed}
            write_toml(path, {k: v for k, v in merged.items() if v not in (None, "")})
    if names is not None:
        write_toml(user_dir(app.root) / "watchlist.toml", {"markets": names}, table="watchlist")
    app.data = data_dir(app.root)
    app.reload({})
    return settings(app, {})


ROUTES: dict[tuple[str, str], Callable[[App, dict], dict]] = {
    ("GET", "/api/settings"): settings,
    ("POST", "/api/settings"): save_settings,
}
