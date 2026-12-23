# qlab: project-based quant research workspace

Paste this whole file into a new Claude chat as context. Workspace root = the folder that holds `pyproject.toml`
(`ql.sh` and every tool find it themselves). Install in one line, see section 9. A plain-language guide is in `GUIDE.md`.

## 1. Purpose
Test trading ideas honestly on 1-minute bid/ask data (48 curated assets, 2003-2026; about 1,500 more markets can be added) with the least code
and the strongest protection against fooling yourself (look-ahead, ignored costs, overfitting).
Each idea is a PROJECT: a folder in `projects/` that holds its own scripts, results and notes.

## 2. Folder map

    <workspace>/
      README.md, GUIDE.md   this file, and the guide for non-programmers
      install.sh            one-command installer and updater
      Start QuantLab.bat / .command   open the manager (double-click)
      pyproject.toml, uv.lock   dependencies (uv project, Python 3.12 managed by uv; commit uv.lock)
      ql.sh                 helper: new | sync | test | check | run | manager | update | backup | data
      configs/assets.toml   CURATED per-asset facts (48): class, session, start, tick, spread note, split_risk, roll_risk
      configs/watchlist.toml, catalog.toml, source.toml   default markets, friendly names, download source
      data/parquet/<CLASS>/<NAME>.parquet   1-minute bars (never modify by hand)
      data/manifest.json, assets.generated.toml, cache/, import/   data hub bookkeeping (machine-local, git-ignored)
      reports/              check_data output (csv + html), outside data/
      src/qlab/             the library (section 6), datahub/ (section 10), manager/ (section 11), backup.py
      tests/, tests/shell/  pytest tests and shell tests (fake tools, no network)
      tools/                os.sh, convert_to_parquet.py, vscode_check.py, crosscheck_vbt.py
      templates/project/    copy source for new projects
      projects/<name>/      one research project each; projects/ is its OWN git repo (section 12)
      projects/_user/       settings that follow you to a new computer: watchlist.toml, catalog.toml, settings.toml
      .ql_local.toml        machine-local settings: data_dir, port, concurrency, source_repo (git-ignored)

## 3. Data
- Schema: `ts_utc` (UTC), `ts_ny` (same instant, America/New_York), `session_date` (trading day, rolls at 17:00 NY;
  Sunday 17:00 NY belongs to Monday), `bid_`/`ask_` + `open|high|low|close|volume` (Float64).
- Sorted, unique timestamps. Bid or ask may be null (under 0.2% per asset). A few rows have bid_close > ask_close (crossed).
- Volume is a vendor unit, NOT real volume; never compare it across assets.
- CFD quotes. Stocks are UNADJUSTED for splits (check_data detects them). Futures-based CFDs
  (BRENT, NATGAS, USOIL, COPPER, BUND, USTBOND, VIX) may have fake gaps at contract rolls.
- Stocks and ETFs contain only the regular session 09:30-15:59 NY. Forex etc. run about Sun 17:00 to Fri 17:00 NY, crypto 24/7.
- Any market other than the 48 curated ones gets a generated entry in `data/assets.generated.toml` (class from its category,
  session "regular" only for US stocks, ETFs and funds, split_risk for stocks, ETFs and funds, roll_risk for energy, bonds,
  agriculture and non-spot metals, tick estimated from the data). A curated entry always wins.
- Histories differ hugely. Any multi-asset analysis uses the common window (`common_window`, warns when short).

### Known data issues (check_data run 2026-12-21; rerun `bash ql.sh check` after data updates)
- Crossed rows: AUDUSD 2475, BTCUSD 424, JP225 71, US500 40, US100 14, USOIL 9, BRENT 5, UK100 4. Dropped by default (`on_bad="drop"`).
- Splits detected in AAPL (1), AMZN (1), GOOGL (1), NVDA (2), TSLA (1; the detector may miss one). META, MSFT: none found.
- Real holes in the data (no bars for many days): CADJPY 235 days, JP225 136, US500/US100/UK100 118,
  BRENT 98, USOIL 90, EURAUD 55, USTBOND 15. Avoid or inspect these windows.
