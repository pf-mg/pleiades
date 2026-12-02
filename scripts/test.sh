#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is not installed. Install it from https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
uv venv --allow-existing
uv pip install -r pleiades-server/requirements-dev.txt -r pleiades-node/requirements-dev.txt
PYTHONPATH="pleiades-server:pleiades-node:${PYTHONPATH:-}" uv run pytest -v
