# Project

Created with `bash ql.sh new <name>`. Everything this project produces stays in `results/`.

1. `01_explore.py`: look at the data (distribution, weekday profile, seasonality).
2. `02_backtest.py`: one strategy, real bid/ask costs, buy-and-hold benchmark.
3. `03_robustness.py`: sweep, trimmed trades, Monte Carlo, permutation test, costs x0..x3, out-of-sample.
4. Write conclusions in `notes.md`.

Run: `bash ql.sh run projects/<name>/01_explore.py`, or open the file in VS Code and run the `# %%` cells.
`results/runs_index.csv` counts how many parameter sets you tried (more trials = more overfitting risk).
