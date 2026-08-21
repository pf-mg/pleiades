"""Ferramenta de exemplo — geração de imagem via OpenRouter (Nano Banana 2).

Entrada (stdin): {"arguments": {"prompt": "...", "nome_arquivo": "..."},
                  "workspace_root": "..."}
Saída (stdout): envelope {"model_text": ..., "artifact": {...}} — o shim manda só
model_text ao modelo; o artefato (kind "image") vai à UI virar um ImageCard.
Logs curtos vão para stderr (aparecem ao vivo no card da tool call).

A chave do OpenRouter chega via env PLEIADES_OPENROUTER_API_KEY, repassada pelo
harness a partir da chave configurada em Ajustes (auth.json isolado do Pi).
Erros "esperados" (sem chave, offline, sem créditos, modelo indisponível) retornam
exit 0 com model_text explicativo, para o modelo responder ao usuário com clareza.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TOOL_NAME = "gerar_imagem"

# --- Configuração ------------------------------------------------------------
# Nano Banana 2 = Gemini 3 Pro Image. Troque o slug para usar outro modelo de
# imagem do OpenRouter (ex.: "google/gemini-2.5-flash-image" = Nano Banana 1).
MODEL = "google/gemini-3-pro-image-preview"
API_URL = "https://openrouter.ai/api/v1/chat/completions"
OUTPUT_DIR = "generated"
REQUEST_TIMEOUT_SECONDS = 150
MAX_PROMPT_LEN = 4_000
MAX_IMAGE_BYTES = 12 * 1024 * 1024  # limite de sanidade para o PNG decodificado
# ------------------------------------------------------------------------------

SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def envelope(message: str, artifact: dict | None = None) -> dict:
    payload: dict = {"tool": TOOL_NAME, "model_text": message}
    if artifact is not None:
        payload["artifact"] = artifact
    return payload


def emit(payload: dict) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def log(message: str) -> None:
    print(f"[{TOOL_NAME}] {message}", file=sys.stderr)


def slugify(text: str) -> str:
    slug = SLUG_RE.sub("-", text.lower().strip()).strip("-")[:48]
    return slug or "imagem"


def load_arguments() -> tuple[dict | None, dict | None]:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return None, envelope("A entrada via stdin não é JSON válido.")

    args = payload.get("arguments") if isinstance(payload, dict) else None
    if not isinstance(args, dict):
        return None, envelope("O campo arguments deve ser um objeto.")

    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return None, envelope("O argumento prompt é obrigatório.")
    if len(prompt) > MAX_PROMPT_LEN:
        return None, envelope(f"O prompt excede {MAX_PROMPT_LEN} caracteres.")

    nome = args.get("nome_arquivo")
    if nome is not None and not isinstance(nome, str):
        return None, envelope("O argumento nome_arquivo deve ser uma string.")

    workspace_root = payload.get("workspace_root")
    if not isinstance(workspace_root, str) or not workspace_root.strip():
        return None, envelope("O campo workspace_root é obrigatório.")

    return {
        "prompt": prompt.strip(),
        "nome_arquivo": (nome or "").strip(),
        "workspace_root": workspace_root,
    }, None


def request_image(prompt: str, api_key: str) -> tuple[dict | None, dict | None]:
    """Chama o OpenRouter. Retorna (resposta, None) ou (None, envelope de erro).

    Uma única chamada cobre os preflights: erro de rede → offline; 401 → chave
    inválida; 402 → sem créditos; 404 → modelo indisponível no OpenRouter.
    """
    body = json.dumps(
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "modalities": ["image", "text"],
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        API_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://pleiades.local/harness",
            "X-Title": "PLEIADES Desktop",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.load(response), None
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            detail = (json.loads(raw).get("error") or {}).get("message") or raw[:300]
        except Exception:  # noqa: BLE001 — corpo de erro é best-effort
            pass
        if exc.code == 401:
            return None, envelope(
                "A chave do OpenRouter foi recusada (401). Peça ao usuário para conferir a chave em Ajustes."
            )
        if exc.code == 402:
            return None, envelope(
                "A conta do OpenRouter está sem créditos para gerar a imagem (402). "
                "Peça ao usuário para verificar o saldo em openrouter.ai."
            )
        if exc.code == 404:
            return None, envelope(
                f'O modelo de imagem "{MODEL}" não está disponível no OpenRouter (404). '
                "O slug pode ter mudado; verifique openrouter.ai/models."
            )
        return None, envelope(f"O OpenRouter retornou HTTP {exc.code}: {detail or 'sem detalhes'}.")
    except urllib.error.URLError as exc:
        return None, envelope(
            f"Não foi possível conectar ao OpenRouter ({exc.reason}). "
            "Provavelmente estamos offline — peça ao usuário para verificar a conexão."
        )
    except TimeoutError:
        return None, envelope(f"O OpenRouter não respondeu em {REQUEST_TIMEOUT_SECONDS}s. Tente novamente.")


def extract_image_data_url(response: dict) -> str | None:
    """Localiza a data URL da imagem na resposta (formato de saída de imagem do OpenRouter)."""
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        return None
    images = message.get("images")
    if isinstance(images, list):
        for item in images:
            url = (item.get("image_url") or {}).get("url") if isinstance(item, dict) else None
            if isinstance(url, str) and url.startswith("data:image/"):
                return url
    # Fallback: alguns provedores devolvem partes tipadas em content.
    content = message.get("content")
    if isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                continue
            url = (part.get("image_url") or {}).get("url")
            if isinstance(url, str) and url.startswith("data:image/"):
                return url
    return None


def save_image(data_url: str, workspace_root: str, nome_arquivo: str, prompt: str) -> tuple[dict | None, dict | None]:
    """Decodifica a data URL e grava o PNG em generated/. Retorna ({relative_path}, None) ou erro."""
    try:
        header, encoded = data_url.split(",", 1)
    except ValueError:
        return None, envelope("O OpenRouter retornou uma imagem em formato inesperado (data URL malformada).")
    extension = "png"
    match = re.match(r"^data:image/(\w+)", header)
    if match:
        extension = {"jpeg": "jpg"}.get(match.group(1), match.group(1))
    try:
        data = base64.b64decode(encoded)
    except Exception:  # noqa: BLE001
        return None, envelope("Falha ao decodificar a imagem retornada (base64 inválido).")
    if len(data) > MAX_IMAGE_BYTES:
        return None, envelope(f"A imagem retornada excede {MAX_IMAGE_BYTES // (1024 * 1024)} MB — descartada.")

    workspace = Path(workspace_root).expanduser().resolve()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    slug = slugify(nome_arquivo or prompt)
    relative_path = f"{OUTPUT_DIR}/img-{stamp}-{slug}.{extension}"
    target = workspace / OUTPUT_DIR / f"img-{stamp}-{slug}.{extension}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    except OSError as exc:
        return None, envelope(f"Falha ao gravar a imagem em {relative_path}: {exc}")
    return {"relative_path": relative_path, "bytes": len(data)}, None


def main() -> int:
    config, fatal = load_arguments()
    if fatal is not None:
        return emit(fatal)

    api_key = (os.environ.get("PLEIADES_OPENROUTER_API_KEY") or "").strip()
    if not api_key:
        return emit(
            envelope(
                "A chave do OpenRouter não está configurada. Peça ao usuário para configurá-la em "
                "Ajustes → OpenRouter e tente novamente."
            )
        )

    log(f"gerando imagem com {MODEL} (prompt de {len(config['prompt'])} caracteres)")
    response, error = request_image(config["prompt"], api_key)
    if error is not None:
        return emit(error)

    data_url = extract_image_data_url(response)
    if data_url is None:
        return emit(
            envelope(
                f'O modelo "{MODEL}" respondeu, mas sem imagem no resultado. '
                "Reformule o prompt (descreva explicitamente uma imagem) e tente de novo."
            )
        )

    saved, error = save_image(data_url, config["workspace_root"], config["nome_arquivo"], config["prompt"])
    if error is not None:
        return emit(error)

    log(f"imagem salva em {saved['relative_path']} ({saved['bytes']} bytes)")
    artifact = {
        "kind": "image",
        "artifact_id": f"img_{int(time.time() * 1000):x}",
        "relative_path": saved["relative_path"],
        "data_url": data_url,
        "prompt": config["prompt"],
        "model": MODEL,
    }
    message = (
        f"Imagem gerada com {MODEL} e salva em {saved['relative_path']} "
        f"({saved['bytes'] // 1024} KB). Ela já está sendo exibida na conversa."
    )
    return emit(envelope(message, artifact))


if __name__ == "__main__":
    sys.exit(main())
