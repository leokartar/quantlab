# QuantLab guide for non-programmers

QuantLab is a workspace for testing trading ideas on real 1-minute market data. You do not need to program to
install it. You only copy and paste a few lines into a terminal.

## 1. What you get
- Market data for the markets you choose (the default list is 48 markets, about 6 GB).
- A small web page, the **manager**, to pick markets, watch downloads, check data and create projects.
- A folder for every idea (a **project**), automatically backed up to your own **private** GitHub repository.

## 2. Install

### Windows
1. Install **Git for Windows** from https://git-scm.com/download/win (keep the default choices).
2. Open **Git Bash** from the Start menu.
3. Paste this line and press Enter:

       curl -fsSL https://raw.githubusercontent.com/leokartar/quantlab/main/install.sh | bash

4. A browser opens once to sign in to GitHub. Windows may ask for permission when VS Code or GitHub CLI are installed.

### macOS
1. Open **Terminal**. If macOS offers to install the developer tools, accept.
2. Paste the same line and press Enter. Homebrew (https://brew.sh) is used for extra programs if you have it.

### Linux (Debian, Ubuntu, Fedora, Arch)
Open a terminal and paste the same line. Your password is asked **before** anything needs administrator rights.

The installer puts QuantLab in the current folder if it is empty, otherwise in a folder called `quantlab`.
It needs about 7 GB of free disk space for the default data. To install only a little data first:

    curl -fsSL https://raw.githubusercontent.com/leokartar/quantlab/main/install.sh | bash -s -- --markets EURUSD,SPY --from-year 2023

## 3. Start
- Windows: double-click **Start QuantLab.bat** in the QuantLab folder.
- macOS: double-click **Start QuantLab.command**.
- Any system, in a terminal inside the folder: `bash ql.sh manager`

Your browser shows the manager. Stop it with `Ctrl+C` in the terminal.

## 4. Everyday use
| I want to | Do this |
|---|---|
| Add or remove markets | Manager, tab Markets: tick markets, press Add or update |
| See download progress | Manager, tab Queue |
| Check that the data is healthy | Manager, tab Installed data, Check all |
| Use my own CSV file | Copy it into the folder `data/import`, then Manager, tab Convert |
| Start a new idea | Manager, tab Projects, Create project (or `bash ql.sh new my_idea`) |
| Run an idea | `bash ql.sh run projects/my_idea/02_backtest.py` |

## 5. Update
Run the install line again, or inside the folder: `bash ql.sh update`. This updates the program and downloads only the
data that changed. Your projects and your settings are not touched.

## 6. Backup
Your folder `projects/` is saved to a **private** GitHub repository called `quantlab-projects` on your own account.
- It happens by itself after `ql.sh new` and after every `ql.sh run`. Turn it off in the manager, tab Settings.
- Manual backup: manager, tab Projects, Back up now, or `bash ql.sh backup`.
- Nothing is ever deleted by the backup. If the same file changed on two computers, both versions are kept; the other one is
  saved as `<name>.conflict-<computer>-<time>`.
- If `quantlab-projects` is public, the backup refuses to upload. Make it private on GitHub first.
- Files over 50 MB are skipped, and charts (`results/**/*.html`) are not saved because a run makes them again.

## 7. New computer
Run the install line on the new computer and sign in to the **same GitHub account**. The installer brings back your
projects and settings (watchlist, name changes) and downloads your market data again.

## 8. Troubleshooting
| What you see | What to do |
|---|---|
| `curl: command not found` or `bash: command not found` | On Windows use **Git Bash**, not PowerShell or Command Prompt |
| `Download failed` while cloning | Sign in: `gh auth login`, then run the install line again |
| The sign-in browser did not open | Run `gh auth login --web` and follow the steps |
| `Not enough disk space` | Free up space, or install fewer markets with `--markets` or `--from-year` |
| Some markets failed | Run `bash ql.sh data sync` again. It continues where it stopped |
| `quantlab-projects is PUBLIC` | On GitHub: repository Settings, Danger Zone, Change visibility, Private |
| VS Code was not installed | Not needed. Get it from https://code.visualstudio.com/download if you want it |
| `Start QuantLab.bat` closes at once | Open Git Bash in the folder and run `bash install.sh` again, then retry |
| The manager page does not open | Copy the address printed in the terminal (it starts with http://127.0.0.1) into your browser |
| `check` shows WARN | Usually a known hole or gap in the vendor data. FAIL needs attention: ask for help with the text shown |
| Anything else | Copy the last lines of the terminal and ask for help |

## 9. Good to know
- Data comes from the public repository `leokartar/dukascopy-data` (Dukascopy history). It is not part of QuantLab. Check
  the terms of the data before using it for anything beyond your own research.
- The manager only listens on your own computer (127.0.0.1) and every request needs a secret token.
- A CSV with a single price (no bid and ask) is stored with bid equal to ask, so the spread is zero. Set your costs yourself.
