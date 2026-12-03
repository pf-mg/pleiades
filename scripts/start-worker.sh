#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../pleiades-worker"
python -m app.headless
