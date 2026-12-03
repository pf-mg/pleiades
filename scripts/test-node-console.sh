#!/usr/bin/env bash
set -euo pipefail
echo "DEPRECATED: scripts/test-node-console.sh was renamed to scripts/test-worker-console.sh. Use the new name." >&2
exec "$(dirname "$0")/test-worker-console.sh" "$@"
