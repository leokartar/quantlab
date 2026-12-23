"""Download options from projects/_user/settings.toml and .ql_local.toml."""
from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from pathlib import Path

from qlab.datahub.catalog import user_dir
from qlab.datahub.download import WORKERS
from qlab.datahub.engine import Options
from qlab.paths import LOCAL_SETTINGS


def read_toml(path: Path) -> dict:
    """A TOML file as a dict; empty when it does not exist."""
    if not path.is_file():
        return {}
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _value(value: object) -> str:
    if isinstance(value, Mapping):
        return "{ " + ", ".join(f"{k} = {_value(v)}" for k, v in value.items()) + " }"
    return json.dumps(value, ensure_ascii=False)


def write_toml(path: Path, values: Mapping[str, object], table: str | None = None) -> None:
    """Write a small flat TOML file (optionally as one table) atomically."""
    head = f"[{table}]\n" if table else ""
    body = "".join(f"{json.dumps(k)} = {_value(v)}\n" for k, v in values.items())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(head + body, encoding="utf-8", newline="\n")
    tmp.replace(path)


def load_options(root: Path, from_year: int | None = None, keep_raw: bool = False,
                 rebuild: bool = False) -> Options:
    """Explicit choices win over the saved user settings."""
    saved = read_toml(user_dir(root) / "settings.toml")
    return Options(
        from_year=from_year or saved.get("from_year"),
        keep_raw=keep_raw or bool(saved.get("keep_raw", False)),
        workers=read_toml(root / LOCAL_SETTINGS).get("concurrency", WORKERS),
        rebuild=rebuild,
    )