- "jumps" in check_data = daily moves above 10 robust sigmas. Mostly real events (e.g. EURCHF Jan 2015, Covid). Informational only.
- Weekday 7 (Sunday) shows up with few rows in weekday profiles: holiday sessions. Ignore or filter.

### Asset table (from configs/assets.toml)
| asset | class | session | data start | spread | split_risk | roll_risk |
|---|---|---|---|---|---|---|
| EURUSD | FOREX | fx | 2003-05 | tight | False | False |
| GBPUSD | FOREX | fx | 2003-05 | tight | False | False |
| USDCHF | FOREX | fx | 2003-05 | tight | False | False |
| USDJPY | FOREX | fx | 2003-05 | tight | False | False |
| AUDUSD | FOREX | fx | 2003-08 | tight | False | False |
| EURCHF | FOREX | fx | 2003-08 | medium | False | False |
| EURGBP | FOREX | fx | 2003-08 | medium | False | False |
| EURJPY | FOREX | fx | 2003-08 | medium | False | False |
| GBPJPY | FOREX | fx | 2003-08 | medium | False | False |
| NZDUSD | FOREX | fx | 2003-08 | medium | False | False |
| USDCAD | FOREX | fx | 2003-08 | tight | False | False |
| AUDJPY | FOREX | fx | 2003-11 | medium | False | False |
| CADJPY | FOREX | fx | 2004-10 | medium | False | False |
| EURAUD | FOREX | fx | 2005-10 | medium | False | False |
| XAUUSD | METALS | fx | 2003-05 | medium | False | False |
| XAGUSD | METALS | fx | 2003-05 | wide | False | False |
| COPPER | METALS | fx | 2012-03 | wide | False | True |
| US500 | INDICES | fx | 2011-09 | medium | False | False |
| US100 | INDICES | fx | 2011-09 | medium | False | False |
| UK100 | INDICES | fx | 2011-09 | medium | False | False |
| JP225 | INDICES | fx | 2011-09 | medium | False | False |
| HK50 | INDICES | fx | 2013-06 | wide | False | False |
| GER40 | INDICES | fx | 2013-09 | medium | False | False |
| US30 | INDICES | fx | 2013-09 | medium | False | False |
| AUS200 | INDICES | fx | 2014-06 | wide | False | False |
| EU50 | INDICES | fx | 2014-06 | medium | False | False |
| DXY | INDICES | fx | 2017-12 | medium | False | False |
| US2000 | INDICES | fx | 2019-03 | wide | False | False |
| VIX | INDICES | fx | 2022-10 | wide | False | True |
| BRENT | ENERGY | fx | 2010-12 | medium | False | True |
| USOIL | ENERGY | fx | 2011-09 | medium | False | True |
| NATGAS | ENERGY | fx | 2012-09 | wide | False | True |
| BUND | BONDS | fx | 2018-05 | medium | False | True |
| USTBOND | BONDS | fx | 2019-01 | medium | False | True |
| BTCUSD | CRYPTO | fx | 2017-05 | wide | False | False |
| ETHUSD | CRYPTO | fx | 2017-12 | wide | False | False |
| SPY | ETF | regular | 2017-02 | tight | False | False |
| QQQ | ETF | regular | 2017-01 | tight | False | False |
| TLT | ETF | regular | 2017-01 | tight | False | False |
| GLD | ETF | regular | 2017-01 | tight | False | False |
| EEM | ETF | regular | 2017-01 | tight | False | False |
| AAPL | STOCKS | regular | 2017-01 | tight | True | False |
| MSFT | STOCKS | regular | 2017-01 | tight | True | False |
| NVDA | STOCKS | regular | 2017-01 | tight | True | False |
| AMZN | STOCKS | regular | 2017-01 | tight | True | False |
| GOOGL | STOCKS | regular | 2017-01 | tight | True | False |
| META | STOCKS | regular | 2017-01 | tight | True | False |
| TSLA | STOCKS | regular | 2017-01 | tight | True | False |

## 4. Conventions
- UTC is canonical; New York time is for display and for session logic.
- Bar timestamp `ts` = first 1-minute row of the bar. First and last bars of a window are dropped (may be incomplete).
- Intraday bar id = (session_date, floor(minutes since session open / N)), minutes from NY WALL-CLOCK time (DST-proof).
  Session open 17:00 NY for session "fx", 09:30 for "regular". Daily = session_date. Weekly = Monday of the ISO week of session_date.
