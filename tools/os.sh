# Shell helpers for ql.sh. install.sh carries the same block, because it runs before the repo exists.
# >>> QL-OS-HELPERS (keep identical in install.sh and tools/os.sh)
say()  { printf '\n==> %s\n' "$*"; }
ok()   { printf '    OK: %s\n' "$*"; }
warn() { printf '    NOTE: %s\n' "$*"; }
fail() { printf '\n    PROBLEM: %s\n\n' "$*" >&2; exit 1; }
# QL_HIDE lets the tests pretend that a command is not installed.
have() {
  case " ${QL_HIDE:-} " in *" $1 "*) return 1 ;; esac
  command -v "$1" >/dev/null 2>&1
}

# Sets QL_OS (windows|macos|linux|other) and QL_DISTRO (debian|fedora|arch|other, Linux only).
detect_os() {
  local release="${QL_OS_RELEASE:-/etc/os-release}" ids=""
  QL_DISTRO=""
  case "${QL_UNAME:-$(uname -s)}" in
    MINGW*|MSYS*|CYGWIN*) QL_OS=windows ;;
    Darwin*) QL_OS=macos ;;
    Linux*)
      QL_OS=linux
      if [ -r "$release" ]; then ids="$(sed -n 's/^ID\(_LIKE\)\{0,1\}=//p' "$release" | tr -d "\"'" | tr '\n' ' ')"; fi
      case " $ids " in
        *" debian "*|*" ubuntu "*) QL_DISTRO=debian ;;
        *" fedora "*|*" rhel "*) QL_DISTRO=fedora ;;
        *" arch "*) QL_DISTRO=arch ;;
        *) QL_DISTRO=other ;;
      esac ;;
    *) QL_OS=other ;;
  esac
}

# Windows: MSYS2 hides most Windows programs, and fresh installs are not on PATH yet.
add_tool_paths() {
  [ "$QL_OS" = windows ] || return 0
  local local_app program_files dir
  local_app="$(cygpath "${LOCALAPPDATA:-$HOME/AppData/Local}")"
  program_files="$(cygpath "${PROGRAMFILES:-C:/Program Files}")"
  for dir in "$local_app/Microsoft/WindowsApps" "$local_app/Programs/Microsoft VS Code/bin" \
    "$program_files/Microsoft VS Code/bin" "$program_files/GitHub CLI" \
    "$(cygpath "${WINDIR:-C:/Windows}")/System32/WindowsPowerShell/v1.0"; do
    if [ -d "$dir" ]; then PATH="$PATH:$dir"; fi
  done
  export PATH
}

# Prints the path of uv, also when it was installed a moment ago and PATH is stale.
find_uv() {
  if have uv; then command -v uv; return 0; fi
  local candidate="$HOME/.local/bin/uv"
  if [ "$QL_OS" = windows ]; then candidate="$(cygpath "${USERPROFILE:-$HOME}")/.local/bin/uv.exe"; fi
  [ -x "$candidate" ] && printf '%s\n' "$candidate"
}

venv_python() {
  if [ "$QL_OS" = windows ]; then echo ".venv/Scripts/python.exe"; else echo ".venv/bin/python"; fi
}

# Run inside the repo. An existing settings.json is the user's own and is never replaced.
write_vscode_settings() {
  local python
  python="$(venv_python)"
  if [ -e .vscode/settings.json ]; then
    grep -qF "$python" .vscode/settings.json || warn "Kept your .vscode/settings.json; its interpreter is not $python"
    return 0
  fi
  mkdir -p .vscode
  sed "s|@PYTHON@|$python|" .vscode/settings.example.json > .vscode/settings.json
}

# Windows: remember which bash to use for "Start QuantLab.bat" (plain "bash" there may be WSL).
write_launcher_env() {
  [ "$QL_OS" = windows ] || return 0
  local shell="$BASH"
  if [ -f "$shell.exe" ]; then shell="$shell.exe"; fi
  printf 'set "QL_BASH=%s"\r\nset "MSYSTEM=%s"\r\n' "$(cygpath -w "$shell")" "${MSYSTEM:-MINGW64}" > .ql_bash.cmd
}
# <<< QL-OS-HELPERS
detect_os
add_tool_paths
