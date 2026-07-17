"""Ferramenta de exemplo F7 — reprocessar vídeo via HandBrakeCLI.

Entrada (stdin): {"arguments": {"entrada": "...", "saida": "...", "formato": "mp4",
                  "resolucao": "720p", "qualidade": "media",
                  "crop": {"topo": 0, "base": 0, "esquerda": 0, "direita": 0},
                  "inicio_segundos": 10, "fim_segundos": 60},
                  "workspace_root": "..."}
Saída (stdout): JSON com o arquivo gerado e os tamanhos antes/depois.
Logs e progresso do HandBrakeCLI vão para stderr.

Requisitos: binário `HandBrakeCLI` no PATH (brew install handbrake).
"""

import json
import os
import shutil
import subprocess
import sys

payload = json.load(sys.stdin)
args = payload["arguments"]
root = os.path.realpath(payload["workspace_root"])


def dentro_do_workspace(caminho_rel):
    caminho = os.path.realpath(os.path.join(root, caminho_rel))
    if caminho != root and not caminho.startswith(root + os.sep):
        print(json.dumps({"erro": f"caminho fora do workspace: {caminho_rel}"}))
        sys.exit(0)
    return caminho


entrada = dentro_do_workspace(args["entrada"])
if not os.path.isfile(entrada):
    print(json.dumps({"erro": f"arquivo de entrada não encontrado: {args['entrada']}"}))
    sys.exit(0)

if shutil.which("HandBrakeCLI") is None:
    print(json.dumps({
        "erro": "HandBrakeCLI não encontrado no PATH",
        "como_instalar": "macOS: brew install handbrake  |  outros: https://handbrake.fr/downloads2.php",
    }))
    sys.exit(0)

formato = args.get("formato") or "mp4"
qualidade = args.get("qualidade") or "media"
resolucao = args.get("resolucao") or "manter"

saida_rel = args.get("saida")
if not saida_rel:
    base, _ = os.path.splitext(args["entrada"])
    saida_rel = f"{base}_reprocessado.{formato}"
saida = dentro_do_workspace(saida_rel)
if saida == entrada:
    print(json.dumps({"erro": "saida não pode ser igual à entrada"}))
    sys.exit(0)
os.makedirs(os.path.dirname(saida) or root, exist_ok=True)

cmd = ["HandBrakeCLI", "-i", entrada, "-o", saida]

# Contêiner e encoder: mp4/mkv → H.264 (x264); webm → VP9.
if formato == "webm":
    cmd += ["--format", "av_webm", "--encoder", "VP9"]
    cmd += ["-q", {"alta": 28, "media": 33, "baixa": 38}[qualidade]]
else:
    cmd += ["--format", f"av_{formato}", "--encoder", "x264"]
    cmd += ["-q", {"alta": 20, "media": 23, "baixa": 26}[qualidade]]
cmd = [str(c) for c in cmd]

# Resolução máxima, preservando a proporção.
altura = {"1080p": 1080, "720p": 720, "480p": 480}.get(resolucao)
if altura:
    largura = {1080: 1920, 720: 1280, 480: 854}[altura]
    cmd += ["--maxHeight", str(altura), "--maxWidth", str(largura)]

# Crop manual (topo:base:esquerda:direita); sem o parâmetro, desativa o autocrop
# para que a saída seja previsível.
crop = args.get("crop") or {}
t, b = int(crop.get("topo", 0)), int(crop.get("base", 0))
e, d = int(crop.get("esquerda", 0)), int(crop.get("direita", 0))
cmd += ["--crop", f"{t}:{b}:{e}:{d}"]

# Trim: --start-at é o instante inicial; --stop-at é a DURAÇÃO a partir dele.
inicio = float(args.get("inicio_segundos") or 0)
fim = args.get("fim_segundos")
if fim is not None and float(fim) <= inicio:
    print(json.dumps({"erro": "fim_segundos deve ser maior que inicio_segundos"}))
    sys.exit(0)
if inicio > 0:
    cmd += ["--start-at", f"seconds:{inicio}"]
if fim is not None:
    cmd += ["--stop-at", f"seconds:{float(fim) - inicio}"]

print(f"[reprocessar_video] executando: {' '.join(cmd)}", file=sys.stderr)
codigo = subprocess.call(cmd, stdout=sys.stderr, stderr=sys.stderr)

if codigo != 0 or not os.path.isfile(saida):
    print(json.dumps({"erro": f"HandBrakeCLI terminou com código {codigo}; veja os logs para detalhes"}))
    sys.exit(0)

print(json.dumps({
    "entrada": args["entrada"],
    "saida": os.path.relpath(saida, root),
    "formato": formato,
    "tamanho_entrada_bytes": os.path.getsize(entrada),
    "tamanho_saida_bytes": os.path.getsize(saida),
}, ensure_ascii=False))
