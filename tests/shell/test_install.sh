#!/usr/bin/env bash
# install.sh with a local template repository and fake uv, gh, code, winget, sudo and apt.
source "$(dirname "$0")/lib.sh"

SOURCE="$SANDBOX/source"
mkdir -p "$SOURCE/.vscode" "$SOURCE/tools"
cp "$REPO/pyproject.toml" "$REPO/.gitattributes" "$REPO/.gitignore" "$SOURCE/"
cp "$REPO/.vscode/settings.example.json" "$SOURCE/.vscode/"
cp "$REPO/tools/os.sh" "$SOURCE/tools/"
git -C "$SOURCE" init -q
git -C "$SOURCE" add -A
git -C "$SOURCE" -c user.name=t -c user.email=t@t commit -qm template

fake uv
fake gh
fake code
export PATH="$SANDBOX/bin:$PATH" QL_REPO_URL="$SOURCE" QL_UNAME=Linux QL_OS_RELEASE="$SANDBOX/os-release"
echo "ID=other" > "$QL_OS_RELEASE"
installer() { bash "$REPO/install.sh" --yes "$@" </dev/null; }
APP="$SANDBOX/app"

check "fresh install" installer --dir "$APP"
check "code was cloned" test -f "$APP/pyproject.toml"
check "packages synced" logged "uv sync"
check "self-test ran" logged "uv run pytest -q tests/test_env.py"
check "watchlist data requested" logged "uv run python -m qlab.datahub sync"
check "extension installed" logged "code --install-extension tamasfe.even-better-toml"
check "git connected to GitHub" logged "gh auth setup-git"
check "projects restored and backed up" logged "uv run python -m qlab.backup"
check "settings written" grep -qF ".venv/bin/python" "$APP/.vscode/settings.json"
check "second run updates" installer --dir "$APP"
check "checkout stays clean" test -z "$(git -C "$APP" status --porcelain)"

: > "$LOG"
check "options are passed on" installer --dir "$APP" --markets EURUSD,SPY --from-year 2023 --keep-raw
check "markets and year" logged "datahub sync --markets EURUSD,SPY --from-year 2023 --keep-raw"
: > "$LOG"
check "no data, no gh, no vscode" installer --dir "$APP" --no-data --no-gh --no-vscode
refuse "nothing downloaded" logged "qlab.datahub"
refuse "gh untouched" logged "gh "
refuse "no backup without gh" logged "qlab.backup"
refuse "vscode untouched" logged "code "

refuse "unknown option" installer --nope
refuse "bad markets value" installer --markets 'A;B'
mkdir -p "$SANDBOX/busy" && touch "$SANDBOX/busy/file"
refuse "folder with other files" installer --dir "$SANDBOX/busy"
check "non-empty current folder gets a subfolder" bash -c 'cd "$1" && bash "$2" --yes --no-data </dev/null' _ "$SANDBOX/busy" "$REPO/install.sh"
check "subfolder exists" test -f "$SANDBOX/busy/quantlab/pyproject.toml"
mkdir -p "$SANDBOX/empty"
check "empty current folder is used" bash -c 'cd "$1" && bash "$2" --yes --no-data </dev/null' _ "$SANDBOX/empty" "$REPO/install.sh"
check "installed in place" test -f "$SANDBOX/empty/pyproject.toml"

check "missing VS Code is not fatal" env QL_HIDE="code snap winget brew" bash "$REPO/install.sh" --yes --no-data --dir "$APP"

# Debian without gh: a fake sudo only records, so nothing on this computer changes
fake id 'echo 1000'
fake sudo 'case "$1" in tee) cat >/dev/null ;; esac'
fake curl
fake dpkg 'echo amd64'
echo "ID=debian" > "$QL_OS_RELEASE"
: > "$LOG"
check "Debian without gh still installs" env QL_HIDE="gh" bash "$REPO/install.sh" --yes --no-data --no-vscode --dir "$APP"
check "official gh repository used" logged "curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg"
check "gh installed with apt" logged "sudo apt-get install -y gh"

# Windows: winget installs gh
fake winget
fake cygpath 'for last in "$@"; do :; done; echo "$last"'
: > "$LOG"
check "Windows install" env QL_UNAME=MINGW64_NT QL_HIDE="gh" bash "$REPO/install.sh" --yes --no-data --dir "$SANDBOX/win"
check "winget asked for gh" logged "winget install --id GitHub.cli"
check "Windows interpreter path" grep -qF ".venv/Scripts/python.exe" "$SANDBOX/win/.vscode/settings.json"
check "launcher remembers bash" grep -q QL_BASH "$SANDBOX/win/.ql_bash.cmd"

block() { sed -n '/^# >>> QL-OS-HELPERS/,/^# <<< QL-OS-HELPERS/p' "$1"; }
check "helper block is identical" test "$(block "$REPO/install.sh")" = "$(block "$REPO/tools/os.sh")"
exit "$FAILED"
