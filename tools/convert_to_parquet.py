"""Convert a folder tree of Dukascopy M1 CSV files.

Input  : <ROOT>/<CLASS>/<ASSET>/<ASSET>_<year>_<bid|ask>.csv[.gz]   (never modified or deleted)
Output : <OUT>/<CLASS>/<ASSET>.parquet   (+ <OUT>/_reports/conversion_report_<date_time>.csv)
Usage  : convert_to_parquet.py [ROOT] [OUT] [--force]
"""
import sys
import time
from dataclasses import asdict
from pathlib import Path

import polars as pl

from qlab.datahub.catalog import CLASS_BY_CAT
from qlab.datahub.convert import build, write_parquet


def convert(cls: str, folder: Path, out: Path, force: bool) -> dict[str, object]:
    """Convert one asset folder; problems are reported in the status, not raised."""
    asset = folder.name
    head = {"class": cls, "asset": asset}
    target = out / cls / f"{asset}.parquet"
    if target.exists() and not force:
        return {**head, "status": "SKIPPED (already exists)"}
    bid = sorted(folder.glob(f"{asset}_*_bid.csv*"))
    ask = sorted(folder.glob(f"{asset}_*_ask.csv*"))
    try:
        df, report = build(bid, ask)
        write_parquet(df, target)
    except (OSError, ValueError, pl.exceptions.PolarsError) as error:
        return {**head, "status": f"ERROR: {error}"}
    size = round(target.stat().st_size / 1e6, 1)
    return {**head, "status": "OK", **asdict(report), "years": f"{len(bid)}b/{len(ask)}a", "mb": size}


def main(argv: list[str]) -> int:
    paths = [a for a in argv if a != "--force"]
    root = Path(paths[0]) if paths else Path(".")
    out = Path(paths[1]) if len(paths) > 1 else root / "parquet"
    rows = []
    for cls in dict.fromkeys(CLASS_BY_CAT.values()):
        for folder in sorted(p for p in (root / cls).glob("*") if p.is_dir()):
            row = convert(cls, folder, out, "--force" in argv)
            rows.append(row)
            print(f"[{str(row['status'])[:7]:7}] {cls}/{row['asset']} {row.get('rows', '')}", flush=True)
    if not rows:
        print(f"Nothing found under {root.resolve()} (expected folders like FOREX/EURUSD/...).")
        return 1
    new = [r for r in rows if r["status"] != "SKIPPED (already exists)"]
    if new:
        reports = out / "_reports"
        reports.mkdir(parents=True, exist_ok=True)
        report = reports / f"conversion_report_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        pl.DataFrame(new, infer_schema_length=None).write_csv(report)
        print("report:", report)
    errors = [r for r in new if r["status"] != "OK"]
    for row in errors:
        print(row["class"], row["asset"], row["status"])
    print(f"converted={len(new) - len(errors)} skipped={len(rows) - len(new)} errors={len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
