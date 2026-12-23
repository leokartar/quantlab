#!/usr/bin/env bash
# QuantLab one-command installer and updater (Windows Git Bash or MSYS2, macOS, Linux).
#   curl -fsSL https://raw.githubusercontent.com/leokartar/quantlab/main/install.sh | bash
# With options:  ... | bash -s -- --markets EURUSD,SPY --from-year 2023
# Safe to run again: it updates. Needs only bash 3.2 or newer.

REPO_URL="${QL_REPO_URL:-https://github.com/leokartar/quantlab.git}"
EXTENSIONS="ms-python.python ms-toolsai.jupyter ms-python.vscode-pylance tamasfe.even-better-toml"
SELF_TEST="tests/test_env.py tests/test_assets.py tests/test_data_home.py tests/test_datahub_source.py"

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

# ---- admin rights: stdin may be this script, so never let a command read it ----
has_tty() { { : </dev/tty; } 2>/dev/null; }
is_root() { [ "$(id -u)" = "0" ]; }
as_root() {
  if is_root; then "$@" </dev/null; return; fi
  have sudo || return 1
  warn "Administrator rights are needed for: $*"
  if has_tty; then sudo "$@" </dev/tty; else sudo "$@" </dev/null; fi
}
root_write() {   # root_write FILE   (content comes from stdin)
  if is_root; then cat > "$1"; else sudo tee "$1" >/dev/null; fi
}

# pkg <winget id> <brew arguments> <apt/dnf name> <pacman name>
pkg() {
  case "$QL_OS" in
    windows)
      if [ -n "$1" ] && have winget; then
        winget install --id "$1" -e --silent --accept-package-agreements --accept-source-agreements </dev/null
      elif have pacman; then pacman -S --noconfirm --needed "$4" </dev/null
      else return 1; fi ;;
    macos) have brew || return 1; brew install $2 </dev/null ;;
    linux)
      case "$QL_DISTRO" in
        debian) as_root apt-get update && as_root apt-get install -y "$3" ;;
        fedora) as_root dnf install -y "$3" ;;
        arch) as_root pacman -S --noconfirm --needed "$4" ;;
        *) return 1 ;;
      esac ;;
    *) return 1 ;;
  esac
}

install_uv() {
  if [ "$QL_OS" = windows ]; then
    have powershell || return 1
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex" </dev/null
  else
    local script status
    script="$(mktemp)" || return 1
    curl -fsSL https://astral.sh/uv/install.sh -o "$script" && sh "$script" </dev/null
    status=$?
    rm -f "$script"
    return "$status"
  fi
}

# GitHub's own apt and dnf repositories (https://github.com/cli/cli/blob/trunk/docs/install_linux.md)
install_gh() {
  local key=/etc/apt/keyrings/githubcli-archive-keyring.gpg
  case "$QL_OS:$QL_DISTRO" in
    linux:debian)
      as_root mkdir -p /etc/apt/keyrings &&
      curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | root_write "$key" &&
      echo "deb [arch=$(dpkg --print-architecture) signed-by=$key] https://cli.github.com/packages stable main" |
        root_write /etc/apt/sources.list.d/github-cli.list &&
      as_root apt-get update && as_root apt-get install -y gh ;;
    linux:fedora)
      curl -fsSL https://cli.github.com/packages/rpm/gh-cli.repo | root_write /etc/yum.repos.d/github-cli.repo &&
      as_root dnf install -y gh ;;
    *) pkg GitHub.cli gh gh github-cli ;;
  esac
}

# Microsoft's own repositories (https://code.visualstudio.com/docs/setup/linux)
install_vscode() {
  local key=/usr/share/keyrings/packages.microsoft.gpg url=https://packages.microsoft.com
  if [ "$QL_OS" = linux ] && have snap; then as_root snap install code --classic; return; fi
  case "$QL_OS:$QL_DISTRO" in
    linux:debian)
      curl -fsSL "$url/keys/microsoft.asc" | gpg --dearmor | root_write "$key" &&
      echo "deb [signed-by=$key] $url/repos/code stable main" | root_write /etc/apt/sources.list.d/vscode.list &&
      as_root apt-get update && as_root apt-get install -y code ;;
    linux:fedora)
      as_root rpm --import "$url/keys/microsoft.asc" &&
      printf '[code]\nname=Visual Studio Code\nbaseurl=%s/yumrepos/vscode\nenabled=1\ngpgcheck=1\ngpgkey=%s/keys/microsoft.asc\n' \
        "$url" "$url" | root_write /etc/yum.repos.d/vscode.repo &&
      as_root dnf install -y code ;;
    *) pkg Microsoft.VisualStudioCode "--cask visual-studio-code" code code ;;
  esac
}

parse_args() {
  TARGET="" PROFILE="" MARKETS="" FROM_YEAR="" DATA=1 KEEP_RAW="" VSCODE=1 GH=1 YES=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --dir|--markets|--from-year)
        [ -n "${2:-}" ] || fail "$1 needs a value"
        case "$1" in --dir) TARGET="$2" ;; --markets) MARKETS="$2" ;; --from-year) FROM_YEAR="$2" ;; esac
        shift ;;
      --all) PROFILE=all ;;
      --no-data) DATA="" ;;
      --keep-raw) KEEP_RAW=1 ;;
      --no-vscode) VSCODE="" ;;
      --no-gh) GH="" ;;
      --yes) YES=1 ;;
      *) fail "Unknown option: $1" ;;
    esac
    shift
  done
  case "$FROM_YEAR" in *[!0-9]*) fail "--from-year must be a year, like 2020" ;; esac
  case "$MARKETS" in *[!A-Za-z0-9._,-]*) fail "--markets must look like EURUSD,SPY" ;; esac
  if [ -n "$PROFILE" ] && [ -n "$MARKETS" ]; then fail "Use --all or --markets, not both"; fi
}

