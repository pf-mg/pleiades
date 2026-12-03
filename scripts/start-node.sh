#!/usr/bin/env bash
set -euo pipefail
echo "DEPRECATED: scripts/start-node.sh was renamed to scripts/start-worker.sh. Use the new name." >&2
exec "$(dirname "$0")/start-worker.sh" "$@"
