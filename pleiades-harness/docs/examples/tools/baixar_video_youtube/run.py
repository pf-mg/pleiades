"""Ferramenta de exemplo F7 — baixar vídeo/playlist do YouTube via yt-dlp.

Entrada (stdin): {"arguments": {"url": "...", "destino": "downloads", "formato": "video",
                  "qualidade": "melhor", "max_itens": 5, "legendas": false},
                  "workspace_root": "..."}
Saída (stdout): JSON com a lista de arquivos baixados (caminhos relativos ao workspace).
Logs e progresso do yt-dlp vão para stderr.

Requisitos: binário `yt-dlp` no PATH (brew install yt-dlp); `ffmpeg` recomendado
para mesclar vídeo+áudio em alta qualidade e obrigatório para formato = audio (mp3).
"""

import json
import os
import shutil
import subprocess
import sys

payload = json.load(sys.stdin)
args = payload["arguments"]
root = os.path.realpath(payload["workspace_root"])

url = args["url"]
formato = args.get("formato") or "video"
qualidade = args.get("qualidade") or "melhor"
max_itens = args.get("max_itens")
legendas = bool(args.get("legendas"))

# Resolve e valida a pasta de destino dentro do workspace.
destino_rel = args.get("destino") or "downloads"
destino = os.path.realpath(os.path.join(root, destino_rel))
if destino != root and not destino.startswith(root + os.sep):
    print(json.dumps({"erro": "destino fora do workspace"}))
    sys.exit(0)
os.makedirs(destino, exist_ok=True)

if shutil.which("yt-dlp") is None:
    print(json.dumps({
        "erro": "yt-dlp não encontrado no PATH",
        "como_instalar": "macOS: brew install yt-dlp  |  outros: pipx install yt-dlp",
    }))
    sys.exit(0)

cmd = [
    "yt-dlp",
    "--no-colors",
    "--newline",
    "--restrict-filenames",
    # Em playlists, cria uma subpasta com o nome da playlist e numera os itens.
    "-o", os.path.join(destino, "%(playlist_title|)s", "%(playlist_index&{}-|)s%(title)s.%(ext)s"),
    # Imprime em stdout o caminho final de cada arquivo concluído.
    "--print", "after_move:filepath",
    "--no-simulate",
]

if formato == "audio":
    cmd += ["-x", "--audio-format", "mp3"]
else:
    altura = {"1080p": 1080, "720p": 720, "480p": 480}.get(qualidade)
    if altura:
        cmd += ["-f", f"bestvideo[height<={altura}]+bestaudio/best[height<={altura}]"]
    if shutil.which("ffmpeg"):
        cmd += ["--merge-output-format", "mp4"]

if max_itens:
    cmd += ["--playlist-items", f"1:{int(max_itens)}"]

if legendas:
    cmd += ["--write-subs", "--write-auto-subs", "--sub-langs", "pt.*,en.*", "--convert-subs", "srt"]

cmd.append(url)

print(f"[baixar_video_youtube] executando: {' '.join(cmd)}", file=sys.stderr)
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=sys.stderr, text=True)

arquivos = []
for line in proc.stdout:
    line = line.strip()
    if line:
        arquivos.append(os.path.relpath(line, root))
        print(f"[baixar_video_youtube] concluído: {arquivos[-1]}", file=sys.stderr)

codigo = proc.wait()
resultado = {
    "url": url,
    "formato": formato,
    "destino": destino_rel,
    "arquivos": arquivos,
    "total": len(arquivos),
}
if codigo != 0 and not arquivos:
    resultado["erro"] = f"yt-dlp terminou com código {codigo}; veja os logs para detalhes"
elif codigo != 0:
    resultado["aviso"] = f"download parcial: yt-dlp terminou com código {codigo}"

print(json.dumps(resultado, ensure_ascii=False))
