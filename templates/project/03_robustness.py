# %% [markdown]
# # 03 Robustness
# Is the edge real? Parameter sweep, trimmed trades, Monte Carlo, permutation test,
# cost sensitivity, out-of-sample split, yearly breakdown. n_trials = grid size (multiple-testing counter).

# %%
import polars as pl

from qlab.data import load
from qlab.engine import Costs, run_backtest
from qlab.plots import param_heatmap
from qlab.project import Project
from qlab.robust import (cost_sensitivity, monte_carlo, open_to_open_returns, period_breakdown,
                         permutation_test, scale_spread, trim_summary)
from qlab.stats import compute_stats
from qlab.sweep import grid_size, oos_split, param_sweep, stability_summary

ASSET = "EURUSD"
START, END = "2010-01-01", "2020-12-31"
SPLIT_DATE = "2017-01-01"
FAST, SLOW = 20, 50
GRID = {"fast": [10, 20, 30], "slow": [50, 100, 150]}
SLIPPAGE_BPS = 0.5
TRIM_PCT, N_SIMS, N_PERM, SEED = 0.05, 1000, 500, 1


def sma_target(frame: pl.DataFrame, fast: int, slow: int) -> pl.Series:
    """Same rule as 02_backtest.py (keep the two in sync)."""
    mid = (pl.col("bid_close") + pl.col("ask_close")) / 2
    long_signal = mid.rolling_mean(fast) > mid.rolling_mean(slow)
    return frame.select((long_signal.cast(pl.Float64) * 2 - 1).fill_null(0.0).alias("t"))["t"]


def backtest(frame: pl.DataFrame, fast: int, slow: int, mult: float = 1.0):
    """Backtest with spread and slippage multiplied by `mult`."""
    costs = Costs(commission_bps=0.0, slippage_bps=SLIPPAGE_BPS * mult)
    return run_backtest(scale_spread(frame, mult), sma_target(frame, fast, slow), costs, ASSET)


def stats_of(res) -> dict:
    return compute_stats(res.equity, res.trades)


p = Project()
params = {"asset": ASSET, "start": START, "end": END, "split_date": SPLIT_DATE, "grid": GRID, "seed": SEED}
run = p.run("robustness", params, assets=[ASSET], n_trials=grid_size(GRID))
bars = load(ASSET, START, END, tf="1d", price="both")

# %% Parameter sweep: plateau or isolated spike?
sweep = param_sweep(lambda fast, slow: stats_of(backtest(bars, fast, slow))["sharpe"], GRID)
stability = stability_summary(sweep)
print(stability)
run.save_json("sweep", sweep.to_dicts())
run.save_json("stability", stability)
fig = param_heatmap(sweep, "fast", "slow", title="Sharpe by parameters")
run.save_chart(fig, "param_heatmap")
fig

# %% Baseline, trimmed trades, Monte Carlo, permutation test
base = backtest(bars, FAST, SLOW)
trim = trim_summary(base.trades, TRIM_PCT)
print(trim.select("variant", "removed", "total_return", "trade_count"))
boot = monte_carlo(base.trades["ret"], N_SIMS, SEED, "bootstrap").summary()
shuffle = monte_carlo(base.trades["ret"], N_SIMS, SEED, "reshuffle").summary()
print("bootstrap:", boot)
print("reshuffle:", shuffle)
perm = permutation_test(base.equity["position"].to_numpy(), open_to_open_returns(bars), N_PERM, SEED)
print("permutation p-value:", perm["p_value"])

# %% Cost sensitivity, out-of-sample, yearly breakdown
costs_table = cost_sensitivity(lambda m: stats_of(backtest(bars, FAST, SLOW, m)))
print(costs_table.select("multiplier", "total_return", "sharpe"))
in_sample, out_of_sample = oos_split(bars, SPLIT_DATE)
is_stats = stats_of(backtest(in_sample, FAST, SLOW))
oos_stats = stats_of(backtest(out_of_sample, FAST, SLOW))
print("in-sample sharpe:", is_stats["sharpe"], "| out-of-sample sharpe:", oos_stats["sharpe"])
years = period_breakdown(base.equity, base.trades, "year")
print(years)

# %% Save
run.save_trades(base.trades)
run.save_equity(base.equity)
run.save_json("trim", trim.to_dicts())
run.save_json("cost_sensitivity", costs_table.to_dicts())
run.save_json("yearly", years.to_dicts())
run.save_stats({"baseline": stats_of(base), "bootstrap": boot, "reshuffle": shuffle,
                "permutation": perm, "in_sample": is_stats, "out_of_sample": oos_stats})
print("saved to", run.dir, "| total trials so far:", p.trial_count())

# %% Deflated Sharpe: is the Sharpe still significant after ALL variants tried in this project?
from qlab.deflated import deflated_sharpe, equity_returns, trial_sr_variance
from qlab.stats import periods_per_year

ppy = periods_per_year(base.equity["ts"])
sr_var = trial_sr_variance(sweep["metric"].drop_nulls().to_numpy(), ppy)
dsr = deflated_sharpe(equity_returns(base.equity), p.trial_count(), sr_var)
print("deflated sharpe:", dsr, "(dsr near 1 = convincing, below 0.5 = probably luck)")
run.save_json("deflated_sharpe", dsr)
