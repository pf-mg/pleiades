#!/usr/bin/env bash
set -euo pipefail
NODE="${PLEIADES_NODE_TOKEN:-demo-node-token}"
curl -s -X POST http://localhost:8000/node/console-key \
  -H "Authorization: Bearer $NODE" \
  -H "Content-Type: application/json" \
  -d '{"node_id":"node-demo","node_name":"demo","regenerate":true}'
curl -s -X POST http://localhost:8000/chat \
  -H "Authorization: Bearer $NODE" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen2.5:14b","prompt":"Uso indevido do Node Token"}'
