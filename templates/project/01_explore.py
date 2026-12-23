# %% [markdown]
# # 01 Explore
# Look at the data before testing anything. Edit the constants, run cell by cell.

# %%
import polars as pl

from qlab.data import load
from qlab.explore import distribution_stats, return_profile, seasonal_average
from qlab.plots import seasonality_chart
from qlab.project import Project

ASSET = "EURUSD"
START, END = "2010-01-01", "2020-12-31"
SEASON_FROM, SEASON_TO = "03-01", "05-31"

p = Project()
run = p.run("explore", {"asset": ASSET, "start": START, "end": END}, assets=[ASSET], n_trials=0)

# %% Daily return distribution
daily = load(ASSET, START, END, tf="1d")
rets = daily.select((pl.col("close") / pl.col("close").shift(1) - 1.0).alias("ret")).drop_nulls()["ret"]
stats = distribution_stats(rets.to_numpy())
run.save_stats(stats)
print(stats)

# %% Return by weekday (1 = Monday)
print(return_profile(ASSET, "weekday", START, END))

# %% Seasonality: average path of a calendar window across years
paths = seasonal_average(ASSET, SEASON_FROM, SEASON_TO, list(range(2010, 2021)))
fig = seasonality_chart(paths, f"{ASSET} {SEASON_FROM} to {SEASON_TO}")
run.save_chart(fig, "seasonality")
fig
