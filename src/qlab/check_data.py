"""Validate every parquet file against configs/assets.toml; write csv + html reports to reports/.

Run: python -m qlab.check_data [ASSET ...]   (no names = all installed assets)
FAIL = missing/empty file, wrong start month, too many null or crossed rows.
WARN = unexpected split-like moves, very long gaps. Jumps are only counted (info).
"""
from __future__ import annotations

import argparse
import html
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
from rich.console import Console
from rich.table import Table

from qlab.assets import Asset, load_assets
from qlab.datahub.manifest import load_manifest
from qlab.paths import data_dir, installed_parquet, workspace_root

PRICE_COLS = tuple(f"{s}_{f}" for s in ("bid", "ask") for f in ("open", "high", "low", "close"))
SPLIT_FACTORS = (2, 3, 4, 5, 10, 20)
SPLIT_TOL = 0.08
JUMP_SIGMAS = 10.0
MAD_TO_SIGMA = 1.4826
MIN_CLOSES = 3
GAP_DAYS = 5
GAP_WARN_DAYS = 14
MAX_BAD_SHARE = 0.005
PCT = 100.0
EVENT_SCHEMA = {"session_date": pl.Date, "ratio": pl.Float64, "kind": pl.String, "factor": pl.Float64}
EMPTY_FIELDS: dict[str, object] = {
    "rows": 0, "first_utc": None, "last_utc": None, "null_rows": 0, "null_pct": 0.0,
    "crossed_rows": 0, "crossed_pct": 0.0, "max_gap_days": 0, "long_gaps": 0, "splits": 0, "jumps": 0,
}
STATUS_STYLE = {"PASS": "green", "WARN": "yellow", "FAIL": "red"}


def daily_frame(path: Path) -> pl.DataFrame:
    """One row per session_date: row count, null rows, crossed rows, first/last ts, mid close."""
    bad = pl.any_horizontal([pl.col(c).is_null() for c in PRICE_COLS])
    crossed = (pl.col("bid_close") > pl.col("ask_close")).fill_null(False)
    return (
        pl.scan_parquet(str(path))
        .group_by("session_date")
        .agg(
            pl.len().alias("rows"),
            bad.sum().alias("null_rows"),
            crossed.sum().alias("crossed_rows"),
            pl.col("ts_utc").min().alias("first_ts"),
            pl.col("ts_utc").max().alias("last_ts"),
            pl.mean_horizontal("bid_close", "ask_close").drop_nulls().last().alias("close"),
        )
        .sort("session_date")
        .collect()
    )


def find_events(daily: pl.DataFrame) -> pl.DataFrame:
    """Split-like and extreme daily moves. Needs session_date and close columns.

    kind: split / reverse_split (close ratio near a factor in SPLIT_FACTORS) or jump
    (|move - median| > JUMP_SIGMAS * robust sigma, e.g. a futures roll gap).
    """
    d = daily.select("session_date", "close").drop_nulls().sort("session_date")
    if d.height < MIN_CLOSES:
        return pl.DataFrame(schema=EVENT_SCHEMA)
    close = d["close"].to_numpy()
    ratio = close[1:] / close[:-1]
    k = np.where(ratio < 1.0, 1.0 / ratio, ratio)
    factors = np.array(SPLIT_FACTORS, dtype=np.float64)
    err = np.abs(k[:, None] / factors[None, :] - 1.0)
    best = err.argmin(axis=1)
    is_split = err[np.arange(len(k)), best] <= SPLIT_TOL
    dev = (ratio - 1.0) - np.median(ratio - 1.0)
    sigma = MAD_TO_SIGMA * np.median(np.abs(dev))
    is_jump = (~is_split) & (np.abs(dev) > JUMP_SIGMAS * sigma) if sigma > 0 else np.zeros(len(k), dtype=bool)
    keep = is_split | is_jump
    kinds = np.where(is_split, np.where(ratio < 1.0, "split", "reverse_split"), "jump")
    return pl.DataFrame(
        {
            "session_date": d["session_date"][1:].filter(pl.Series(keep)),
            "ratio": ratio[keep],
            "kind": kinds[keep].tolist(),
            "factor": [float(f) if s else None for f, s in zip(factors[best][keep], is_split[keep])],
        },
        schema=EVENT_SCHEMA,
    )


def _row(asset: Asset, problems: list[str], warnings: list[str], **fields: object) -> dict[str, object]:
    status = "FAIL" if problems else "WARN" if warnings else "PASS"
    return {
        "asset": asset.name, "class": asset.asset_class, "status": status,
        **{**EMPTY_FIELDS, **fields}, "notes": "; ".join(problems + warnings),
    }


