# Shared by the shell tests: a scratch folder, fake commands and checks.
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SANDBOX="$(mktemp -d)"
LOG="$SANDBOX/calls.log"
export LOG
trap 'rm -rf "$SANDBOX"' EXIT
mkdir -p "$SANDBOX/bin"
: > "$LOG"
FAILED=0

# fake <name> [extra shell code]: a command that only records how it was called
fake() {
  printf '#!/bin/sh\necho "%s $*" >> "$LOG"\n%s\n' "$1" "${2:-}" > "$SANDBOX/bin/$1"
  chmod +x "$SANDBOX/bin/$1"
}
check() {   # check "description" command...
  local what="$1"
  shift
  if "$@" >/dev/null 2>&1; then printf 'PASS %s\n' "$what"; else printf 'FAIL %s\n' "$what"; FAILED=1; fi
}
refuse() {  # refuse "description" command...: the command must fail
  local what="$1"
  shift
  if "$@" >/dev/null 2>&1; then printf 'FAIL %s\n' "$what"; FAILED=1; else printf 'PASS %s\n' "$what"; fi
}
logged() { grep -qF -- "$1" "$LOG"; }
