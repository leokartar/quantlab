"""Reproducibility metadata stored with every run."""
from __future__ import annotations

import platform
import subprocess
from collections.abc import Sequence
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import qlab
from qlab.datahub.manifest import load_manifest
from qlab.paths import data_dir, parquet_path, workspace_root
from qlab.resample import SESSION_OPEN_MINUTE

PACKAGES = (
    "polars", "numpy", "pandas", "pyarrow", "scipy",
    "statsmodels", "scikit-learn", "numba", "plotly", "duckdb",
)
GIT_TIMEOUT_S = 20


def package_versions() -> dict[str, str]:
    """Installed versions of the core packages."""
    return {name: version(name) for name in PACKAGES}


def _git(root: Path, *args: str) -> str | None:
    """Run git in `root`; None when git or the repository is unavailable."""
    try:
        done = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, check=True,
            text=True, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip()


def git_info(root: Path) -> dict[str, object]:
    """Current commit hash and dirty flag (None values when unavailable)."""
    commit = _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--porcelain")
    return {"commit": commit, "dirty": None if status is None else bool(status)}


def file_fingerprint(path: Path) -> dict[str, object]:
    """Size and modification time of one file."""
    st = path.stat()
    return {
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "mtime_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
    }


def data_fingerprint(assets: Sequence[str]) -> dict[str, dict[str, object]]:
    """Fingerprint of the parquet file of each asset used."""
    out: dict[str, dict[str, object]] = {}
    managed = {entry.name: entry for entry in load_manifest(data_dir()).values()}
    for asset in assets:
        path = parquet_path(asset)
        root = workspace_root()
        shown = path.relative_to(root) if path.is_relative_to(root) else path
        out[asset] = {"file": shown.as_posix(), **file_fingerprint(path)}
        if asset in managed:
            entry = managed[asset]
            out[asset] |= {
                "updated": {year: data.updated for year, data in entry.years.items()},
                "built_at": entry.built_at, "index_generated": entry.index_generated,
            }
    return out


def conventions() -> dict[str, object]:
    """Time and execution conventions the results depend on."""
    opens = {name: f"{m // 60:02d}:{m % 60:02d}" for name, m in SESSION_OPEN_MINUTE.items()}
    return {
        "canonical_tz": "UTC",
        "display_tz": "America/New_York",
        "session_open_ny": opens,
        "session_date": "trading day rolling at 17:00 New York time",
        "execution": "signal at close of bar t fills at open of bar t+1",
    }


def build_meta(assets: Sequence[str], created_utc: str, trial_number: int) -> dict[str, object]:
    """Full meta.json content for one run."""
    return {
        "created_utc": created_utc,
        "trial_number": trial_number,
        "qlab_version": qlab.__version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": package_versions(),
        "git": git_info(workspace_root()),
        "data": data_fingerprint(assets),
        "conventions": conventions(),
    }
