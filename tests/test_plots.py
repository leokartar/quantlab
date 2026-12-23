"""Plots return figures with the expected traces."""
from datetime import datetime, timedelta

import plotly.graph_objects as go
import polars as pl
import pytest

from qlab.plots import (
    candlestick_trades, correlation_heatmap, equity_drawdown, param_heatmap,
    seasonality_chart, trade_distribution,
)


def _ts(n: int) -> list[datetime]:
    return [datetime(2020, 1, 1) + timedelta(days=i) for i in range(n)]


def _bars(n: int = 10) -> pl.DataFrame:
    px = [100.0 + i for i in range(n)]
    return pl.DataFrame({"ts": _ts(n), "open": px, "high": [p + 1 for p in px],
                         "low": [p - 1 for p in px], "close": [p + 0.5 for p in px]})


def _trades() -> pl.DataFrame:
    ts = _ts(10)
    return pl.DataFrame({
        "entry_time": [ts[1], ts[5]], "exit_time": [ts[3], ts[7]], "side": [1, -1],
        "entry_px": [101.0, 105.0], "exit_px": [103.0, 107.0],
        "ret": [0.02, -0.02], "bars_held": [2, 2],
    })


def test_equity_drawdown() -> None:
    eq = pl.DataFrame({"ts": _ts(5), "equity": [1.0, 1.2, 0.9, 1.0, 1.3], "position": [0.0] * 5})
    fig = equity_drawdown(eq)
    assert isinstance(fig, go.Figure) and len(fig.data) == 2
    assert min(fig.data[1].y) == pytest.approx((0.9 / 1.2 - 1) * 100)
    assert "plotly" in fig.to_html(include_plotlyjs=False).lower()


def test_trade_distribution() -> None:
    assert len(trade_distribution(_trades()).data) == 2
    with pytest.raises(ValueError):
        trade_distribution(_trades().clear())


def test_param_heatmap() -> None:
    sweep = pl.DataFrame({"a": [1, 1, 2, 2], "b": [10, 20, 10, 20], "metric": [1.0, 2.0, None, 4.0]})
    fig = param_heatmap(sweep, "a", "b")
    z = fig.data[0].z
    assert len(fig.data) == 1 and z.shape == (2, 2) and z[1][1] == 4.0
    with pytest.raises(ValueError):
        param_heatmap(pl.concat([sweep, sweep]), "a", "b")


def test_seasonality_chart() -> None:
    paths = pl.DataFrame({"offset": [0, 1], "2019": [100.0, 101.0], "2020": [100.0, 99.0], "average": [100.0, 100.0]})
    assert len(seasonality_chart(paths).data) == 3


def test_candlestick_trades() -> None:
    assert len(candlestick_trades(_bars()).data) == 1
    fig = candlestick_trades(_bars(), _trades())
    assert [t.name for t in fig.data] == ["price", "long entry", "short entry", "exit"]
    inside = candlestick_trades(_bars().head(4), _trades())
    assert [t.name for t in inside.data] == ["price", "long entry", "exit"]
    with pytest.raises(ValueError):
        candlestick_trades(pl.concat([_bars(10)] * 3000))


def test_correlation_heatmap() -> None:
    corr = pl.DataFrame({"asset": ["a", "b"], "a": [1.0, 0.5], "b": [0.5, 1.0]})
    fig = correlation_heatmap(corr)
    assert len(fig.data) == 1 and fig.data[0].z.shape == (2, 2)
