"""Ferramenta de exemplo — envio de e-mail via SMTP com imagens embutidas.

Entrada (stdin): {"arguments": {"to": [...], "subject": "...", "body": "...",
                  "body_html": "...", "images": [{"path": "...", "cid": "..."}],
                  "attachments": ["caminho/relativo.pdf", ...]},
                  "workspace_root": "...",
                  "config": {"smtp_host": ..., "smtp_port": ..., "smtp_use_ssl": ...,
                             "smtp_user": ..., "from_name": ...}}
Saída (stdout): JSON com o resultado do envio. Logs curtos vão para stderr.

O corpo HTML deve ser responsivo e visualmente bem cuidado (ver tool.json).
Imagens são embutidas como partes MIME e referenciadas no HTML via src="cid:...";
attachments são anexos convencionais (multipart/mixed), qualquer formato.

Configuração (F7): os campos comuns chegam em payload["config"] (defaults do
manifesto + valores da aba Ferramentas); a senha, por ser campo `secret`, chega
via env PLEIADES_TOOL_SEND_EMAIL_SMTP_PASSWORD — nunca em texto plano no pacote.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import smtplib
import sys
from email import encoders
from email.mime.base import MIMEBase
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path

TOOL_NAME = "send_email"
PASSWORD_ENV = "PLEIADES_TOOL_SEND_EMAIL_SMTP_PASSWORD"

MAX_RECIPIENTS = 10
MAX_SUBJECT_LEN = 300
MAX_BODY_LEN = 100_000
MAX_IMAGES = 10
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB por imagem
MAX_ATTACHMENTS = 10
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB por anexo
MAX_TOTAL_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 25 MB somados (limite comum de SMTP)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
IMAGE_SUBTYPES = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".gif": "gif",
    ".webp": "webp",
}


def result(ok: bool, message: str, extra: dict | None = None) -> dict:
    payload = {
        "tool": TOOL_NAME,
        "ok": ok,
        "model_text": message,
    }
    if extra:
        payload.update(extra)
    return payload


def fail(message: str) -> dict:
    return result(False, message)


def load_smtp_config(payload: dict):
    """Monta a configuração SMTP a partir de payload["config"] + env do segredo.

    Campos required faltantes normalmente impedem a ferramenta de entrar no turno
    (o harness a exclui do registro), mas validamos de novo aqui para dar mensagem
    clara se o pacote rodar fora do harness ou com registro antigo.
    """
    raw = payload.get("config") if isinstance(payload, dict) else None
    raw = raw if isinstance(raw, dict) else {}

    host = str(raw.get("smtp_host") or "").strip()
    user = str(raw.get("smtp_user") or "").strip()
    password = (os.environ.get(PASSWORD_ENV) or "").strip()
    if not host or not user or not password:
        missing = [
            label
            for present, label in ((host, "servidor"), (user, "usuário"), (password, "senha"))
            if not present
        ]
        return None, fail(
            f"Configuração SMTP incompleta ({', '.join(missing)}). "
            "Peça ao usuário para completar em Skills & Ferramentas → Ferramentas → send_email → Configurar."
        )

    try:
        port = int(raw.get("smtp_port") or 587)
    except (TypeError, ValueError):
        return None, fail("smtp_port inválido na configuração — use um número (ex.: 587).")

    return {
        "host": host,
        "port": port,
        "use_ssl": bool(raw.get("smtp_use_ssl") or False),
        "user": user,
        "password": password,
        "from_name": str(raw.get("from_name") or "Pleiades Desktop"),
        "from_email": user,
    }, None


def is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def load_arguments():
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return None, fail("A entrada via stdin não é JSON válido.")

    args = payload.get("arguments") if isinstance(payload, dict) else None
    if not isinstance(args, dict):
        return None, fail("O campo arguments deve ser um objeto.")

    to = args.get("to")
    subject = args.get("subject")
    body = args.get("body")
    body_html = args.get("body_html")
    images = args.get("images") or []
    attachments = args.get("attachments") or []
    workspace_root = payload.get("workspace_root")

    if not isinstance(to, list) or not to:
        return None, fail("O argumento to deve ser uma lista com pelo menos um endereço.")
    if len(to) > MAX_RECIPIENTS:
        return None, fail(f"No máximo {MAX_RECIPIENTS} destinatários por envio.")
    for address in to:
        if not isinstance(address, str) or not EMAIL_RE.match(address.strip()):
            return None, fail(f"Endereço de e-mail inválido: {address!r}.")

    if not isinstance(subject, str) or not subject.strip():
        return None, fail("O argumento subject é obrigatório.")
    if len(subject) > MAX_SUBJECT_LEN:
        return None, fail(f"O assunto excede {MAX_SUBJECT_LEN} caracteres.")

    if not isinstance(body, str) or not body.strip():
        return None, fail("O argumento body é obrigatório.")
    if len(body) > MAX_BODY_LEN:
        return None, fail(f"O corpo excede {MAX_BODY_LEN} caracteres.")

    if body_html is not None:
        if not isinstance(body_html, str):
            return None, fail("O argumento body_html deve ser uma string.")
        if len(body_html) > MAX_BODY_LEN:
            return None, fail(f"O corpo HTML excede {MAX_BODY_LEN} caracteres.")

    if not isinstance(images, list):
        return None, fail("O argumento images deve ser uma lista.")
    if len(images) > MAX_IMAGES:
        return None, fail(f"No máximo {MAX_IMAGES} imagens por envio.")
    if images and not body_html:
        return None, fail("Imagens embutidas exigem body_html referenciando-as via src=\"cid:...\".")

    if not isinstance(attachments, list):
        return None, fail("O argumento attachments deve ser uma lista de caminhos.")
    if len(attachments) > MAX_ATTACHMENTS:
        return None, fail(f"No máximo {MAX_ATTACHMENTS} anexos por envio.")

    loaded_images, error = load_images(images, body_html, workspace_root)
    if error is not None:
        return None, error

    loaded_attachments, error = load_attachments(attachments, workspace_root)
    if error is not None:
        return None, error

    smtp_config, error = load_smtp_config(payload)
    if error is not None:
        return None, error

    return {
        "to": [address.strip() for address in to],
        "subject": subject.strip(),
        "body": body,
        "body_html": body_html,
        "images": loaded_images,
        "attachments": loaded_attachments,
        "smtp": smtp_config,
    }, None


def load_images(images, body_html, workspace_root):
    if not images:
        return [], None
    if not isinstance(workspace_root, str) or not workspace_root.strip():
        return None, fail("O campo workspace_root é obrigatório quando há imagens.")

    try:
        workspace = Path(workspace_root).expanduser().resolve()
    except OSError as exc:
        return None, fail(f"Falha ao resolver o workspace: {exc}")

    loaded = []
    seen_cids = set()
    for item in images:
        if not isinstance(item, dict):
            return None, fail("Cada item de images deve ser um objeto com path e cid.")
        path_value = item.get("path")
        cid = item.get("cid")

        if not isinstance(cid, str) or not CID_RE.match(cid):
            return None, fail(f"cid inválido: {cid!r}. Use apenas letras, números, hífen e sublinhado.")
        if cid in seen_cids:
            return None, fail(f"cid duplicado: {cid}.")
        seen_cids.add(cid)

        if not isinstance(path_value, str) or not path_value.strip():
            return None, fail("Cada imagem deve ter um path não vazio.")
        candidate = Path(path_value)
        try:
            resolved = (candidate if candidate.is_absolute() else workspace / candidate).resolve()
        except OSError as exc:
            return None, fail(f"Falha ao resolver o caminho da imagem {path_value!r}: {exc}")
        if not is_within(resolved, workspace):
            return None, fail(f"A imagem {path_value!r} resolve fora do workspace.")
        if not resolved.is_file():
            return None, fail(f"Imagem não encontrada: {path_value!r}.")

        subtype = IMAGE_SUBTYPES.get(resolved.suffix.lower())
        if subtype is None:
            return None, fail(f"Formato não suportado em {path_value!r}. Use png, jpg, gif ou webp.")

        if resolved.stat().st_size > MAX_IMAGE_BYTES:
            return None, fail(f"A imagem {path_value!r} excede {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")

        try:
            data = resolved.read_bytes()
        except OSError as exc:
            return None, fail(f"Falha ao ler a imagem {path_value!r}: {exc}")

        if f"cid:{cid}" not in body_html:
            return None, fail(f"O body_html não referencia a imagem cid:{cid}. Adicione <img src=\"cid:{cid}\"> ao HTML.")

        loaded.append({"cid": cid, "subtype": subtype, "data": data, "filename": resolved.name})

    return loaded, None


def load_attachments(attachments, workspace_root):
    if not attachments:
        return [], None
    if not isinstance(workspace_root, str) or not workspace_root.strip():
        return None, fail("O campo workspace_root é obrigatório quando há anexos.")

    try:
        workspace = Path(workspace_root).expanduser().resolve()
    except OSError as exc:
        return None, fail(f"Falha ao resolver o workspace: {exc}")

    loaded = []
    total_bytes = 0
    for path_value in attachments:
        if not isinstance(path_value, str) or not path_value.strip():
            return None, fail("Cada anexo deve ser um caminho não vazio.")
        candidate = Path(path_value)
        try:
            resolved = (candidate if candidate.is_absolute() else workspace / candidate).resolve()
        except OSError as exc:
            return None, fail(f"Falha ao resolver o caminho do anexo {path_value!r}: {exc}")
        if not is_within(resolved, workspace):
            return None, fail(f"O anexo {path_value!r} resolve fora do workspace.")
        if not resolved.is_file():
            return None, fail(f"Anexo não encontrado: {path_value!r}.")

        size = resolved.stat().st_size
        if size > MAX_ATTACHMENT_BYTES:
            return None, fail(f"O anexo {path_value!r} excede {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.")
        total_bytes += size
        if total_bytes > MAX_TOTAL_ATTACHMENT_BYTES:
            return None, fail(
                f"Os anexos somados excedem {MAX_TOTAL_ATTACHMENT_BYTES // (1024 * 1024)} MB. Envie menos arquivos por e-mail."
            )

        try:
            data = resolved.read_bytes()
        except OSError as exc:
            return None, fail(f"Falha ao ler o anexo {path_value!r}: {exc}")

        mime_type, _ = mimetypes.guess_type(resolved.name)
        maintype, _, subtype = (mime_type or "application/octet-stream").partition("/")
        loaded.append({"filename": resolved.name, "maintype": maintype, "subtype": subtype, "data": data})

    return loaded, None


def build_message(config: dict):
    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(config["body"], "plain", "utf-8"))
    if config["body_html"]:
        alternative.attach(MIMEText(config["body_html"], "html", "utf-8"))

    if config["images"]:
        body_part = MIMEMultipart("related")
        body_part.attach(alternative)
        for image in config["images"]:
            part = MIMEImage(image["data"], _subtype=image["subtype"])
            part.add_header("Content-ID", f"<{image['cid']}>")
            part.add_header("Content-Disposition", "inline", filename=image["filename"])
            body_part.attach(part)
    else:
        body_part = alternative

    if config["attachments"]:
        message = MIMEMultipart("mixed")
        message.attach(body_part)
        for attachment in config["attachments"]:
            part = MIMEBase(attachment["maintype"], attachment["subtype"])
            part.set_payload(attachment["data"])
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=attachment["filename"])
            message.attach(part)
    else:
        message = body_part

    message["From"] = formataddr((config["smtp"]["from_name"], config["smtp"]["from_email"]))
    message["To"] = ", ".join(config["to"])
    message["Subject"] = config["subject"]
    return message


def send(config: dict) -> dict:
    smtp = config["smtp"]
    message = build_message(config)
    try:
        if smtp["use_ssl"]:
            server = smtplib.SMTP_SSL(smtp["host"], smtp["port"], timeout=30)
        else:
            server = smtplib.SMTP(smtp["host"], smtp["port"], timeout=30)
            server.starttls()
        with server:
            server.login(smtp["user"], smtp["password"])
            refused = server.sendmail(smtp["from_email"], config["to"], message.as_string())
    except smtplib.SMTPAuthenticationError:
        return fail(
            "Falha de autenticação no servidor SMTP. Peça ao usuário para conferir usuário e senha "
            "em Skills & Ferramentas → Ferramentas → send_email → Configurar."
        )
    except smtplib.SMTPException as exc:
        return fail(f"Erro SMTP ao enviar o e-mail: {exc}")
    except OSError as exc:
        return fail(f"Falha de conexão com {smtp['host']}:{smtp['port']}: {exc}")

    delivered = [address for address in config["to"] if address not in refused]
    embedded = [image["cid"] for image in config["images"]]
    attached = [attachment["filename"] for attachment in config["attachments"]]
    attached_note = f" com {len(attached)} anexo(s)" if attached else ""
    if refused:
        return result(
            len(delivered) > 0,
            f"E-mail enviado para {len(delivered)} destinatário(s){attached_note}; {len(refused)} recusado(s) pelo servidor.",
            {"delivered": delivered, "refused": sorted(refused), "embedded_images": embedded, "attached_files": attached},
        )
    return result(
        True,
        f"E-mail \"{config['subject']}\" enviado com sucesso para {', '.join(delivered)}{attached_note}.",
        {"delivered": delivered, "refused": [], "embedded_images": embedded, "attached_files": attached},
    )


def main() -> int:
    config, fatal = load_arguments()
    if fatal is not None:
        print(json.dumps(fatal, ensure_ascii=False))
        return 0

    print(
        f"[{TOOL_NAME}] enviando para {len(config['to'])} destinatário(s) "
        f"com {len(config['images'])} imagem(ns) e {len(config['attachments'])} anexo(s) via {config['smtp']['host']}",
        file=sys.stderr,
    )
    print(json.dumps(send(config), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
