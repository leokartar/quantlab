"""Research projects: one folder under projects/, every output stays inside it."""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path

import polars as pl

from qlab.meta import build_meta
from qlab.paths import workspace_root

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
INDEX_COLUMNS = ("run_id", "created_utc", "run_name", "n_trials", "assets", "params_sha")
HASH_CHARS = 12
PLOTLY_JS = True  # embed plotly.js in each chart so HTML files work offline
NOTES_TEMPLATE = "# Notes\n\n## Hypothesis\n\n## Design\n\n## Findings\n\n## Decision log\n"


def _json_default(obj: object) -> object:
    """JSON encoder for dates, paths, dataclasses and numpy values."""
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    if hasattr(obj, "tolist"):
        return obj.tolist()
    raise TypeError(f"Cannot save {type(obj).__name__} as JSON")


def to_json(obj: object) -> str:
    """Stable, readable JSON text."""
    return json.dumps(obj, indent=2, sort_keys=True, default=_json_default)


def _main_script() -> Path | None:
    """Path of the running script (also VS Code Interactive Window), if known."""
    main = sys.modules.get("__main__")
    for attr in ("__file__", "__vsc_ipynb_file__"):
        value = getattr(main, attr, None)
        if value:
            return Path(value)
    return None


def _as_folder(location: Path) -> Path:
    location = location.resolve()
    return location.parent if location.is_file() else location


def _under_projects(folder: Path, projects_root: Path) -> Path | None:
    """The folder directly below projects_root that contains `folder`."""
    for candidate in (folder, *folder.parents):
        if candidate.parent == projects_root:
            return candidate
    return None


def detect_project_dir(location: Path | str | None = None, projects_root: Path | None = None) -> Path:
    """Project folder of a path, else of the running script, else the current directory."""
    root = (projects_root or workspace_root() / "projects").resolve()
    if location is not None:
        candidates = [_as_folder(Path(location))]
    else:
        script = _main_script()
        candidates = ([_as_folder(script)] if script else []) + [Path.cwd().resolve()]
    for folder in candidates:
        found = _under_projects(folder, root)
        if found is not None:
            return found
    fallback = candidates[-1]
    if fallback in (root, root.parent):
        raise ValueError(
            "Cannot detect a project: run a script located in projects/<name>/ or pass Project(path)"
        )
    return fallback


class Run:
    """One run folder: results/<YYYYmmdd_HHMMSS>_<run_name>/."""

    def __init__(self, directory: Path, run_id: str) -> None:
        self.dir = directory
        self.run_id = run_id

    def _file(self, stem: str, suffix: str) -> Path:
        if not NAME_RE.fullmatch(stem):
            raise ValueError(f"Bad file name {stem!r}: use letters, digits, _ or - only")
        return self.dir / f"{stem}{suffix}"

    def _save_frame(self, stem: str, df: pl.DataFrame) -> Path:
        if not isinstance(df, pl.DataFrame):
            raise TypeError(f"{stem} must be a polars DataFrame, got {type(df).__name__}")
        path = self._file(stem, ".parquet")
        df.write_parquet(path)
        return path

    def save_json(self, name: str, obj: object) -> Path:
        """Save any JSON-able object as <name>.json."""
        path = self._file(name, ".json")
        path.write_text(to_json(obj), encoding="utf-8")
        return path

    def save_trades(self, df: pl.DataFrame) -> Path:
        """Save trades.parquet."""
        return self._save_frame("trades", df)

    def save_equity(self, df: pl.DataFrame) -> Path:
        """Save equity.parquet."""
        return self._save_frame("equity", df)

    def save_stats(self, stats: Mapping[str, object]) -> Path:
        """Save stats.json."""
        return self.save_json("stats", dict(stats))

    def save_chart(self, fig: object, name: str) -> Path:
        """Save a plotly figure as <name>.html."""
        if not hasattr(fig, "write_html"):
            raise TypeError(f"Expected a plotly figure, got {type(fig).__name__}")
        path = self._file(name, ".html")
        fig.write_html(str(path), include_plotlyjs=PLOTLY_JS)
        return path


class Project:
    """A research project = a folder directly inside projects/."""

    def __init__(self, path: Path | str | None = None, projects_root: Path | str | None = None) -> None:
        root = None if projects_root is None else Path(projects_root)
        self.dir = detect_project_dir(path, root)
        if not self.dir.is_dir():
            raise FileNotFoundError(f"Project folder does not exist: {self.dir}")
        if self.dir.name.startswith("_"):
            raise ValueError(f"{self.dir.name} is a template folder; create a project: bash ql.sh new <name>")
        self.name = self.dir.name
        self.results_dir = self.dir / "results"
        self.notes_path = self.dir / "notes.md"
        self.index_path = self.results_dir / "runs_index.csv"
        self.results_dir.mkdir(exist_ok=True)
        if not self.notes_path.exists():
            self.notes_path.write_text(NOTES_TEMPLATE, encoding="utf-8")

    def trial_count(self) -> int:
        """Total trials logged so far (sum of n_trials in runs_index.csv)."""
        if not self.index_path.exists():
            return 0
        with self.index_path.open(newline="", encoding="utf-8") as fh:
            return sum(int(row["n_trials"]) for row in csv.DictReader(fh))

    def _new_run_id(self, run_name: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_id, k = f"{stamp}_{run_name}", 1
        while (self.results_dir / run_id).exists():
            k += 1
            run_id = f"{stamp}_{run_name}_{k}"
        return run_id

    def run(
        self,
        run_name: str,
        params: Mapping[str, object] | None = None,
        assets: Sequence[str] = (),
        n_trials: int = 1,
    ) -> Run:
        """Create a run folder with params.json and meta.json and log it in runs_index.csv.

        n_trials = number of parameter sets this run tried (grid size for a sweep; 0 for exploration).
        """
        if not NAME_RE.fullmatch(run_name):
            raise ValueError(f"Bad run_name {run_name!r}: use letters, digits, _ or - only")
        if n_trials < 0:
            raise ValueError("n_trials must be >= 0")
        params_text = to_json(dict(params or {}))
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        meta_text = to_json(build_meta(assets, created, self.trial_count() + n_trials))
        run_id = self._new_run_id(run_name)
        run_dir = self.results_dir / run_id
        run_dir.mkdir()
        (run_dir / "params.json").write_text(params_text, encoding="utf-8")
        (run_dir / "meta.json").write_text(meta_text, encoding="utf-8")
        sha = hashlib.sha256(params_text.encode("utf-8")).hexdigest()[:HASH_CHARS]
        is_new = not self.index_path.exists()
        with self.index_path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            if is_new:
                writer.writerow(INDEX_COLUMNS)
            writer.writerow([run_id, created, run_name, n_trials, "+".join(assets), sha])
        return Run(run_dir, run_id)
