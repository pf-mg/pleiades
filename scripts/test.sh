#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is not installed. Install it from https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
uv venv --allow-existing
uv pip install -r pleiades-server/requirements-dev.txt -r pleiades-worker/requirements-dev.txt -r scripts/requirements-tools.txt
# pleiades-server and pleiades-worker both define a top-level `app` package, so
# they cannot share one PYTHONPATH. Each suite runs in its own process.
pytest_status=0
PYTHONPATH="pleiades-server" uv run pytest -W error -v tests/server tests/integration || pytest_status=$?
PYTHONPATH="pleiades-worker" uv run pytest -W error -v tests/worker || pytest_status=$?

neutrality_status=0
uv run python scripts/scan-neutrality.py || neutrality_status=$?

if [ "$pytest_status" -ne 0 ]; then
  exit "$pytest_status"
fi
exit "$neutrality_status"
