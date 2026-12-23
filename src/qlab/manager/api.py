"""JSON API of the manager: plain functions over the data hub."""
from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import polars as pl

from qlab.datahub.catalog import Market, select, watchlist
from qlab.datahub.engine import Context, connect, remove
from qlab.datahub.estimate import estimate, free_bytes
from qlab.datahub.generated import refresh
from qlab.datahub.manifest import Entry, changed_years, load_manifest
from qlab.datahub.settings import load_options
from qlab.manager.queue import Queue
from qlab.paths import data_dir, installed_parquet

PRESETS = ("watchlist", "forex", "crypto", "all")


class Busy(Exception):
    """Files cannot be changed while downloads are running."""


class App:
    def __init__(self, root: Path) -> None:
        self.root, self.data = root, data_dir(root)
        self._context: Context | None = None
        self._lock = threading.Lock()
        self.queue = Queue(self.context, lambda year, rebuild: load_options(root, year, rebuild=rebuild))

    def context(self) -> Context:
        """Index and catalog, downloaded on first use."""
        with self._lock:
            if self._context is None:
                self._context = connect(self.root)
            return self._context

    def reload(self, body: dict) -> dict:
        with self._lock:
            self._context = None
        return {}

    def _status(self, ctx: Context, key: str, entry: Entry | None, installed: bool) -> str:
        item = self.queue.items.get(key)
        if item and item.status == "failed":
            return "failed"
        if not installed:
            return "not installed"
        if entry is None:
            return "unmanaged"
        changed = changed_years(entry, ctx.index.years(key, entry.from_year))
        return "update available" if changed else "installed"

    def markets(self, body: dict) -> dict:
        ctx, manifest, installed = self.context(), load_manifest(self.data), installed_parquet()
        rows = []
        for key, market in ctx.catalog.markets.items():
            years, entry = ctx.index.years(key), manifest.get(key)
            path = installed.get(entry.name if entry else market.name)
            size = estimate([years])
            rows.append({
                "key": key, "name": market.name, "label": market.label, "cat": market.cat,
                "sub": market.sub, "class": market.asset_class, "first_year": min(years, default=None),
                "download_bytes": size.download_bytes, "size_bytes": size.parquet_bytes,
                "status": self._status(ctx, key, entry, path is not None),
                "installed_years": [min(entry.years), max(entry.years)] if entry and path else None,
                "rows": entry.rows if entry and path else None,
                "disk_bytes": path.stat().st_size if path else None,
            })
        return {"generated": ctx.index.generated, "free_bytes": free_bytes(self.data), "markets": rows}

    def presets(self, body: dict) -> dict:
        ctx = self.context()
        with_data = {key for key in ctx.index.markets if ctx.index.years(key)}
        return {
            name: [m.key for m in select(
                ctx.catalog, with_data, name, watchlist(self.root) if name == "watchlist" else []).markets]
            for name in PRESETS
        }

    def _picked(self, body: dict) -> tuple[list[Market], int | None]:
        keys, from_year = body.get("keys"), body.get("from_year")
        markets = self.context().catalog.markets
        if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or k not in markets for k in keys):
            raise ValueError("keys must be a list of known market keys")
        if from_year is not None and type(from_year) is not int:
            raise ValueError("from_year must be a whole number")
        return [markets[k] for k in keys], from_year

    def estimate_size(self, body: dict) -> dict:
        picked, from_year = self._picked(body)
        options = load_options(self.root, from_year)
        index = self.context().index
        size = estimate([index.years(m.key, options.from_year) for m in picked], options.keep_raw)
        free = free_bytes(self.data)
        return {"download_bytes": size.download_bytes, "parquet_bytes": size.parquet_bytes,
                "required_bytes": size.required_bytes, "free_bytes": free,
                "fits": size.required_bytes <= free}

    def enqueue(self, body: dict) -> dict:
        picked, from_year = self._picked(body)
        if body.get("action") not in ("sync", "rebuild"):
            raise ValueError("action must be sync or rebuild")
        self.queue.add(picked, body["action"] == "rebuild", from_year)
        return self.queue.snapshot()

    def queue_state(self, body: dict) -> dict:
        return self.queue.snapshot()

    def pause(self, body: dict) -> dict:
        self.queue.pause()
        return self.queue.snapshot()

    def resume(self, body: dict) -> dict:
        self.queue.resume()
        return self.queue.snapshot()

    def cancel(self, body: dict) -> dict:
        self.queue.cancel(body.get("key"))
        return self.queue.snapshot()

    def retry(self, body: dict) -> dict:
        self.queue.retry()
        return self.queue.snapshot()

    def installed(self, body: dict) -> dict:
        managed = {e.name: e for e in load_manifest(self.data).values()}
        rows = []
        for name, path in sorted(installed_parquet().items()):
            count, first, last = pl.scan_parquet(str(path)).select(
                pl.len(), pl.col("ts_utc").min().dt.strftime("%Y-%m-%d").alias("first"),
                pl.col("ts_utc").max().dt.strftime("%Y-%m-%d").alias("last"),
            ).collect().row(0)
            entry = managed.get(name)
            rows.append({"name": name, "class": path.parent.name, "rows": count, "first": first,
                         "last": last, "bytes": path.stat().st_size,
                         "built_at": entry.built_at if entry else None, "managed": entry is not None})
        return {"assets": rows}

    def delete(self, body: dict) -> dict:
        names = body.get("names")
        listed = isinstance(names, list) and names and all(isinstance(n, str) for n in names)
        if body.get("confirm") is not True or not listed:
            raise ValueError("names and confirm=true are required")
        if self.queue.busy():
            raise Busy("Wait for the downloads to finish or cancel them first")
        remove(self.data, names, installed_parquet())
        refresh(self.data)
        return {"removed": names}


ROUTES: dict[tuple[str, str], Callable[[App, dict], dict]] = {
    ("GET", "/api/markets"): App.markets,
    ("GET", "/api/presets"): App.presets,
    ("GET", "/api/queue"): App.queue_state,
    ("GET", "/api/installed"): App.installed,
    ("POST", "/api/reload"): App.reload,
    ("POST", "/api/estimate"): App.estimate_size,
    ("POST", "/api/queue"): App.enqueue,
    ("POST", "/api/queue/pause"): App.pause,
    ("POST", "/api/queue/resume"): App.resume,
    ("POST", "/api/queue/cancel"): App.cancel,
    ("POST", "/api/queue/retry"): App.retry,
    ("POST", "/api/delete"): App.delete,
}
