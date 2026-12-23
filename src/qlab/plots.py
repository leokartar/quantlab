"""Plotly charts. Each function returns a Figure; save it with run.save_chart(fig, "name")."""
from __future__ import annotations

import math

import numpy as np
import plotly.graph_objects as go
import polars as pl
from plotly.subplots import make_subplots

MAX_LINE_POINTS = 20_000
MAX_CANDLES = 20_000
PCT = 100.0
MARKER_SIZE = 11
AVERAGE_WIDTH = 4
YEAR_WIDTH = 1


def _thin(df: pl.DataFrame, max_points: int = MAX_LINE_POINTS) -> pl.DataFrame:
    """Keep every k-th row so that at most max_points remain (for light HTML files)."""
    return df.gather_every(max(1, math.ceil(df.height / max_points)))


def equity_drawdown(equity: pl.DataFrame, title: str = "Equity and drawdown") -> go.Figure:
    """Equity curve (top) and drawdown in % (bottom). Needs ts, equity."""
    full = equity.with_columns((pl.col("equity") / pl.col("equity").cum_max() - 1.0).alias("dd"))
    curve = _thin(full)
    x = curve["ts"].to_list()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3], vertical_spacing=0.04)
    fig.add_trace(go.Scatter(x=x, y=curve["equity"].to_list(), name="equity"), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=(curve["dd"] * PCT).to_list(), name="drawdown %", fill="tozeroy"), row=2, col=1)
    fig.update_layout(title=title)
    return fig


def trade_distribution(trades: pl.DataFrame, title: str = "Trade distribution") -> go.Figure:
    """Histogram of trade returns (%) and bars held vs return."""
    if trades.is_empty():
        raise ValueError("No trades to plot")
    pct = (trades["ret"] * PCT).to_list()
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Trade return (%)", "Bars held vs return (%)"))
    fig.add_trace(go.Histogram(x=pct, name="return %"), row=1, col=1)
    fig.add_trace(go.Scatter(x=trades["bars_held"].to_list(), y=pct, mode="markers", name="trades"), row=1, col=2)
    fig.add_vline(x=0.0, row=1, col=1)
    fig.update_layout(title=title)
    return fig


def param_heatmap(sweep: pl.DataFrame, x: str, y: str, metric: str = "metric", title: str = "Parameter sweep") -> go.Figure:
    """Heatmap of a metric over two parameters (filter the sweep first when it has more than two)."""
    if sweep.select(x, y).unique().height != sweep.height:
        raise ValueError(f"Several rows share the same ({x}, {y}); filter other parameters first")
    xs, ys = sweep[x].unique().sort().to_list(), sweep[y].unique().sort().to_list()
    xi, yi = {v: i for i, v in enumerate(xs)}, {v: i for i, v in enumerate(ys)}
    z = np.full((len(ys), len(xs)), np.nan)
    for row in sweep.iter_rows(named=True):
        if row[metric] is not None:
            z[yi[row[y]], xi[row[x]]] = row[metric]
    fig = go.Figure(go.Heatmap(z=z, x=xs, y=ys, colorscale="RdYlGn", text=np.round(z, 2), texttemplate="%{text}"))
    fig.update_xaxes(title=x, type="category")
    fig.update_yaxes(title=y, type="category")
    fig.update_layout(title=title)
    return fig


def seasonality_chart(paths: pl.DataFrame, title: str = "Seasonality") -> go.Figure:
    """Per-year lines (thin) and the average (bold) from explore.seasonal_paths."""
    x = paths["offset"].to_list()
    fig = go.Figure()
    for col in paths.columns:
        if col not in ("offset", "average"):
            fig.add_trace(go.Scatter(x=x, y=paths[col].to_list(), name=col, line={"width": YEAR_WIDTH}, opacity=0.6))
    fig.add_trace(go.Scatter(x=x, y=paths["average"].to_list(), name="average", line={"width": AVERAGE_WIDTH}))
    fig.update_layout(title=title, xaxis_title="calendar days since window start", yaxis_title="rebased to 100")
    return fig


def candlestick_trades(bars: pl.DataFrame, trades: pl.DataFrame | None = None, title: str = "Price and trades") -> go.Figure:
    """Zoomable candlesticks with entry (triangles) and exit (x) markers. Bid prices if bars have bid_/ask_."""
    if bars.height > MAX_CANDLES:
        raise ValueError(f"{bars.height} candles is too many (max {MAX_CANDLES}); plot a shorter window")
    p = "" if "open" in bars.columns else "bid_"
    fig = go.Figure(go.Candlestick(
        x=bars["ts"].to_list(), open=bars[f"{p}open"].to_list(), high=bars[f"{p}high"].to_list(),
        low=bars[f"{p}low"].to_list(), close=bars[f"{p}close"].to_list(), name="price"))
    if trades is not None and trades.height:
        lo, hi = bars["ts"].min(), bars["ts"].max()
        marks = (
            ("long entry", pl.col("side") == 1, "entry_time", "entry_px", "triangle-up"),
            ("short entry", pl.col("side") == -1, "entry_time", "entry_px", "triangle-down"),
            ("exit", pl.lit(True), "exit_time", "exit_px", "x"),
        )
        for label, cond, tcol, pcol, symbol in marks:
            sel = trades.filter(cond & pl.col(tcol).is_between(lo, hi))
            if sel.height:
                fig.add_trace(go.Scatter(
                    x=sel[tcol].to_list(), y=sel[pcol].to_list(), mode="markers", name=label,
                    marker={"symbol": symbol, "size": MARKER_SIZE}))
    fig.update_layout(title=title, xaxis_rangeslider_visible=False)
    return fig


def correlation_heatmap(corr: pl.DataFrame, title: str = "Correlation") -> go.Figure:
    """Heatmap of explore.correlation_matrix output."""
    labels = corr["asset"].to_list()
    z = corr.select(labels).to_numpy()
    fig = go.Figure(go.Heatmap(z=z, x=labels, y=labels, zmin=-1.0, zmax=1.0, colorscale="RdBu",
                               text=np.round(z, 2), texttemplate="%{text}"))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(title=title)
    return fig
