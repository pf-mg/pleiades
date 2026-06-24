#!/usr/bin/env bash
set -euo pipefail
curl -s -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer ${PLEIADES_DEMO_APPLICATION_KEY:-demo-application-key}" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen2.5:14b","messages":[{"role":"user","content":"Explique o PLEIADES em uma frase."}],"session_id":"demo"}'
