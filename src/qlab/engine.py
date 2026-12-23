"""Bar-based backtest engine: a signal at the close of bar t fills at the open of bar t+1.

- target[t] in [-1, 1] (times leverage) is the position wanted after the close of bar t.
- Bars with bid_*/ask_* columns (price="both"): buys fill at ask, sells at bid.
  Plain open/high/low/close bars (mid, bid or ask): no spread.
- Every fill moves against you by slippage_bps; commission_bps of notional is paid per side.
- Any change of the target closes the open trade and opens a new one (costs paid twice).
- After a stop-loss / take-profit exit the engine stays flat until the target changes.
- Stop and take-profit are checked intrabar; the stop wins when both are hit in one bar.
- Equity starts at 1.0 and is floored at 0 (ruin). An open trade is closed at the last close.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numba as nb
import numpy as np
import polars as pl

from qlab.assets import get_asset

BPS = 1e4
NO_LEVEL = 0.0
INITIAL_EQUITY = 1.0
PRICE_FIELDS = ("open", "high", "low", "close")
SIGNAL, STOP, TAKE_PROFIT, END = 0, 1, 2, 3
REASONS = ("signal", "stop", "take_profit", "end")
TRADE_COLS = 11


@dataclass(frozen=True)
class Costs:
    """Trading costs per side. No defaults on purpose."""

    commission_bps: float
    slippage_bps: float

    def __post_init__(self) -> None:
        if self.commission_bps < 0 or self.slippage_bps < 0:
            raise ValueError("Costs must be >= 0")


@dataclass(frozen=True)
class BacktestResult:
    """trades: one row per trade. equity: ts, equity, position (signed size held in the bar)."""

    trades: pl.DataFrame
    equity: pl.DataFrame


@nb.njit
def _close_trade(tr, k, ent_i, ext_i, side, size, ent_fill, ext_fill,
                 eq_before, eq_base, comm, mae, mfe, reason):
    """Write trade k into tr and return the equity after the exit."""
    eq_after = eq_base * (1.0 + side * size * (ext_fill / ent_fill - 1.0)) - size * comm * eq_base
    if eq_after < 0.0:
        eq_after = 0.0
    tr[k, 0] = ent_i
    tr[k, 1] = ext_i
    tr[k, 2] = side
    tr[k, 3] = size
    tr[k, 4] = ent_fill
    tr[k, 5] = ext_fill
    tr[k, 6] = eq_after - eq_before
    tr[k, 7] = eq_after / eq_before - 1.0
    tr[k, 8] = mae
    tr[k, 9] = mfe
    tr[k, 10] = reason
    return eq_after


@nb.njit
def _simulate(bo, bh, bl, bc, ao, ah, al, ac, target, comm, slip, sl, tp):
    """Bar loop. b* = bid (sell side) OHLC, a* = ask (buy side) OHLC."""
    n = bo.shape[0]
    equity = np.empty(n)
    position = np.zeros(n)
    tr = np.zeros((n, TRADE_COLS))
    eq = INITIAL_EQUITY
    in_pos = False
    side = 0.0
    size = 0.0
    ent_fill = 1.0
    eq_before = 1.0
    eq_base = 1.0
    cur = 0.0
    ent_i = 0
    mae = 0.0
    mfe = 0.0
    blocked = False
    bval = 0.0
    k = 0
    for i in range(n):
        desired = target[i - 1] if i > 0 else 0.0
        if blocked and desired != bval:
            blocked = False
        if blocked:
            desired = 0.0
        if in_pos and desired != cur:
            ext = bo[i] * (1.0 - slip) if side > 0.0 else ao[i] * (1.0 + slip)
            eq = _close_trade(tr, k, ent_i, i, side, size, ent_fill, ext,
                              eq_before, eq_base, comm, mae, mfe, SIGNAL)
            k += 1
            in_pos = False
        if (not in_pos) and desired != 0.0 and eq > 0.0:
            side = 1.0 if desired > 0.0 else -1.0
            size = abs(desired)
            ent_fill = ao[i] * (1.0 + slip) if side > 0.0 else bo[i] * (1.0 - slip)
            eq_before = eq
            eq_base = eq * (1.0 - size * comm)
            cur = desired
            ent_i = i
            mae = 0.0
            mfe = 0.0
            in_pos = True
        if not in_pos:
            equity[i] = eq
            continue
        if side > 0.0:
            adverse, favor, mark = bl[i], bh[i], bc[i]
        else:
            adverse, favor, mark = ah[i], al[i], ac[i]
        mae = min(mae, side * (adverse / ent_fill - 1.0))
        mfe = max(mfe, side * (favor / ent_fill - 1.0))
        hit = -1
        ext = 0.0
        if side > 0.0:
            stop_lvl = ent_fill * (1.0 - sl)
            tp_lvl = ent_fill * (1.0 + tp)
            if sl > NO_LEVEL and bl[i] <= stop_lvl:
                hit = STOP
                ext = min(stop_lvl, bo[i]) * (1.0 - slip)
            elif tp > NO_LEVEL and bh[i] >= tp_lvl:
                hit = TAKE_PROFIT
                ext = tp_lvl * (1.0 - slip)
        else:
            stop_lvl = ent_fill * (1.0 + sl)
            tp_lvl = ent_fill * (1.0 - tp)
            if sl > NO_LEVEL and ah[i] >= stop_lvl:
                hit = STOP
                ext = max(stop_lvl, ao[i]) * (1.0 + slip)
            elif tp > NO_LEVEL and al[i] <= tp_lvl:
                hit = TAKE_PROFIT
                ext = tp_lvl * (1.0 + slip)
        position[i] = side * size
        if hit >= 0:
            eq = _close_trade(tr, k, ent_i, i, side, size, ent_fill, ext,
                              eq_before, eq_base, comm, mae, mfe, hit)
            k += 1
            in_pos = False
            blocked = True
            bval = cur
            equity[i] = eq
            continue
        value = eq_base * (1.0 + side * size * (mark / ent_fill - 1.0))
        equity[i] = value if value > 0.0 else 0.0
        if i == n - 1:
            ext = bc[i] * (1.0 - slip) if side > 0.0 else ac[i] * (1.0 + slip)
            eq = _close_trade(tr, k, ent_i, i, side, size, ent_fill, ext,
                              eq_before, eq_base, comm, mae, mfe, END)
            k += 1
            in_pos = False
            equity[i] = eq
    return equity, position, tr[:k]


def _check_asset(asset: str, allow_unadjusted: bool) -> None:
    """Refuse split/roll-risk assets unless explicitly allowed."""
    info = get_asset(asset)
    flags = [name for name, on in (("split_risk", info.split_risk), ("roll_risk", info.roll_risk)) if on]
    if flags and not allow_unadjusted:
        raise ValueError(
            f"{asset} is flagged {flags} in assets.toml (prices may be unadjusted); "
            "pass allow_unadjusted=True to run anyway"
        )


def _floats(bars: pl.DataFrame, col: str) -> np.ndarray:
    if col not in bars.columns:
        raise ValueError(f"bars are missing required column {col!r}")
    arr = bars[col].cast(pl.Float64).to_numpy().astype(np.float64)
    if not np.isfinite(arr).all():
        raise ValueError(f"Column {col!r} has missing or non-finite values")
    return arr


def _price_arrays(bars: pl.DataFrame) -> list[np.ndarray]:
    """[bid o,h,l,c] + [ask o,h,l,c]; plain OHLC bars use the same series for both sides."""
    if "bid_open" in bars.columns and "ask_open" in bars.columns:
        bid_prefix, ask_prefix = "bid_", "ask_"
    elif "open" in bars.columns:
        bid_prefix = ask_prefix = ""
    else:
        raise ValueError("bars need open/high/low/close or bid_*/ask_* columns")
    return [_floats(bars, f"{p}{f}") for p in (bid_prefix, ask_prefix) for f in PRICE_FIELDS]


def _build_result(bars: pl.DataFrame, equity: np.ndarray, position: np.ndarray, tr: np.ndarray) -> BacktestResult:
    ts = bars["ts"]
    ent = tr[:, 0].astype(np.int64)
    ext = tr[:, 1].astype(np.int64)
    trades = pl.DataFrame([
        ts.gather(pl.Series(ent)).alias("entry_time"),
        ts.gather(pl.Series(ext)).alias("exit_time"),
        pl.Series("side", tr[:, 2].astype(np.int64)),
        pl.Series("size", tr[:, 3]),
        pl.Series("entry_px", tr[:, 4]),
        pl.Series("exit_px", tr[:, 5]),
        pl.Series("pnl", tr[:, 6]),
        pl.Series("ret", tr[:, 7]),
        pl.Series("bars_held", ext - ent),
        pl.Series("mae", tr[:, 8]),
        pl.Series("mfe", tr[:, 9]),
        pl.Series("exit_reason", [REASONS[int(r)] for r in tr[:, 10]], dtype=pl.String),
    ])
    curve = pl.DataFrame({"ts": ts, "equity": equity, "position": position})
    return BacktestResult(trades=trades, equity=curve)


def run_backtest(
    bars: pl.DataFrame,
    target: Sequence[float] | np.ndarray | pl.Series,
    costs: Costs,
    asset: str,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    leverage: float = 1.0,
    allow_unadjusted: bool = False,
) -> BacktestResult:
    """Backtest `target` (one value per bar, in [-1, 1]) on `bars`.

    stop_loss / take_profit are fractions of the entry fill (0.02 = 2%).
    """
    _check_asset(asset, allow_unadjusted)
    if bars.height < 2:
        raise ValueError("Need at least 2 bars")
    if "ts" not in bars.columns or not bars["ts"].is_sorted():
        raise ValueError("bars need a sorted 'ts' column")
    tgt = np.asarray(target, dtype=np.float64)
    if tgt.shape != (bars.height,):
        raise ValueError(f"target must have one value per bar ({bars.height}), got shape {tgt.shape}")
    if not np.isfinite(tgt).all():
        raise ValueError("target contains NaN or inf")
    if np.abs(tgt).max() > 1.0:
        raise ValueError("target values must be within [-1, 1]; use leverage= to scale")
    if leverage <= 0:
        raise ValueError("leverage must be > 0")
    if stop_loss is not None and not 0.0 < stop_loss < 1.0:
        raise ValueError("stop_loss must be a fraction in (0, 1)")
    if take_profit is not None and take_profit <= 0.0:
        raise ValueError("take_profit must be > 0")
    equity, position, tr = _simulate(
        *_price_arrays(bars),
        tgt * leverage,
        costs.commission_bps / BPS,
        costs.slippage_bps / BPS,
        NO_LEVEL if stop_loss is None else float(stop_loss),
        NO_LEVEL if take_profit is None else float(take_profit),
    )
    return _build_result(bars, equity, position, tr)
