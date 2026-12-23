"""Manager endpoints for installed data: rename, check, convert and projects."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import polars as pl

import qlab.check_data as check_data
from qlab.assets import load_assets, read_assets
from qlab.datahub.catalog import user_dir
from qlab.datahub.generated import refresh
from qlab.datahub.importer import CsvLayout, convert_folder, csv_columns, import_csv
from qlab.datahub.manifest import load_manifest, save_manifest
from qlab.datahub.settings import read_toml, write_toml
from qlab.datahub.source import check_key
from qlab.manager.api import App, Busy
from qlab.paths import installed_parquet

PROJECT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
IMPORT_FOLDER = "import"
_check_lock = threading.Lock()


def _idle(app: App) -> None:
    if app.queue.busy():
        raise Busy("Wait for the downloads to finish or cancel them first")


def rename(app: App, body: dict) -> dict:
    """Give an installed, non-curated market another local name."""
    _idle(app)
    name, new = str(body.get("name")), check_key(str(body.get("new")))
    installed = installed_parquet()
    curated = read_assets(app.root / "configs" / "assets.toml", curated=True)
    if name not in installed:
        raise ValueError(f"Not installed: {name}")
    if name in curated or new in curated:
        raise ValueError("Curated market names are fixed")
    if any(other != name and other.casefold() == new.casefold() for other in installed):
        raise ValueError(f"{new} is already used")
    manifest = load_manifest(app.data)
    key = next((k for k, e in manifest.items() if e.name == name), None)
    catalog = app.context().catalog
    market = catalog.markets.get(key) if key else catalog.resolve(name)
    if any(m != market and new.casefold() in (m.name.casefold(), m.key.casefold())
           for m in catalog.markets.values()):
        raise ValueError(f"{new} belongs to another market")
    asset = load_assets().get(name)
    installed[name].rename(installed[name].with_name(f"{new}.parquet"))
    if key:
        save_manifest(app.data, {**manifest, key: replace(manifest[key], name=new)})
    if market:
        path = user_dir(app.root) / "catalog.toml"
        overrides = read_toml(path).get("markets", {})
        write_toml(path, {**overrides, market.key: {"name": new}}, table="markets")
    refresh(app.data, {new: asset.session} if asset else None)
    app.reload({})
    return {"renamed": new}


def check(app: App, body: dict) -> dict:
    """Run check_data and return its report."""
    names, installed = body.get("names") or [], installed_parquet()
    if not isinstance(names, list) or any(n not in list(installed) for n in names):
        raise ValueError("names must be installed markets")
    if not installed:
        return {"passed": True, "rows": []}
    with _check_lock:
        code = check_data.main(names)
        report = check_data.workspace_root() / "reports" / "data_check.csv"
        rows = pl.read_csv(report, infer_schema=False).to_dicts()
    return {"passed": code == 0, "rows": rows}


def _import_path(app: App, relative: object) -> Path:
    """A path inside <data>/import; anything outside is rejected."""
    folder = (app.data / IMPORT_FOLDER).resolve()
    path = (folder / str(relative)).resolve()
    if not path.is_relative_to(folder) or not path.exists():
        raise ValueError(f"Not found in the import folder: {relative}")
    return path


def imports(app: App, body: dict) -> dict:
    folder = app.data / IMPORT_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    found = [p for p in sorted(folder.rglob("*")) if p.is_dir() or ".csv" in p.suffixes]
    return {"folder": str(folder),
            "items": [{"path": p.relative_to(folder).as_posix(), "is_folder": p.is_dir()} for p in found]}


def columns(app: App, body: dict) -> dict:
    return {"columns": csv_columns(_import_path(app, body.get("path")))}


def convert(app: App, body: dict) -> dict:
    """Convert a folder of yearly files, or one generic CSV."""
    _idle(app)
    path = _import_path(app, body.get("path"))
    if path.is_dir():
        lines, failed = convert_folder(app.root, path, body.get("force") is True)
        return {"lines": lines, "failed": failed}
    mapping = body.get("columns")
    if not isinstance(mapping, dict):
        raise ValueError("columns are required for a single CSV file")
    layout = CsvLayout(mapping, str(body.get("unit")), str(body.get("timezone", "UTC")))
    try:
        rows = import_csv(app.root, path, layout, str(body.get("name")), str(body.get("class")),
                          str(body.get("session")), body.get("force") is True)
    except pl.exceptions.PolarsError as error:
        raise ValueError(f"Could not read the file: {error}") from error
    return {"lines": [f"{body['name']}: OK {rows:,} rows (bid = ask, zero spread)"], "failed": 0}


def _project_names(app: App) -> list[str]:
    folder = app.root / "projects"
    return sorted(p.name for p in folder.glob("*") if p.is_dir() and PROJECT_NAME.fullmatch(p.name))


def projects(app: App, body: dict) -> dict:
    return {"projects": _project_names(app)}


def create_project(app: App, body: dict) -> dict:
    """The same as `ql.sh new`: copy the project template, never overwrite."""
    name = str(body.get("name"))
    target = app.root / "projects" / name
    if not PROJECT_NAME.fullmatch(name):
        raise ValueError("Use letters, digits, _ or - only")
    if target.exists():
        raise ValueError(f"projects/{name} already exists")
    shutil.copytree(app.root / "templates" / "project", target)
    return projects(app, body)


def open_project(app: App, body: dict) -> dict:
    """Open a project folder in the file manager or in VS Code."""
    name = str(body.get("name"))
    if name not in _project_names(app):
        raise ValueError(f"Unknown project: {name}")
    folder = str(app.root / "projects" / name)
    if body.get("editor") is True:
        code = shutil.which("code")
        if code is None:
            raise ValueError("The VS Code 'code' command was not found")
        subprocess.Popen([code, str(app.root), folder])
    elif sys.platform == "win32":
        os.startfile(folder)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])
    return {"opened": name}


ROUTES: dict[tuple[str, str], Callable[[App, dict], dict]] = {
    ("POST", "/api/rename"): rename,
    ("POST", "/api/check"): check,
    ("GET", "/api/imports"): imports,
    ("POST", "/api/imports/columns"): columns,
    ("POST", "/api/convert"): convert,
    ("GET", "/api/projects"): projects,
    ("POST", "/api/projects"): create_project,
    ("POST", "/api/projects/open"): open_project,
}
