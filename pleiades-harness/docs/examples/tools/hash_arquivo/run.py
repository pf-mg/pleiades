"""Ferramenta de exemplo F7 — hash de arquivo (protocolo subprocess do harness).

Entrada (stdin): {"arguments": {"arquivo": "...", "algoritmo": "sha256"}, "workspace_root": "..."}
Saída (stdout): JSON com arquivo, algoritmo e hash. Logs vão para stderr.
"""

import hashlib
import json
import os
import sys

payload = json.load(sys.stdin)
args = payload["arguments"]
root = payload["workspace_root"]
alg = args.get("algoritmo") or "sha256"
path = os.path.join(root, args["arquivo"])

print(f"[hash_arquivo] calculando {alg} de {path}", file=sys.stderr)
h = hashlib.new(alg)
with open(path, "rb") as f:
    for chunk in iter(lambda: f.read(1024 * 1024), b""):
        h.update(chunk)

print(json.dumps({"arquivo": args["arquivo"], "algoritmo": alg, "hash": h.hexdigest()}))
