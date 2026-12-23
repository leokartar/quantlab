"""Plan and run installs and updates: download, convert, verify, record."""
from __future__ import annotations

import http.client
import io
import shutil
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

from qlab.datahub.catalog import Catalog, Market, load_catalog
from qlab.datahub.convert import build, replace_years, write_parquet
from qlab.datahub.download import WORKERS, Job, Monitor, download_all
from qlab.datahub.estimate import estimate, free_bytes
from qlab.datahub.manifest import Entry, changed_years, load_manifest, save_manifest
from qlab.datahub.source import Index, Source, YearData, check_key, fetch_json, load_source, parse_index
from qlab.paths import data_dir, installed_parquet

FAILURES = (OSError, ValueError, http.client.HTTPException, pl.exceptions.PolarsError)


@dataclass(frozen=True)
class Options:
    from_year: int | None = None
    keep_raw: bool = False
    workers: int = WORKERS
    rebuild: bool = False  # replace files, including ones the data hub did not create


@dataclass(frozen=True)
class Context:
    data: Path
    source: Source
    index: Index
    catalog: Catalog


@dataclass(frozen=True)
class Task:
    market: Market
    years: dict[int, YearData]  # years to download
    merge: bool  # keep the other years of the existing file
    from_year: int | None


def connect(root: Path) -> Context:
    """Read the index and the market list of the source."""
    source = load_source(root)
    index = parse_index(fetch_json(source.index_url()))
    catalog = load_catalog(fetch_json(source.catalog_url()), root)
    return Context(data_dir(root), source, index, catalog)


def plan(ctx: Context, markets: Sequence[Market], options: Options) -> tuple[list[Task], list[str]]:
    """What has to be done, plus one note for every market that is skipped."""
    manifest, installed = load_manifest(ctx.data), installed_parquet()
    tasks: list[Task] = []
    notes: list[str] = []
    for market in markets:
        entry = manifest.get(market.key)
        name = entry.name if entry else market.name
        if name in installed and entry is None and not options.rebuild:
            notes.append(f"{market.name}: existing file kept (use --rebuild to replace it)")
            continue
        from_year = options.from_year or (entry.from_year if entry else None)
        available = ctx.index.years(market.key, from_year)
        if not available:
            notes.append(f"{market.name}: the source has no data")
            continue
        merge = entry is not None and name in installed and not options.rebuild
        years = changed_years(entry, available) if merge else list(available)
        if not years and name == market.name:
            notes.append(f"{market.name}: up to date")
            continue
        tasks.append(Task(market, {y: available[y] for y in years}, merge, from_year))
    return tasks, notes


def check_space(ctx: Context, tasks: Sequence[Task], options: Options) -> str:
    """Return a size summary, or raise when the disk is too small."""
    size = estimate([t.years for t in tasks], options.keep_raw)
    manifest = load_manifest(ctx.data)
    rewritten = max((manifest[t.market.key].parquet_bytes for t in tasks if t.merge), default=0)
    needed, free = size.required_bytes + rewritten, free_bytes(ctx.data)
    text = f"download {size.download_bytes / 1e9:.2f} GB, needs {needed / 1e9:.2f} GB, free {free / 1e9:.1f} GB"
    if needed > free:
        raise ValueError(f"Not enough disk space: {text}")
    return text


def _download(ctx: Context, task: Task, folder: Path, workers: int, monitor: Monitor) -> dict[str, list[Path]]:
    key = task.market.key
    jobs: dict[str, list[Job]] = {"bid": [], "ask": []}
    for year, data in task.years.items():
        for side, size in (("bid", data.bid_bytes), ("ask", data.ask_bytes)):
            if size:
                target = folder / f"{key}_{year}_{side}.csv.gz"
                jobs[side].append(Job(ctx.source.year_url(key, year, side), target, size))
    download_all([*jobs["bid"], *jobs["ask"]], workers, monitor=monitor)
    return {side: [job.target for job in items] for side, items in jobs.items()}


def install(ctx: Context, task: Task, options: Options, monitor: Monitor = Monitor()) -> Entry:
    """Do one task and record it in the manifest."""
    market = task.market
    manifest, installed = load_manifest(ctx.data), installed_parquet()
    entry = manifest.get(market.key)
    old = installed.get(entry.name if entry else market.name)
    target = ctx.data / "parquet" / market.asset_class / f"{check_key(market.name)}.parquet"
    folder = ctx.data / "cache" / check_key(market.key)
    if task.years:
        files = _download(ctx, task, folder, options.workers, monitor)
        df, _ = build(files["bid"], files["ask"])
        if task.merge and old is not None:
            previous = pl.read_parquet(io.BytesIO(old.read_bytes()))  # no file lock on Windows
            df = replace_years(previous, df, list(task.years))
        write_parquet(df, target)
        if old is not None and old.resolve() != target.resolve():
            old.unlink()
        rows = df.height
    else:  # only the local name changed
        target.parent.mkdir(parents=True, exist_ok=True)
        old.replace(target)
        rows = entry.rows
    years = {**(entry.years if task.merge and entry else {}), **task.years}
    done = Entry(
        market.name, market.asset_class, years, task.from_year, rows, target.stat().st_size,
        datetime.now(timezone.utc).isoformat(timespec="seconds"), ctx.index.generated, ctx.source.repo, market.session,
    )
    save_manifest(ctx.data, {**manifest, market.key: done})
    if not options.keep_raw and folder.is_dir():
        shutil.rmtree(folder)
    return done


def run(ctx: Context, tasks: Sequence[Task], options: Options) -> list[str]:
    """Run all tasks, one progress line each; returns the names that failed."""
    failed: list[str] = []
    for number, task in enumerate(tasks, 1):
        head, started = f"[{number}/{len(tasks)}] {task.market.name}", time.monotonic()
        try:
            done = install(ctx, task, options)
        except FAILURES as error:
            failed.append(task.market.name)
            print(f"{head}  FAILED: {error}", flush=True)
            continue
        took = time.monotonic() - started
        print(f"{head}  OK  {done.rows:,} rows  {done.parquet_bytes / 1e6:.0f} MB  {took:.0f}s", flush=True)
    return failed


def remove(data: Path, names: Sequence[str], installed: Mapping[str, Path]) -> None:
    """Delete installed markets (parquet, cache and manifest entry)."""
    unknown = [n for n in names if n not in installed]
    if unknown:
        raise ValueError(f"Not installed: {', '.join(unknown)}")
    manifest = load_manifest(data)
    for name in names:
        installed[name].unlink()
        for key in [k for k, e in manifest.items() if e.name == name]:
            shutil.rmtree(data / "cache" / check_key(key), ignore_errors=True)
            del manifest[key]
    save_manifest(data, manifest)
