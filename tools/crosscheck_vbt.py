"""Cross-check the qlab engine against vectorbt on one long/flat SMA strategy (zero costs).

Run: uv run --with vectorbt python tools/crosscheck_vbt.py
vectorbt is NOT a qlab dependency; it lives only in a temporary environment. Ignore if it will not install.
"""
import sys

import pandas as pd
import polars as pl
import vectorbt as vbt

from qlab.data import load
from qlab.engine import Costs, run_backtest

ASSET = "EURUSD"
START, END = "2015-01-01", "2020-12-31"
FAST, SLOW = 20, 50
TOLERANCE = 1e-6

bars = load(ASSET, START, END, tf="1d", price="mid")
close = pl.col("close")
signal = bars.select(
    (close.rolling_mean(FAST) > close.rolling_mean(SLOW)).fill_null(False).cast(pl.Float64).alias("t")
)["t"].to_numpy().copy()
signal[-2:] = 0.0  # flat at the end: both engines finish with realised equity

ours = run_backtest(bars, signal, Costs(commission_bps=0.0, slippage_bps=0.0), ASSET)
final_ours = float(ours.equity["equity"][-1])

desired = pd.Series(
    [0.0, *signal[:-1]], index=pd.DatetimeIndex(bars["ts"].dt.replace_time_zone(None).to_list())
)  # target held during bar i = signal of bar i-1
opens = pd.Series(bars["open"].to_numpy(), index=desired.index)  # orders execute at the bar open
pf = vbt.Portfolio.from_orders(opens, size=desired, size_type="targetpercent", init_cash=1.0, fees=0.0, freq="1D")
final_vbt = float(pf.value().iloc[-1])

diff = abs(final_ours - final_vbt) / abs(final_ours)
print(f"qlab final equity {final_ours:.8f} | vectorbt {final_vbt:.8f} | relative diff {diff:.2e}")
print(f"trades: qlab {ours.trades.height} | vectorbt {int(pf.trades.count())} (info only)")
if diff < TOLERANCE:
    print("PASS: engine matches vectorbt")
else:
    print("FAIL: engine and vectorbt differ")
    sys.exit(1)
