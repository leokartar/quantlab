#!/usr/bin/env bash
# QuantLab helper: bash ql.sh <command>
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONUTF8=1  # UTF-8 output even when piped or redirected (Windows)
source tools/os.sh

USAGE="Usage: bash ql.sh new <name> | sync | test | check [names] | run <script.py> | manager | update | backup | data <command>"

# Quiet and harmless: it never changes the result of the command that called it.
auto_backup() {
  local uv
  uv="$(find_uv)" || return 0
  "$uv" run python -m qlab.backup --auto </dev/null || true
}

new_project() {
  local name="${1:-}"
  [[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || fail "The name must use letters, digits, _ or - only (no spaces)"
  [ -e "projects/$name" ] && fail "projects/$name already exists (never overwritten)"
  [ -d templates/project ] || fail "templates/project is missing"
  mkdir -p projects
  cp -r templates/project "projects/$name"
  echo "Created projects/$name"
  auto_backup
}

update_workspace() {
  say "Updating QuantLab"
  git pull --ff-only </dev/null || warn "Could not update the code (changed files or offline). Keeping this version."
  "$UV" sync
  say "Updating installed data"
  "$UV" run python -m qlab.datahub update
  write_vscode_settings
  write_launcher_env
}

main() {
  local cmd="${1:-help}" code
  shift || true
  case "$cmd" in
    help) echo "$USAGE"; return 0 ;;
    new) new_project "$@"; return 0 ;;
    sync|test|check|run|manager|update|backup|data) ;;
    *) echo "$USAGE"; return 1 ;;
  esac
  UV="$(find_uv)" || fail "uv was not found. Run install.sh again."
  case "$cmd" in
    sync) "$UV" sync ;;
    test) "$UV" run pytest "$@" && bash tests/shell/run.sh ;;
    check) "$UV" run python -m qlab.check_data "$@" ;;
    run)
      [ -n "${1:-}" ] || fail "Usage: bash ql.sh run <script.py>"
      if "$UV" run python "$@"; then code=0; else code=$?; fi
      auto_backup
      return "$code" ;;
    manager) "$UV" run python -m qlab.manager "$@" ;;
    backup) "$UV" run python -m qlab.backup "$@" ;;
    update) update_workspace ;;
    data) "$UV" run python -m qlab.datahub "$@" ;;
  esac
}

# One line, so that "update" may replace this file while it runs.
main "$@"; exit
