"""Project detection, run folders, results logging and metadata."""
import csv
import dataclasses
import json
from datetime import date
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import polars as pl
import pytest

from qlab.meta import build_meta, file_fingerprint, git_info, package_versions
from qlab.paths import parquet_path, workspace_root
from qlab.project import Project, detect_project_dir, to_json


@dataclasses.dataclass
class Cfg:
    a: int


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    projects = tmp_path / "projects"
    (projects / "alpha" / "sub").mkdir(parents=True)
    (projects / "_template").mkdir()
    (tmp_path / "other").mkdir()
    return projects


def _project(root: Path) -> Project:
    return Project(root / "alpha", projects_root=root)


def _index_rows(p: Project) -> list[dict[str, str]]:
    with p.index_path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_detect_script_inside_project(root: Path) -> None:
    script = root / "alpha" / "sub" / "x.py"
    script.write_text("", encoding="utf-8")
    assert detect_project_dir(script, root) == (root / "alpha").resolve()


def test_detect_fallback_and_refusals(root: Path, tmp_path: Path) -> None:
    assert detect_project_dir(tmp_path / "other", root) == (tmp_path / "other").resolve()
    with pytest.raises(ValueError):
        detect_project_dir(root, root)
    with pytest.raises(ValueError):
        detect_project_dir(tmp_path, root)


def test_project_creates_results_and_keeps_notes(root: Path) -> None:
    p = _project(root)
    assert p.results_dir.is_dir() and p.notes_path.is_file()
    p.notes_path.write_text("mine", encoding="utf-8")
    _project(root)
    assert p.notes_path.read_text(encoding="utf-8") == "mine"


def test_template_and_missing_folder_refused(root: Path) -> None:
    with pytest.raises(ValueError):
        Project(root / "_template", projects_root=root)
    with pytest.raises(FileNotFoundError):
        Project(root / "nope", projects_root=root)


def test_run_files_index_and_trial_counter(root: Path) -> None:
    p = _project(root)
    params = {"d": date(2020, 1, 1), "n": np.float64(1.5), "cfg": Cfg(3), "arr": np.arange(3)}
    r = p.run("test_run", params, n_trials=5)
    saved = json.loads((r.dir / "params.json").read_text(encoding="utf-8"))
    assert saved == {"d": "2020-01-01", "n": 1.5, "cfg": {"a": 3}, "arr": [0, 1, 2]}
    meta = json.loads((r.dir / "meta.json").read_text(encoding="utf-8"))
    for key in ("created_utc", "qlab_version", "packages", "git", "data", "conventions"):
        assert key in meta
    assert meta["trial_number"] == 5
    r2 = p.run("test_run", n_trials=3)
    assert r2.dir != r.dir and r2.dir.is_dir()
    assert p.trial_count() == 8
    rows = _index_rows(p)
    assert [x["n_trials"] for x in rows] == ["5", "3"]
    assert rows[0]["run_id"] == r.run_id
    assert p.run("explore", n_trials=0) and p.trial_count() == 8


def test_bad_arguments_leave_nothing_behind(root: Path) -> None:
    p = _project(root)
    for bad in ("a b", "../x", ""):
        with pytest.raises(ValueError):
            p.run(bad)
    with pytest.raises(ValueError):
        p.run("ok", n_trials=-1)
    with pytest.raises(TypeError):
        p.run("ok", {"x": object()})
    with pytest.raises(FileNotFoundError):
        p.run("ok", assets=["NOPE"])
    assert list(p.results_dir.iterdir()) == []


def test_save_files_roundtrip_and_validation(root: Path) -> None:
    r = _project(root).run("io")
    trades = pl.DataFrame({"pnl": [1.0, -2.0]})
    r.save_trades(trades)
    r.save_equity(pl.DataFrame({"equity": [1.0, 1.1]}))
    r.save_stats({"sharpe": np.float64(1.2)})
    assert pl.read_parquet(r.dir / "trades.parquet").equals(trades)
    assert json.loads((r.dir / "stats.json").read_text(encoding="utf-8"))["sharpe"] == 1.2
    r.save_chart(go.Figure(go.Scatter(x=[1, 2], y=[1, 2])), "chart1")
    assert "plotly" in (r.dir / "chart1.html").read_text(encoding="utf-8").lower()
    with pytest.raises(ValueError):
        r.save_chart(go.Figure(), "a/b")
    with pytest.raises(TypeError):
        r.save_chart("not a figure", "x")
    with pytest.raises(TypeError):
        r.save_trades([1, 2])  # type: ignore[arg-type]


def test_all_outputs_stay_inside_project(root: Path, tmp_path: Path) -> None:
    r = _project(root).run("inside")
    r.save_json("extra", {"a": 1})
    project_dir = (root / "alpha").resolve()
    files = [f for f in tmp_path.rglob("*") if f.is_file()]
    assert files
    assert all(project_dir in f.resolve().parents for f in files)


def test_to_json_rejects_unknown_types() -> None:
    with pytest.raises(TypeError):
        to_json({"x": object()})


def test_meta_helpers(tmp_path: Path) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"abc")
    fp = file_fingerprint(f)
    assert fp["size"] == 3 and isinstance(fp["mtime_ns"], int)
    assert package_versions()["polars"]
    assert set(git_info(workspace_root())) == {"commit", "dirty"}
    assert git_info(tmp_path) == {"commit": None, "dirty": None}


def test_meta_data_fingerprint_real_file() -> None:
    try:
        parquet_path("EURUSD")
    except FileNotFoundError:
        pytest.skip("EURUSD parquet missing")
    entry = build_meta(["EURUSD"], "t", 1)["data"]["EURUSD"]  # type: ignore[index]
    assert entry["size"] > 0 and entry["file"].endswith("EURUSD.parquet")
