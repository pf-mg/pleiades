#!/usr/bin/env bash
set -euo pipefail
# PLEIADES_NODE_TOKEN is a deprecated alias of PLEIADES_WORKER_TOKEN.
WORKER="${PLEIADES_WORKER_TOKEN:-${PLEIADES_NODE_TOKEN:-demo-worker-token}}"
curl -s -X POST http://localhost:8000/worker/console-key \
  -H "Authorization: Bearer $WORKER" \
  -H "Content-Type: application/json" \
  -d '{"worker_id":"worker-demo","worker_name":"demo","regenerate":true}'
curl -s -X POST http://localhost:8000/chat \
  -H "Authorization: Bearer $WORKER" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen2.5:14b","prompt":"Uso indevido do Worker Token"}'