def check_asset(path: Path | None, asset: Asset) -> tuple[dict[str, object], pl.DataFrame]:
    """Check one parquet file against its config. Returns (report row, events frame)."""
    none = pl.DataFrame(schema=EVENT_SCHEMA)
    if path is None:
        return _row(asset, ["parquet file missing"], []), none
    daily = daily_frame(path)
    if daily.is_empty():
        return _row(asset, ["file has no rows"], []), none
    events = find_events(daily)
    rows = int(daily["rows"].sum())
    null_rows = int(daily["null_rows"].sum())
    crossed = int(daily["crossed_rows"].sum())
    first, last = daily["first_ts"].min(), daily["last_ts"].max()
    gaps = daily["session_date"].diff().dt.total_days().drop_nulls()
    max_gap = int(gaps.max()) if len(gaps) else 0
    n_split = events.filter(pl.col("kind") != "jump").height
    n_jump = events.height - n_split
    problems: list[str] = []
    warnings: list[str] = []
    if asset.curated and first.strftime("%Y-%m") != asset.start.strftime("%Y-%m"):
        problems.append(f"first data month {first:%Y-%m} but assets.toml says {asset.start:%Y-%m}")
    if null_rows / rows > MAX_BAD_SHARE:
        problems.append(f"{null_rows} rows with missing bid/ask prices")
    if crossed / rows > MAX_BAD_SHARE:
        problems.append(f"{crossed} crossed rows (bid_close > ask_close)")
    if n_split and not asset.split_risk:
        warnings.append(f"{n_split} split-like move(s) but split_risk=false")
    if max_gap > GAP_WARN_DAYS:
        warnings.append(f"gap of {max_gap} days between sessions")
    row = _row(
        asset, problems, warnings,
        rows=rows, first_utc=first.strftime("%Y-%m-%d %H:%M"), last_utc=last.strftime("%Y-%m-%d %H:%M"),
        null_rows=null_rows, null_pct=round(PCT * null_rows / rows, 4),
        crossed_rows=crossed, crossed_pct=round(PCT * crossed / rows, 4),
        max_gap_days=max_gap, long_gaps=int((gaps > GAP_DAYS).sum()), splits=n_split, jumps=n_jump,
    )
    return row, events


def with_from_year(asset: Asset, from_year: int | None) -> Asset:
    """Expected start of a market that was installed from a later year."""
    if from_year is None or from_year <= asset.start.year:
        return asset
    return replace(asset, start=date(from_year, 1, 1))


def html_table(df: pl.DataFrame) -> str:
    """Plain HTML table of a frame (all cells escaped)."""
    head = "".join(f"<th>{html.escape(c)}</th>" for c in df.columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape('' if v is None else str(v))}</td>" for v in row) + "</tr>"
        for row in df.iter_rows()
    )
    return f"<table border='1' cellpadding='4' style='border-collapse:collapse'><tr>{head}</tr>{body}</table>"


def write_reports(rows: pl.DataFrame, events: pl.DataFrame, out_dir: Path) -> list[Path]:
    """Write data_check.csv, data_events.csv and data_check.html into out_dir."""
    out_dir.mkdir(exist_ok=True)
    paths = [out_dir / "data_check.csv", out_dir / "data_events.csv", out_dir / "data_check.html"]
    rows.write_csv(paths[0])
    events.write_csv(paths[1])
    page = (
        "<html><head><meta charset='utf-8'><title>qlab data check</title></head><body>"
        f"<h2>Data check</h2>{html_table(rows)}<h2>Events (splits, jumps)</h2>{html_table(events)}</body></html>"
    )
    paths[2].write_text(page, encoding="utf-8")
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Exit code 1 when any FAIL."""
    parser = argparse.ArgumentParser(description="Validate parquet data against configs/assets.toml")
    parser.add_argument("assets", nargs="*", help="asset names (default: all installed)")
    args = parser.parse_args(argv)
    configured = load_assets()
    unknown = sorted(set(args.assets) - set(configured))
    if unknown:
        raise SystemExit(f"Unknown assets: {unknown}")
    root = workspace_root()
    files = installed_parquet()
    names = args.assets or sorted(set(files) & set(configured))
    absent = [] if args.assets else sorted(set(configured) - set(files))
    extras = [] if args.assets else sorted(set(files) - set(configured))
    console = Console()
    rows: list[dict[str, object]] = []
    from_years = {e.name: e.from_year for e in load_manifest(data_dir()).values()}
    events = [pl.DataFrame(schema={"asset": pl.String, **EVENT_SCHEMA})]
    for name in names:
        console.print(f"checking {name} ...")
        asset = with_from_year(configured[name], from_years.get(name))
        row, ev = check_asset(files.get(name), asset)
        rows.append(row)
        events.append(ev.with_columns(pl.lit(name).alias("asset")).select("asset", *EVENT_SCHEMA))
    report = pl.DataFrame(rows, infer_schema_length=None)
    all_events = pl.concat(events).sort("asset", "session_date")
    paths = write_reports(report, all_events, root / "reports")
    table = Table(title="qlab data check")
    for col in ("asset", "status", "rows", "first_utc", "null_pct", "crossed_rows", "max_gap_days", "splits", "jumps", "notes"):
        table.add_column(col)
    for r in rows:
        style = STATUS_STYLE[str(r["status"])]
        table.add_row(
            str(r["asset"]), f"[{style}]{r['status']}[/{style}]", str(r["rows"]), str(r["first_utc"]),
            f"{r['null_pct']}", str(r["crossed_rows"]), str(r["max_gap_days"]),
            str(r["splits"]), str(r["jumps"]), str(r["notes"]),
        )
    console.print(table)
    for extra in extras:
        console.print(f"[red]parquet file {extra} has no config entry[/red]")
    if absent:
        console.print(f"not installed ({len(absent)}): {', '.join(absent)}", soft_wrap=True)
    n_fail = sum(r["status"] == "FAIL" for r in rows) + len(extras)
    n_warn = sum(r["status"] == "WARN" for r in rows)
    console.print("reports:", ", ".join(p.relative_to(root).as_posix() for p in paths))
    if n_fail:
        console.print(f"FAIL: check_data ({n_fail} FAIL, {n_warn} WARN)")
        return 1
    console.print(f"PASS: check_data ({len(rows)} assets, {n_warn} WARN)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
