#!/usr/bin/env bash
# ql.sh and tools/os.sh with fake uv and git.
source "$(dirname "$0")/lib.sh"

WS="$SANDBOX/ws"
mkdir -p "$WS/tools" "$WS/.vscode" "$WS/templates"
cp "$REPO/ql.sh" "$WS/"
cp "$REPO/tools/os.sh" "$WS/tools/"
cp "$REPO/.vscode/settings.example.json" "$WS/.vscode/"
cp -r "$REPO/templates/project" "$WS/templates/"
fake uv 'case "$*" in *fail.py*) exit 7 ;; esac'
fake git
export PATH="$SANDBOX/bin:$PATH"

check "new creates a project" bash "$WS/ql.sh" new idea
check "project has the template files" test -f "$WS/projects/idea/notes.md"
refuse "new never overwrites" bash "$WS/ql.sh" new idea
refuse "new rejects a path" bash "$WS/ql.sh" new ../x
check "new backs up quietly" logged "uv run python -m qlab.backup --auto"
: > "$LOG"
check "run works" bash "$WS/ql.sh" run ok.py
check "run backs up afterwards" logged "qlab.backup --auto"
: > "$LOG"
refuse "failing script fails" bash "$WS/ql.sh" run fail.py
check "run still backs up" logged "qlab.backup --auto"
check "backup command" bash "$WS/ql.sh" backup
check "data passes its arguments" bash "$WS/ql.sh" data list gold
check "uv got them" logged "uv run python -m qlab.datahub list gold"
refuse "unknown command fails" bash "$WS/ql.sh" nonsense
check "update runs" env QL_UNAME=Linux bash "$WS/ql.sh" update
check "update pulls fast-forward only" logged "git pull --ff-only"
check "update refreshes data" logged "uv run python -m qlab.datahub update"
check "Linux interpreter path" grep -qF ".venv/bin/python" "$WS/.vscode/settings.json"

echo "mine" > "$WS/.vscode/settings.json"
check "update again" env QL_UNAME=Linux bash "$WS/ql.sh" update
check "own settings are kept" grep -qx mine "$WS/.vscode/settings.json"

printf 'ID=linuxmint\nID_LIKE="ubuntu debian"\n' > "$SANDBOX/os-release"
check "distro detection" env QL_UNAME=Linux QL_OS_RELEASE="$SANDBOX/os-release" \
  bash -c 'source "$1"; [ "$QL_DISTRO" = debian ]' _ "$WS/tools/os.sh"
check "windows detection" env QL_UNAME=MINGW64_NT bash -c 'source "$1"; [ "$QL_OS" = windows ]' _ "$WS/tools/os.sh"
exit "$FAILED"
