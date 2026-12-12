#!/usr/bin/env bash
set -euo pipefail
export PATH="/run/current-system/sw/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:${PATH:-/usr/bin:/bin}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -x "$ROOT/.venv/bin/kabe98" ]; then
  exec nix develop "$ROOT" --command uv run --frozen --offline --project "$ROOT" kabe98 "$@"
else
  exec nix develop "$ROOT" --command uv run --project "$ROOT" kabe98 "$@"
fi
