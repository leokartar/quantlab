"""Command line: python -m qlab.datahub list|status|sync|add|update|remove|convert."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from qlab.datahub.catalog import PROFILES, select, watchlist
from qlab.datahub.engine import FAILURES, Options, check_space, connect, plan, remove, run
from qlab.datahub.generated import refresh
from qlab.datahub.importer import convert_folder
from qlab.datahub.manifest import load_manifest
from qlab.datahub.settings import load_options
from qlab.paths import data_dir, installed_parquet, workspace_root



def _options(root: Path, args: argparse.Namespace) -> Options:
    return load_options(root, args.from_year, args.keep_raw, args.rebuild)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qlab.datahub")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="markets of the source").add_argument("text", nargs="?", default="")
    commands.add_parser("status", help="installed markets")
    sync = commands.add_parser("sync", help="install and update a profile")
    sync.add_argument("--profile", choices=[p for p in PROFILES if p != "custom"], default="watchlist")
    sync.add_argument("--markets", help="comma separated names or keys")
    add = commands.add_parser("add", help="install markets")
    add.add_argument("names", nargs="+")
    update = commands.add_parser("update", help="refresh what the data hub installed")
    for command in (sync, add, update):
        command.add_argument("--from-year", type=int)
        command.add_argument("--keep-raw", action="store_true")
        command.add_argument("--rebuild", action="store_true")
    delete = commands.add_parser("remove", help="delete installed markets")
    delete.add_argument("names", nargs="+")
    delete.add_argument("--yes", action="store_true")
    convert = commands.add_parser("convert", help="convert a folder of Dukascopy CSV files")
    convert.add_argument("path", type=Path)
    convert.add_argument("--force", action="store_true")
    return parser


def _status(root: Path) -> int:
    manifest = {e.name: e for e in load_manifest(data_dir(root)).values()}
    installed = installed_parquet()
    for name, path in sorted(installed.items()):
        entry = manifest.get(name)
        info = f"years {min(entry.years)}-{max(entry.years)}" if entry else "not managed by the data hub"
        print(f"{name:14} {path.parent.name:10} {path.stat().st_size / 1e6:8.0f} MB  {info}")
    print(f"{len(installed)} installed in {data_dir(root)}")
    return 0


def _list(root: Path, text: str) -> int:
    ctx, installed = connect(root), installed_parquet()
    wanted = text.casefold()
    for market in ctx.catalog.markets.values():
        years = ctx.index.years(market.key)
        if years and wanted in f"{market.key} {market.name} {market.label} {market.cat}".casefold():
            mark = "*" if market.name in installed else " "
            print(f"{mark} {market.name:16} {market.asset_class:10} {min(years)}  {market.label}")
    return 0


def _install(root: Path, args: argparse.Namespace) -> int:
    ctx, options = connect(root), _options(root, args)
    with_data = {key for key in ctx.index.markets if ctx.index.years(key)}
    if args.command == "update":
        picked = select(ctx.catalog, with_data, "custom", list(load_manifest(ctx.data)))
    elif args.command == "add":
        picked = select(ctx.catalog, with_data, "custom", args.names)
    elif args.markets:
        picked = select(ctx.catalog, with_data, "custom", args.markets.split(","))
    else:
        names = watchlist(root) if args.profile == "watchlist" else []
        picked = select(ctx.catalog, with_data, args.profile, names)
    tasks, notes = plan(ctx, picked.markets, options)
    notes += [f"{name}: the source has no data" for name in picked.no_data]
    for note in notes:
        print(note)
    if not tasks:
        refresh(ctx.data)
        print("Nothing to download.")
        return 0
    print(f"{len(tasks)} markets: {check_space(ctx, tasks, options)}", flush=True)
    failed = run(ctx, tasks, options)
    refresh(ctx.data)
    print(f"Done: {len(tasks) - len(failed)} ok, {len(failed)} failed {', '.join(failed)}")
    return 1 if failed else 0


def _convert(root: Path, folder: Path, force: bool) -> int:
    lines, failed = convert_folder(root, folder, force)
    print("\n".join(lines))
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None, root: Path | None = None) -> int:
    args = _parser().parse_args(argv)
    home = root or workspace_root()
    try:
        if args.command == "status":
            return _status(home)
        if args.command == "list":
            return _list(home, args.text)
        if args.command == "convert":
            return _convert(home, args.path, args.force)
        if args.command == "remove":
            if not args.yes:
                print(f"This deletes {', '.join(args.names)}. Run again with --yes.")
                return 1
            remove(data_dir(home), args.names, installed_parquet())
            refresh(data_dir(home))
            print(f"Removed {', '.join(args.names)}")
            return 0
        return _install(home, args)
    except FAILURES as error:
        print(f"ERROR: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
