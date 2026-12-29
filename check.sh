#!/usr/bin/env bash
# =============================================================================
#  check.sh  --  every check of this repository; CI runs the same script
# =============================================================================
#  Usage: ./check.sh
#  The linters go into ~/.cache/dotfiles-check, not into the system. A missing
#  zsh or nvim skips its check locally and fails in CI.
# =============================================================================
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

TOOLS=(mypy==2.5.0 ruff==0.17.8 shellcheck-py==0.12.0.1)
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/dotfiles-check"
KEY="$(printf '%s\n' "${TOOLS[@]}" "$(python3 -V)" | sha256sum | cut -c1-12)"
BIN="$CACHE/$KEY"
export PYTHONDONTWRITEBYTECODE=1

names=() pids=()
mkdir -p "$CACHE"
TMP="$(mktemp -d "$CACHE/run.XXXXXX")"
cleanup() {
  [ "${#pids[@]}" -eq 0 ] || kill "${pids[@]}" 2>/dev/null || true
  wait  # nothing may still write into the folder
  rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# needs <command>: skip locally, fail in CI
needs() {
  command -v "$1" >/dev/null 2>&1 && return 0
  if [ -n "${CI:-}" ]; then echo "$1 is not installed" >&2; exit 1; fi
  echo "  - skipped: $1 is not installed"
  return 1
}
has_zsh=0 has_nvim=0
if needs zsh; then has_zsh=1; fi
if needs nvim; then has_nvim=1; fi

if [ ! -d "$BIN" ]; then
  echo ":: Installing ${TOOLS[*]}"
  # In the background, because bash runs a trap only after a foreground command ends.
  python3 -m pip install --quiet --disable-pip-version-check --no-cache-dir --target "$TMP/tools" "${TOOLS[@]}" &
  pids=("$!")
  wait "$!"
  pids=()
  mv -T "$TMP/tools" "$BIN" 2>/dev/null || [ -d "$BIN" ]  # another run may have been faster
fi

# run <name> <command...>: start a check in the background
run() {
  local name="$1"; shift
  "$@" >"$TMP/${#names[@]}" 2>&1 &
  names+=("$name") pids+=("$!")
}

# files <pathspec>: tracked and new files that exist
files() { local f; git ls-files -co --exclude-standard "$1" | while read -r f; do [ ! -e "$f" ] || echo "$f"; done; }
syntax() { local shell="$1" f; shift; for f in "$@"; do "$shell" -n "$f" || return 1; done; }

mapfile -t python < <(files '*.py')
mapfile -t lua < <(files 'nvim/*.lua')

run "bash syntax"  syntax bash install.sh check.sh bin/*
run "shellcheck"   "$BIN/bin/shellcheck" --severity=warning install.sh check.sh bin/*
run "ruff"         "$BIN/bin/ruff" check --no-cache .
run "mypy"         env PYTHONPATH="$BIN" python3 -m mypy --cache-dir "$CACHE/mypy" "${python[@]}"
run "git config"   git config --file git/.gitconfig --list
for t in claude/tests/test_*.py claude/skills/*/tests/test_*.py; do
  run "$t" python3 "$t"
done
if [ "$has_zsh" -eq 1 ]; then run "zsh syntax" syntax zsh zsh/.zshrc zsh/.zshenv zsh/*.zsh; fi
if [ "$has_nvim" -eq 1 ]; then
  run "lua syntax" nvim --clean -n --headless \
    "+lua for _, f in ipairs(vim.fn.argv()) do local ok, e = loadfile(f); if not ok then print(e); vim.cmd('cquit') end end" \
    "+qa!" "${lua[@]}"
fi

failed=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then
    echo "  ✓ ${names[$i]}"
  else
    failed=1
    echo "  ✗ ${names[$i]}"
    sed 's/^/      /' "$TMP/$i"
  fi
done
pids=()
exit "$failed"
