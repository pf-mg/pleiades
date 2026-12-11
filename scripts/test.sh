#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is not installed. Install it from https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
uv venv --allow-existing
uv pip install -r server/requirements.txt -r worker/requirements.txt --group server/pyproject.toml:dev --group worker/pyproject.toml:dev -r scripts/requirements-tools.txt
pytest_status=0
uv run pytest -W error -v || pytest_status=$?

neutrality_status=0
uv run python scripts/scan-neutrality.py || neutrality_status=$?

if [ "$pytest_status" -ne 0 ]; then
  exit "$pytest_status"
fi
exit "$neutrality_status"
