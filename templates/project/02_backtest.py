# %% [markdown]
# # 02 Backtest
# Example: SMA cross on EURUSD daily, real bid/ask spread. Replace `sma_target` with your idea.
# The signal at the close of bar t is traded at the open of bar t+1.

# %%
import polars as pl

from qlab.data import load
from qlab.engine import Costs, run_backtest
from qlab.plots import equity_drawdown, trade_distribution
from qlab.project import Project
from qlab.stats import compute_stats

ASSET = "EURUSD"
START, END = "2010-01-01", "2020-12-31"
FAST, SLOW = 20, 50
COSTS = Costs(commission_bps=0.0, slippage_bps=0.5)


def sma_target(frame: pl.DataFrame, fast: int, slow: int) -> pl.Series:
    """+1 when the fast SMA is above the slow SMA, else -1 (0 during warm-up)."""
    mid = (pl.col("bid_close") + pl.col("ask_close")) / 2
    long_signal = mid.rolling_mean(fast) > mid.rolling_mean(slow)
    return frame.select((long_signal.cast(pl.Float64) * 2 - 1).fill_null(0.0).alias("t"))["t"]


p = Project()
params = {"asset": ASSET, "start": START, "end": END, "fast": FAST, "slow": SLOW, "costs": COSTS}
run = p.run("backtest", params, assets=[ASSET], n_trials=1)

# %% Run the strategy and the buy-and-hold benchmark
bars = load(ASSET, START, END, tf="1d", price="both")
res = run_backtest(bars, sma_target(bars, FAST, SLOW), COSTS, ASSET)
bench = run_backtest(bars, [1.0] * bars.height, COSTS, ASSET)
stats = compute_stats(res.equity, res.trades)
bench_stats = compute_stats(bench.equity, bench.trades)
for key in ("total_return", "cagr", "sharpe", "max_drawdown", "trade_count", "win_rate", "exposure"):
    print(f"{key:14s} strategy={stats[key]}  buy&hold={bench_stats[key]}")

# %% Save everything inside this project's results folder
run.save_trades(res.trades)
run.save_equity(res.equity)
run.save_stats({"strategy": stats, "buy_and_hold": bench_stats})
run.save_chart(equity_drawdown(res.equity, f"{ASSET} SMA {FAST}/{SLOW}"), "equity_drawdown")
if res.trades.height:
    run.save_chart(trade_distribution(res.trades), "trade_distribution")
print("saved to", run.dir)
