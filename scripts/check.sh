#!/bin/bash
# The tests, then `hermes plugins validate` in a throwaway Hermes home (never ~/.hermes), on a copy of exactly the files
# an install from git would get (no .venv, no ignored scratch), because the validator's security scan reads every file.
set -euo pipefail
cd "$(dirname "$0")/.."
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch" 2>/dev/null || true' EXIT
HERMES_HOME="$scratch/hermes-home" .venv/bin/python -m pytest -q
if [ -f plugin.yaml ]; then
  mkdir -p "$scratch/otomime"
  git ls-files -z --cached --others --exclude-standard | (cd "$PWD" && xargs -0 -I{} rsync -R "{}" "$scratch/otomime/")
  HERMES_HOME="$scratch/hermes-home" "$HOME/.local/bin/hermes" plugins validate "$scratch/otomime"
else
  echo "validate skipped: no plugin.yaml yet"
fi
