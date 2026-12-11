#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../worker"
python -m cli.headless