- Price modes: `mid` = average of bid and ask fields, `bid`, `ask`, `both` (columns `bid_*` and `ask_*`).
- NO LOOK-AHEAD: a signal known at the close of bar t is filled at the OPEN of bar t+1 (tested).
- Real costs: with price="both", buys fill at ask and sells at bid. Plus `Costs(commission_bps, slippage_bps)` per side. No defaults.
- Equity starts at 1.0. Any change of target closes the trade and opens a new one (costs paid twice).
- Stop-loss / take-profit are fractions of the entry fill, checked intrabar; stop wins when both hit in one bar; gap through a stop fills at the open.
- After a stop or take-profit exit the engine stays flat until the target changes.

## 5. Start a project
    bash ql.sh new my_idea          # copies projects/_template to projects/my_idea (never overwrites; no spaces in names)
    bash ql.sh run projects/my_idea/02_backtest.py
Or open the .py files in VS Code and run the `# %%` cells. `Project()` finds the folder under `projects/` that contains the running script.
Scripts: `01_explore.py` (look at data), `02_backtest.py` (one strategy, costs, buy-and-hold), `03_robustness.py` (sweep, trim, Monte Carlo,
permutation, costs x0..x3, out-of-sample, yearly). Write conclusions in `notes.md`.

## 6. API cheat-sheet (all in package `qlab`)
Data (`qlab.data`):

    from qlab.data import load, common_window, aligned_closes
    bars = load("EURUSD", "2015-01-01", "2020-12-31", tf="1d", price="both")   # tf: 1min 5min 15min 30min 1h 4h 1d 1w
    # columns: ts, session_date, open/high/low/close/volume   (price mid|bid|ask)
    #      or: ts, session_date, bid_*/ask_* OHLCV            (price both)
    w = common_window(["EURUSD", "GBPUSD"])          # Window(start, end, days), warns when < 365 days
    wide = aligned_closes(["EURUSD", "GBPUSD"], "2020-01-01", "2020-12-31")   # session_date + one close column per asset

Engine and stats:

    from qlab.engine import Costs, run_backtest
    res = run_backtest(bars, target, Costs(commission_bps=0.0, slippage_bps=0.5), "EURUSD",
                       stop_loss=0.02, take_profit=0.04, leverage=1.0, allow_unadjusted=False)
    res.trades   # entry_time exit_time side size entry_px exit_px pnl ret bars_held mae mfe exit_reason
    res.equity   # ts equity position
    from qlab.stats import compute_stats, periods_per_year
    stats = compute_stats(res.equity, res.trades)   # cagr, volatility, sharpe, sortino, max_drawdown(+bars/days), calmar, exposure, turnover_per_year, win_rate, profit_factor, expectancy, avg_win, avg_loss, trade_count

