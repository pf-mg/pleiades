"""Ferramenta de exemplo F7 — transcrição com marcação de tempo (legenda) via Whisper local.

Entrada (stdin): {"arguments": {"arquivo": "audio/entrevista.m4a", "idioma": "pt",
                  "formato": "srt", "granularidade": "segmento", "modelo": "turbo",
                  "destino": "legendas", "initial_prompt": "..."},
                  "workspace_root": "..."}
Saída (stdout): JSON com o arquivo gerado, o backend usado e um trecho inicial do texto.
Logs e progresso vão para stderr.

Backends (o mesmo modelo, dois runtimes — a escolha é automática):
  - macOS Apple Silicon  → mlx-whisper (GPU via Metal):  uv tool install mlx-whisper
  - Windows / Linux      → faster-whisper (CUDA ou CPU):  pip install faster-whisper

Ambos devolvem segmentos com start/end/text; a formatação de SRT/VTT é feita aqui, para
que a legenda saia idêntica em qualquer plataforma.

Requisitos: `ffmpeg` no PATH (normalização para wav 16 kHz mono) e um dos backends acima.
O modelo é baixado uma vez para o cache do HuggingFace; execuções seguintes são offline.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time

# ── Protocolo stdin ─────────────────────────────────────────────────────────────

payload = json.load(sys.stdin)
args = payload["arguments"]
root = os.path.realpath(payload["workspace_root"])


def falhar(erro, **extra):
    """Erro acionável no stdout e saída limpa (RF-020: nunca crashar o motor)."""
    print(json.dumps({"erro": erro, **extra}, ensure_ascii=False))
    sys.exit(0)


def dentro_do_workspace(caminho):
    """Contenção no workspace, tolerante a sistemas de arquivos case-insensitive."""
    alvo = os.path.normcase(os.path.realpath(caminho))
    base = os.path.normcase(root)
    return alvo == base or alvo.startswith(base + os.sep)


idioma = (args.get("idioma") or "pt").strip()
formato = args.get("formato") or "srt"
granularidade = args.get("granularidade") or "segmento"
modelo = args.get("modelo") or "turbo"
initial_prompt = args.get("initial_prompt") or None
por_palavra = granularidade == "palavra"

entrada = os.path.realpath(os.path.join(root, args["arquivo"]))
if not dentro_do_workspace(entrada):
    falhar("arquivo fora do workspace")
if not os.path.isfile(entrada):
    falhar(f"arquivo não encontrado: {args['arquivo']}")

destino_rel = args.get("destino")
destino = os.path.realpath(os.path.join(root, destino_rel)) if destino_rel else os.path.dirname(entrada)
if not dentro_do_workspace(destino):
    falhar("destino fora do workspace")
os.makedirs(destino, exist_ok=True)

if shutil.which("ffmpeg") is None:
    falhar(
        "ffmpeg não encontrado no PATH",
        como_instalar="macOS: brew install ffmpeg  |  Windows: winget install Gyan.FFmpeg  |  Linux: apt install ffmpeg",
    )

# ── Escolha do backend ──────────────────────────────────────────────────────────

MODELOS_MLX = {
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}
MODELOS_FASTER = {"turbo": "large-v3-turbo", "large-v3": "large-v3"}

INSTRUCOES_BACKEND = {
    "mlx": 'Apple Silicon: instale o backend com "pip install mlx-whisper" (ou "uv pip install mlx-whisper" no ambiente que o harness usa).',
    "faster": 'Instale o backend com "pip install faster-whisper".',
}


def escolher_backend():
    """mlx-whisper em Apple Silicon; faster-whisper no resto. Retorna (nome, modulo)."""
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        try:
            import mlx_whisper  # noqa: F401

            return "mlx", mlx_whisper
        except ImportError:
            print("[transcrever_audio] mlx-whisper ausente; tentando faster-whisper", file=sys.stderr)
    try:
        import faster_whisper  # noqa: F401

        return "faster", faster_whisper
    except ImportError:
        return None, None


backend, modulo = escolher_backend()
if backend is None:
    apple = platform.system() == "Darwin" and platform.machine() == "arm64"
    falhar(
        "nenhum backend de transcrição encontrado (mlx-whisper ou faster-whisper)",
        como_instalar=INSTRUCOES_BACKEND["mlx" if apple else "faster"],
        python_usado=sys.executable,
        observacao=(
            "Instale no MESMO Python que aparece em python_usado — é o interpretador que o harness executa."
            + (
                " No Windows a ferramenta ainda não roda: o motor invoca `python3`, que a instalação padrão do"
                " python.org não cria (ela instala `python.exe` e `py.exe`). Suporte pendente no harness."
                if platform.system() == "Windows"
                else ""
            )
        ),
    )

# ── Normalização do áudio ───────────────────────────────────────────────────────

tmp_dir = tempfile.mkdtemp(prefix="transcrever_audio_")
wav = os.path.join(tmp_dir, "audio.wav")
print("[transcrever_audio] normalizando áudio com ffmpeg → wav 16 kHz mono", file=sys.stderr)
proc = subprocess.run(
    ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", entrada, "-vn", "-ac", "1", "-ar", "16000", wav],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.PIPE,
    text=True,
)
if proc.returncode != 0 or not os.path.isfile(wav):
    shutil.rmtree(tmp_dir, ignore_errors=True)
    falhar(f"ffmpeg não conseguiu ler o arquivo: {(proc.stderr or '').strip()[:400]}")

# ── Transcrição ─────────────────────────────────────────────────────────────────


def erro_de_modelo(exc):
    """Distingue 'modelo não está em cache e não há rede' de falha genérica."""
    texto = f"{type(exc).__name__}: {exc}"
    pistas = ("connection", "network", "offline", "resolve", "timed out", "couldn't connect", "403", "404")
    if any(p in texto.lower() for p in pistas):
        nome = MODELOS_MLX[modelo] if backend == "mlx" else MODELOS_FASTER[modelo]
        falhar(
            "o modelo não está no cache local e a ferramenta roda sem acesso à rede",
            detalhe=texto[:400],
            como_resolver=(
                "Baixe o modelo uma vez fora do harness e repita a chamada. "
                + (
                    f'Ex.: mlx_whisper --model {nome} --language pt <um-audio-curto>'
                    if backend == "mlx"
                    else f'Ex.: python3 -c "from faster_whisper import WhisperModel; WhisperModel(\'{nome}\')"'
                )
            ),
        )
    falhar(f"falha na transcrição: {texto[:400]}")


inicio = time.monotonic()
lang_arg = None if idioma == "auto" else idioma
segmentos = []
idioma_detectado = idioma

try:
    if backend == "mlx":
        nome_modelo = MODELOS_MLX[modelo]
        print(f"[transcrever_audio] backend=mlx-whisper modelo={nome_modelo}", file=sys.stderr)
        resultado = modulo.transcribe(
            wav,
            path_or_hf_repo=nome_modelo,
            language=lang_arg,
            word_timestamps=por_palavra,
            initial_prompt=initial_prompt,
            verbose=None,
        )
        idioma_detectado = resultado.get("language") or idioma
        for seg in resultado.get("segments", []):
            segmentos.append(
                {
                    "start": float(seg["start"]),
                    "end": float(seg["end"]),
                    "text": (seg.get("text") or "").strip(),
                    "words": [
                        {"start": float(w["start"]), "end": float(w["end"]), "text": (w.get("word") or "").strip()}
                        for w in (seg.get("words") or [])
                    ],
                }
            )
    else:
        nome_modelo = MODELOS_FASTER[modelo]
        print(f"[transcrever_audio] backend=faster-whisper modelo={nome_modelo}", file=sys.stderr)
        wm = modulo.WhisperModel(nome_modelo, device="auto", compute_type="int8")
        iterador, info = wm.transcribe(
            wav,
            language=lang_arg,
            word_timestamps=por_palavra,
            initial_prompt=initial_prompt,
        )
        idioma_detectado = getattr(info, "language", None) or idioma
        for seg in iterador:  # gerador: a transcrição acontece aqui
            segmentos.append(
                {
                    "start": float(seg.start),
                    "end": float(seg.end),
                    "text": (seg.text or "").strip(),
                    "words": [
                        {"start": float(w.start), "end": float(w.end), "text": (w.word or "").strip()}
                        for w in (seg.words or [])
                    ],
                }
            )
except Exception as exc:  # noqa: BLE001 — qualquer falha vira JSON acionável
    shutil.rmtree(tmp_dir, ignore_errors=True)
    erro_de_modelo(exc)

shutil.rmtree(tmp_dir, ignore_errors=True)

if not segmentos:
    falhar("nenhuma fala reconhecida no arquivo (áudio silencioso ou apenas ruído?)")

# ── Formatação da saída ─────────────────────────────────────────────────────────


def cronometro(segundos, separador_ms):
    ms_total = int(round(segundos * 1000))
    h, resto = divmod(ms_total, 3_600_000)
    m, resto = divmod(resto, 60_000)
    s, ms = divmod(resto, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{separador_ms}{ms:03d}"


def cues():
    """Unidades de legenda: uma por palavra quando granularidade = palavra."""
    if por_palavra:
        for seg in segmentos:
            for w in seg["words"]:
                if w["text"]:
                    yield w["start"], w["end"], w["text"]
    else:
        for seg in segmentos:
            if seg["text"]:
                yield seg["start"], seg["end"], seg["text"]


def render_srt():
    partes = []
    for i, (ini, fim, texto) in enumerate(cues(), start=1):
        partes.append(f"{i}\n{cronometro(ini, ',')} --> {cronometro(fim, ',')}\n{texto}\n")
    return "\n".join(partes)


def render_vtt():
    partes = ["WEBVTT\n"]
    for ini, fim, texto in cues():
        partes.append(f"{cronometro(ini, '.')} --> {cronometro(fim, '.')}\n{texto}\n")
    return "\n".join(partes)


def render_json():
    return json.dumps(
        {"idioma": idioma_detectado, "granularidade": granularidade, "segmentos": segmentos},
        ensure_ascii=False,
        indent=2,
    )


def render_txt():
    return "\n".join(seg["text"] for seg in segmentos if seg["text"]) + "\n"


conteudo = {"srt": render_srt, "vtt": render_vtt, "json": render_json, "txt": render_txt}[formato]()

base = os.path.splitext(os.path.basename(entrada))[0]
saida = os.path.join(destino, f"{base}.{formato}")
with open(saida, "w", encoding="utf-8") as fh:
    fh.write(conteudo)

texto_completo = " ".join(seg["text"] for seg in segmentos if seg["text"])
print(
    json.dumps(
        {
            "arquivo": os.path.relpath(saida, root),
            "formato": formato,
            "granularidade": granularidade,
            "backend": "mlx-whisper" if backend == "mlx" else "faster-whisper",
            "modelo": nome_modelo,
            "idioma_detectado": idioma_detectado,
            "n_segmentos": len(segmentos),
            "duracao_audio_s": round(segmentos[-1]["end"], 2),
            "tempo_processamento_s": round(time.monotonic() - inicio, 1),
            "trecho_inicial": texto_completo[:600],
        },
        ensure_ascii=False,
    )
)
