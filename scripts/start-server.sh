#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
uvicorn app.main:app --app-dir pleiades-server --host 0.0.0.0 --port 8000