is_checkout() { [ -d "$1/.git" ] && grep -q '^name = "qlab"' "$1/pyproject.toml" 2>/dev/null; }

choose_dir() {
  if [ -n "$TARGET" ]; then
    if [ "$QL_OS" = windows ]; then TARGET="$(cygpath -u "$TARGET")"; fi
  elif is_checkout "$PWD" || [ -z "$(ls -A "$PWD")" ]; then TARGET="$PWD"
  else TARGET="$PWD/quantlab"; fi
}

ensure_tools() {
  local tool
  for tool in git curl; do
    have "$tool" || pkg "" "$tool" "$tool" "$tool" || true
    have "$tool" || fail "Please install $tool, then run this command again."
  done
  ok "git and curl found"
  if ! find_uv >/dev/null; then
    say "Installing uv (from astral.sh)"
    install_uv || true
  fi
  UV="$(find_uv)" || fail "Could not install uv. See https://docs.astral.sh/uv/ and run this again."
  ok "uv found"
}

setup_github() {
  [ -n "$GH" ] || return 0
  say "Checking GitHub CLI (used to back up your work)"
  if ! have gh; then
    install_gh || true
    add_tool_paths
    hash -r
  fi
  if ! have gh; then warn "GitHub CLI is missing. Install it from https://cli.github.com and run this again."; return 0; fi
  if ! gh auth status >/dev/null 2>&1 </dev/null; then
    if ! has_tty; then warn "Sign in later with: gh auth login"; return 0; fi
    echo "    A browser sign-in to GitHub starts now. Follow the steps shown."
    gh auth login --web --git-protocol https </dev/tty || { warn "GitHub sign-in did not finish."; return 0; }
  fi
  gh auth setup-git </dev/null || warn "Could not connect git to your GitHub sign-in."
  ok "GitHub sign-in ready"
}

get_code() {
  if is_checkout "$TARGET"; then
    say "Updating QuantLab in $TARGET"
    git -C "$TARGET" pull --ff-only </dev/null || warn "Could not update (changed files or offline). Keeping this version."
  else
    [ -z "$(ls -A "$TARGET" 2>/dev/null)" ] || fail "$TARGET has other files in it. Choose an empty folder with --dir."
    say "Downloading QuantLab into $TARGET"
    git clone "$REPO_URL" "$TARGET" </dev/null || fail "Download failed. Check your internet and your GitHub sign-in."
  fi
  cd "$TARGET" || fail "Could not open $TARGET"
}

setup_python() {
  say "Installing Python 3.12 and packages (the first time takes a few minutes)"
  "$UV" sync </dev/null || fail "Package installation failed. Run this command again."
  say "Self-test"
  "$UV" run pytest -q $SELF_TEST </dev/null || fail "The self-test failed. Copy the text above and ask for help."
}

setup_vscode() {
  local extension
  [ -n "$VSCODE" ] || return 0
  say "Checking VS Code"
  if ! have code; then
    install_vscode || true
    add_tool_paths
    hash -r
  fi
  if ! have code; then warn "VS Code was not installed. Get it from https://code.visualstudio.com/download"; return 0; fi
  for extension in $EXTENSIONS; do
    code --install-extension "$extension" </dev/null >/dev/null 2>&1 || warn "Could not add the extension $extension"
  done
  ok "VS Code ready"
}

backup_projects() {
  [ -n "$GH" ] || return 0
  say "$1"
  "$UV" run python -m qlab.backup </dev/null ||
    warn "The backup did not run. Sign in with: gh auth login, then run: bash ql.sh backup"
}

download_data() {
  local reply="" args=(sync)
  [ -n "$DATA" ] || return 0
  if [ -n "$PROFILE" ]; then args+=(--profile "$PROFILE"); fi
  if [ -n "$MARKETS" ]; then args+=(--markets "$MARKETS"); fi
  if [ -n "$FROM_YEAR" ]; then args+=(--from-year "$FROM_YEAR"); fi
  if [ -n "$KEEP_RAW" ]; then args+=(--keep-raw); fi
  say "Market data (the default list of 48 markets is about 6 GB)"
  if [ -z "$YES" ] && has_tty; then
    printf '    Download the data now? [Y/n] '
    read -r reply </dev/tty
    case "$reply" in [Nn]*) warn "Skipped. Later: bash ql.sh data sync"; return 0 ;; esac
  fi
  "$UV" run python -m qlab.datahub "${args[@]}" </dev/null ||
    warn "Some data is missing. Run this again later: bash ql.sh data sync (it continues where it stopped)."
}

finish() {
  say "All set"
  echo "    Folder:        $TARGET"
  echo "    Start:         cd \"$TARGET\" && bash ql.sh manager"
  case "$QL_OS" in
    windows) echo "    Or double-click \"Start QuantLab.bat\" in that folder." ;;
    macos) echo "    Or double-click \"Start QuantLab.command\" in that folder." ;;
  esac
  echo "    New project:   bash ql.sh new my_idea"
  if [ -n "$VSCODE" ] && have code; then code "$TARGET" </dev/null >/dev/null 2>&1 || true; fi
}

main() {
  echo "QuantLab installer"
  parse_args "$@"
  detect_os
  [ "$QL_OS" != other ] || fail "This system is not supported."
  add_tool_paths
  say "Detected: $QL_OS $QL_DISTRO"
  ensure_tools
  setup_github
  choose_dir
  get_code
  setup_python
  setup_vscode
  write_vscode_settings
  write_launcher_env
  backup_projects "Restoring your saved projects (private GitHub repository quantlab-projects)"
  download_data
  backup_projects "Backing up your projects"
  finish
}

main "$@"
