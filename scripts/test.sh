#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH="pleiades-server:pleiades-node:${PYTHONPATH:-}" pytest -v