`target` = one value per bar in [-1, 1] (position wanted after that bar's close). Assets flagged split_risk or roll_risk are refused unless `allow_unadjusted=True`.
Undefined ratios are `None`, never invented numbers.

Robustness (`qlab.robust`, `qlab.sweep`):

    from qlab.robust import trim_trades, trim_summary, monte_carlo, permutation_test, open_to_open_returns, scale_spread, cost_sensitivity, period_breakdown
    from qlab.sweep import grid_size, param_sweep, stability_summary, oos_split, walk_forward
    trim_summary(res.trades, 0.05)                       # all / no_best / no_worst / no_both
    monte_carlo(res.trades["ret"], 1000, seed=1, mode="bootstrap").summary()   # mode: bootstrap | reshuffle
    permutation_test(res.equity["position"].to_numpy(), open_to_open_returns(bars), 500, seed=1)["p_value"]
    cost_sensitivity(lambda m: stats_for_cost_multiplier(m))   # multipliers 0,1,2,3 (use scale_spread + slippage*m inside)
    sweep = param_sweep(lambda fast, slow: sharpe_of(fast, slow), {"fast": [10, 20], "slow": [50, 100]})
    stability_summary(sweep)                             # plateau or spike? (neighbour_ratio)
    ins, oos = oos_split(bars, "2017-01-01")
    period_breakdown(res.equity, res.trades, "year")     # or quarter, month
    from qlab.deflated import deflated_sharpe, equity_returns, trial_sr_variance
    deflated_sharpe(equity_returns(res.equity), p.trial_count(), trial_sr_variance(sweep_sharpes, ppy))
    # dsr = probability the true Sharpe beats pure luck after all trials; near 1 good, below 0.5 probably luck

Notes: reshuffle keeps the final return identical (product is order-independent), it only changes drawdown; use bootstrap for the spread of final results.
`walk_forward` test windows start fresh (no indicator warm-up from the train window).
A constant position (buy-and-hold) gives permutation p-value 1.0 by construction.

Explore and plots:

    from qlab.explore import seasonal_average, average_path_since_start, return_profile, distribution_stats, correlation_matrix, rolling_correlation, rolling_volatility, drawdown_table
    from qlab.plots import equity_drawdown, trade_distribution, param_heatmap, seasonality_chart, candlestick_trades, correlation_heatmap
    fig = equity_drawdown(res.equity); run.save_chart(fig, "equity")   # every plot returns a plotly Figure

Project and results:

    from qlab.project import Project
    p = Project()
    run = p.run("backtest", params_dict, assets=["EURUSD"], n_trials=1)   # n_trials = parameter sets tried (grid size for a sweep, 0 for exploration)
    run.save_trades(df); run.save_equity(df); run.save_stats(dict); run.save_json("name", obj); run.save_chart(fig, "name")

## 7. How results are saved
Only inside the project: `projects/<name>/results/<YYYYmmdd_HHMMSS>_<run_name>/` with `params.json`, `meta.json`
(data fingerprint = size + mtime of the parquet files, qlab and package versions, git commit, conventions), plus whatever you save
(`trades.parquet`, `equity.parquet`, `stats.json`, `*.html`). `results/runs_index.csv` has one line per run; the sum of `n_trials` is the
trial counter: the more variants you try, the more likely a good-looking result is luck. Projects never write outside their folder and never touch `data/`.

## 8. Commands
    bash ql.sh new <name>       # new project from templates/project (never overwrites)
    bash ql.sh run projects/<name>/<script>.py   # run, then back up quietly
    bash ql.sh test             # pytest and the shell tests
    bash ql.sh check [names]    # validate installed data, writes reports/data_check.csv, data_events.csv, data_check.html (a few minutes)
    bash ql.sh sync             # uv sync
    bash ql.sh manager          # the web manager (section 11)
    bash ql.sh data <command>   # the data hub (section 10)
    bash ql.sh update           # git pull --ff-only, uv sync, update installed data
    bash ql.sh backup           # back up projects/ (section 12)
`check_data` statuses: FAIL (missing file, wrong start month, over 0.5% null or crossed rows, a data file without any config entry), WARN (unexpected
split-like move, gap over 14 days), PASS. Without names it checks every installed market; configured but not installed markets are listed as
"not installed". A market installed with `--from-year N` is expected to start in January of N.

## 9. Install on any computer
    curl -fsSL https://raw.githubusercontent.com/leokartar/quantlab/main/install.sh | bash
    curl -fsSL .../install.sh | bash -s -- --markets EURUSD,SPY --from-year 2023     # options after "--"

Windows (Git Bash or MSYS2), macOS, Linux (Debian, Fedora, Arch). It checks or installs git, curl, uv (astral.sh), Python 3.12 (uv-managed),
GitHub CLI and signs in, VS Code with its `code` command and 4 extensions (never fatal if VS Code cannot be installed), clones the template into
the current folder (if empty, else `./quantlab`), runs `uv sync` and a self-test, writes `.vscode/settings.json` for this OS, restores
`projects/` from your private backup, downloads the data and backs up again. Running it again updates (`git pull --ff-only`).

| Flag | Meaning |
|---|---|
| `--dir PATH` | install here |
| `--all` | download every market with data (large) |
| `--markets A,B,C` | only these names or keys |
| `--from-year N` | download only years from N |
| `--no-data` | skip the data download |
| `--keep-raw` | keep the downloaded CSV files in `data/cache/` |
| `--no-vscode` | do not install or open VS Code |
| `--no-gh` | no GitHub CLI, sign-in or backup |
| `--yes` | do not ask questions |

Security: official sources only (astral.sh, winget, brew, the GitHub and Microsoft package repositories); no eval; administrator rights only when a
system package is needed and always announced first. Data comes from the public GitHub repository `leokartar/dukascopy-data` (Dukascopy history),
not from this repository; check its terms for your use.

## 10. Data hub (`python -m qlab.datahub`, or `bash ql.sh data ...`)
Standard library and polars only. The source is configured in `configs/source.toml` (`source_repo` in `.ql_local.toml` overrides the repository).

    list [text]              markets of the source with data; * = installed
    status                   installed markets (also files the hub did not make)
    sync [--profile watchlist|all|forex|crypto] [--markets A,B] [--from-year N] [--keep-raw] [--rebuild]
    add NAME_OR_KEY...       install markets          update   refresh what the hub installed
    remove NAME... --yes     delete installed markets
    convert PATH             convert Dukascopy-style CSV files (<KEY>_<year>_<bid|ask>.csv[.gz])

- Index: `releases/download/meta/index.json` lists the years that exist per market with the file sizes of the bid and ask files (bytes, not rows)
  and a last-update date. A year is downloaded again only when its entry changed. Downloads run in parallel, resume (`.part`), retry with
  backoff, and are checked as gzip. `data/cache/<KEY>/` is deleted after the market is converted and verified (unless `--keep-raw`).
- Output is `data/parquet/<CLASS>/<NAME>.parquet` in the schema of section 3. Conversion keeps fixed float types, full outer join of bid and ask,
  sorted unique timestamps, zstd, atomic write, read-back verification. An update replaces only the changed years inside the existing file.
- Names: `configs/catalog.toml` gives friendly names (for example `USA30IDXUSD` becomes `US30`); every other KEY is its own name.
  Curated names are fixed. Your renames live in `projects/_user/catalog.toml`. Profiles: watchlist (`projects/_user/watchlist.toml` if present,
  else `configs/watchlist.toml`), all, forex, crypto, custom (`--markets`).
- Size and disk: before a job it prints download size, final size (about 2.3 times the compressed bid file) and free disk; it refuses when it does not fit.
- A file that already exists and was not made by the hub is kept; `--rebuild` replaces it.
- `data/manifest.json` records per market: name, class, years with their update dates, from_year, rows, parquet size, built_at, index date and
  source repository. `meta.json` of every run records the same for the assets it used.

## 11. Manager (`bash ql.sh manager`)
A local web app: standard library `ThreadingHTTPServer` on 127.0.0.1 only, a random port and a random token that every request must carry, host header
checked, no external resources, no shell strings, only paths inside the workspace (own CSV files are read from `data/import/` only).
- Markets: search, categories, sort, hide markets without data, status, presets, size and free disk before starting.
- Queue: progress, speed, ETA, pause, resume, cancel, retry, log.
- Installed data: rows, dates, size, check, rebuild, rename (not curated names), delete.
- Convert: a folder of Dukascopy-style files or one generic OHLCV CSV with a column mapping. A single price gives bid equal to ask (zero spread).
- Projects and backup: create, open folder, open in VS Code, Back up now. Settings: source repository, parallel downloads, first year, keep raw,
  auto-backup, port, data folder, watchlist. Settings save to `.ql_local.toml` and `projects/_user/settings.toml`.

## 12. Backup of projects and a new computer
`projects/` is its own git repository, pushed to the PRIVATE GitHub repository `quantlab-projects` of your account (created if missing; a public
one is refused). The template repository ignores `projects/`.
- `bash ql.sh backup` commits everything, merges with GitHub and pushes. It never deletes anything on either side: deleted files are not
  recorded, and if both sides changed a file the local file stays and the other version is saved as `<name>.conflict-<computer>-<time>`.
  Files over 50 MB are skipped with a warning; charts (`results/**/*.html`) are not saved. Excludes live in `projects/.git/info/exclude`.
- Auto-backup (setting `auto_backup`, default on) runs after `ql.sh new` and after each `ql.sh run`. It is quiet, never changes the result of the
  command, and is skipped silently when offline. The VS Code task "Backup" covers scripts started from VS Code.
- New computer: run the installer and sign in to the same account. `projects/` (with `_user/`) comes back before the data download, so your
  watchlist and name changes apply.

## 13. Safety rules and WHY
- Raw data immutable: results must be reproducible.
- No look-ahead: a backtest that peeks into the future always looks great and never works live (tested: changing future prices never changes past equity).
- Real costs: spread, commission and slippage kill most small edges; test x0..x3 costs.
- Resampling tested against hand-computed values incl. DST days and the Sunday/Monday rule.
- Split and roll flags: unadjusted prices create fake jumps that a strategy can "profit" from.
- Metadata in every run: you can always tell which code, data and settings produced a number.
- Sanity benchmarks: buy-and-hold equals the price ratio; random strategy loses about the costs; shuffled data should kill the edge (permutation test).
- Overfitting guard: trial counter, out-of-sample split, parameter plateau (stability_summary), trimmed trades, Monte Carlo.

## 14. Troubleshooting
- Installer, data and backup problems have a table in `GUIDE.md`. `bash ql.sh data sync` continues an interrupted download.
- `bash ql.sh backup` says the repository is public: make `quantlab-projects` private on GitHub, then run it again.
- A manual `--from-year` install fails old checks? `check` expects the later start; if you copied files in by hand, install through the hub or `--rebuild`.
- Windows: `Start QuantLab.bat` uses the bash that the installer recorded in `.ql_bash.cmd`; plain `bash` there may be WSL.
- `UnicodeEncodeError ... cp1252` when output is piped or redirected: run scripts with `bash ql.sh run ...` (it sets PYTHONUTF8=1), or `export PYTHONUTF8=1` first.
- Windows tzdata: `tzdata` is a dependency. `ZoneInfoNotFoundError` means the venv is broken: `bash ql.sh sync`.
- MSYS2 paths: pass only RELATIVE paths to uv/python (a leading "/" is rewritten by MSYS2).
- uv not found: use `UV=$(command -v uv || echo "$(cygpath "$USERPROFILE")/.local/bin/uv.exe")` and `"$UV" run ...`; ql.sh does this itself.
- Always run python through `uv run` from the workspace root. Hardlink warning from uv is harmless (`export UV_LINK_MODE=copy` hides it).
- Polars API versions: installed polars is 2.x. If a method is missing, paste the full error with `uv pip list | grep polars` into the chat.
- First run is slow (numba compiles the engine once per session). Loading many years of 1-minute data takes memory: use `tf="1d"` or short windows.
- `Project()` says "Cannot detect a project": run a script that lives in `projects/<name>/`, or call `Project("projects/<name>")`.
- Optional cross-check with vectorbt (not installed, not part of core): `uv pip install vectorbt`; later use `uv sync --inexact` so it is not removed. Ignore if it fails.

## 15. Template message for a new idea-test chat
    I use my quant workspace qlab (README below). Test this idea honestly:
    IDEA: <one or two sentences>
    ASSET(S) / TIMEFRAME / PERIOD: <...>
    Give me ONE Git Bash command block that creates the project via `bash ql.sh new <name>`, writes the strategy into
    projects/<name>/02_backtest.py and 03_robustness.py using the qlab API, and runs them. Explain in Banglish, code and comments in English.
    Be economical, no long explanations. If a command fails I will paste the error.
    README: <paste README.md here>

## 16. Not implemented
Walk-forward plot; multi-asset portfolio engine (one asset per backtest).

Optional engine cross-check against vectorbt (never imported by core code): `uv run --with vectorbt python tools/crosscheck_vbt.py` (temporary environment, prints PASS/FAIL; ignore if vectorbt does not install).

## 17. Changelog
- 0.1.0 (2026-12-21): stages 1-7: skeleton, assets config, data and resampling, project and results system, engine and stats,
  robustness, exploration, plots, check_data, templates, README.
- 2026-12-21: added qlab.deflated (probabilistic and deflated Sharpe), tools/crosscheck_vbt.py, deflated-Sharpe cell in template 03, README typo fixes.
- 2026-12-23: data hub (download, convert, manifest, generated assets), local web manager, one-command installer, private backup of projects/,
  data folder setting, check_data for partial installs, GUIDE.md.
