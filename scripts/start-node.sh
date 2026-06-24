#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../pleiades-node"
python -m app.headless
