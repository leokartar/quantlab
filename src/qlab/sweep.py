"""Parameter sweeps, stability summary, out-of-sample split and walk-forward windows."""
from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta

import numpy as np
import polars as pl

from qlab.project import to_json

Grid = Mapping[str, Sequence[object]]
METRIC = "metric"


def grid_size(grid: Grid) -> int:
    """Number of parameter sets in a grid (use it as n_trials)."""
    return math.prod(len(v) for v in grid.values())


def param_sweep(fn: Callable[..., float | None], grid: Grid) -> pl.DataFrame:
    """Run fn(**params) -> metric for every grid point. None / NaN metrics become null."""
    if not grid or any(len(v) == 0 for v in grid.values()):
        raise ValueError("grid must have at least one parameter and no empty value lists")
    names = list(grid)
    rows = []
    for values in itertools.product(*(grid[n] for n in names)):
        params = dict(zip(names, values))
        metric = fn(**params)
        bad = metric is None or math.isnan(metric)
        rows.append({**params, METRIC: None if bad else float(metric)})
    return pl.DataFrame(rows, schema_overrides={METRIC: pl.Float64})


def stability_summary(sweep: pl.DataFrame, metric: str = METRIC) -> dict[str, object]:
    """Is the best setting an isolated spike or part of a plateau?

    neighbour_mean = mean metric of the cells next to the best cell (all axes, +-1 step);
    neighbour_ratio = neighbour_mean / best (only when best > 0).
    """
    names = [c for c in sweep.columns if c != metric]
    axes = [sorted(sweep[n].unique().to_list()) for n in names]
    index = [{v: i for i, v in enumerate(a)} for a in axes]
    cells = {
        tuple(ix[row[n]] for ix, n in zip(index, names)): row[metric]
        for row in sweep.iter_rows(named=True)
        if row[metric] is not None
    }
    if not cells:
        raise ValueError("sweep has no valid metric values")
    best_key = max(cells, key=lambda k: cells[k])
    best = cells[best_key]
    around = [
        cells[nb]
        for off in itertools.product((-1, 0, 1), repeat=len(names))
        if any(off)
        for nb in [tuple(k + o for k, o in zip(best_key, off))]
        if nb in cells
    ]
    values = np.array(list(cells.values()))
    nb_mean = float(np.mean(around)) if around else None
    return {
        "cells": len(cells),
        "best": best,
        "best_params": {n: axes[i][best_key[i]] for i, n in enumerate(names)},
        "median": float(np.median(values)),
        "share_positive": float(np.mean(values > 0.0)),
        "neighbour_mean": nb_mean,
        "neighbour_ratio": None if nb_mean is None or best <= 0.0 else nb_mean / best,
    }


def _dates(df: pl.DataFrame, col: str) -> pl.Expr:
    expr = pl.col(col)
    return expr.dt.date() if isinstance(df.schema[col], pl.Datetime) else expr


def oos_split(df: pl.DataFrame, split_date: date | str, col: str = "session_date") -> tuple[pl.DataFrame, pl.DataFrame]:
    """(in_sample, out_of_sample): rows before split_date and rows from split_date on."""
    cut = split_date if isinstance(split_date, date) else date.fromisoformat(split_date)
    d = _dates(df, col)
    return df.filter(d < cut), df.filter(d >= cut)


def walk_forward(
    bars: pl.DataFrame,
    fit: Callable[[pl.DataFrame], Mapping[str, object]],
    evaluate: Callable[[pl.DataFrame, Mapping[str, object]], Mapping[str, float | int | None]],
    train_days: int,
    test_days: int,
) -> pl.DataFrame:
    """Rolling windows on session_date: fit(train) -> params, evaluate(test, params) -> metrics.

    Train = [test_start - train_days, test_start), test = [test_start, test_start + test_days).
    The test frame starts fresh (no indicator warm-up from the train period).
    """
    if train_days < 1 or test_days < 1:
        raise ValueError("train_days and test_days must be >= 1")
    d = pl.col("session_date")
    last = bars["session_date"].max()
    test_start = bars["session_date"].min() + timedelta(days=train_days)
    rows, k = [], 0
    while test_start <= last:
        train_start = test_start - timedelta(days=train_days)
        test_end = test_start + timedelta(days=test_days)
        train = bars.filter((d >= train_start) & (d < test_start))
        test = bars.filter((d >= test_start) & (d < test_end))
        if train.height and test.height:
            params = fit(train)
            rows.append({
                "window": k, "train_start": train_start, "test_start": test_start,
                "train_bars": train.height, "test_bars": test.height,
                "params": " ".join(to_json(dict(params)).split()),
                **evaluate(test, params),
            })
        test_start, k = test_end, k + 1
    if not rows:
        raise ValueError("no walk-forward window fits the data; reduce train_days")
    return pl.DataFrame(rows, infer_schema_length=None)
