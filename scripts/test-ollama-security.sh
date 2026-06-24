#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH=pleiades-node python - <<'PY'
from app.ollama_security import validate_ollama_url
for url in ["http://127.0.0.1:11434", "http://0.0.0.0:11434", "http://192.168.0.10:11434", "https://remote:11434"]:
    print(url, validate_ollama_url(url))
PY
