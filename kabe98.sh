#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec nix develop "$ROOT" --command uv run --project "$ROOT" kabe98 "$@"
