"""Ferramenta de exemplo — envio de e-mail via SMTP.

Entrada (stdin): {"arguments": {"to": [...], "subject": "...", "body": "...", "body_html": "..."}}
Saída (stdout): JSON com o resultado do envio. Logs curtos vão para stderr.

A configuração do servidor é fixa nas constantes abaixo. Futuramente isso pode
migrar para um cofre de variáveis globais do pleiades-harness.
"""

from __future__ import annotations

import json
import re
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

TOOL_NAME = "send_email"

# --- Configuração SMTP (hardcoded por enquanto) -----------------------------
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587           # 587 = STARTTLS; 465 = SSL direto
SMTP_USE_SSL = False      # True para porta 465
SMTP_USER = "seu-usuario@gmail.com"
SMTP_PASSWORD = "sua-senha-de-app"   # para Gmail, use uma senha de app
FROM_NAME = "Pleiades Harness"
FROM_EMAIL = SMTP_USER
# -----------------------------------------------------------------------------

MAX_RECIPIENTS = 10
MAX_SUBJECT_LEN = 300
MAX_BODY_LEN = 100_000
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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

    return {
        "to": [address.strip() for address in to],
        "subject": subject.strip(),
        "body": body,
        "body_html": body_html,
    }, None


def build_message(config: dict) -> MIMEMultipart:
    message = MIMEMultipart("alternative")
    message["From"] = formataddr((FROM_NAME, FROM_EMAIL))
    message["To"] = ", ".join(config["to"])
    message["Subject"] = config["subject"]
    message.attach(MIMEText(config["body"], "plain", "utf-8"))
    if config["body_html"]:
        message.attach(MIMEText(config["body_html"], "html", "utf-8"))
    return message


def send(config: dict) -> dict:
    message = build_message(config)
    try:
        if SMTP_USE_SSL:
            server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30)
        else:
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30)
            server.starttls()
        with server:
            if SMTP_USER and SMTP_PASSWORD:
                server.login(SMTP_USER, SMTP_PASSWORD)
            refused = server.sendmail(FROM_EMAIL, config["to"], message.as_string())
    except smtplib.SMTPAuthenticationError:
        return fail("Falha de autenticação no servidor SMTP. Verifique SMTP_USER e SMTP_PASSWORD em run.py.")
    except smtplib.SMTPException as exc:
        return fail(f"Erro SMTP ao enviar o e-mail: {exc}")
    except OSError as exc:
        return fail(f"Falha de conexão com {SMTP_HOST}:{SMTP_PORT}: {exc}")

    delivered = [address for address in config["to"] if address not in refused]
    if refused:
        return result(
            len(delivered) > 0,
            f"E-mail enviado para {len(delivered)} destinatário(s); {len(refused)} recusado(s) pelo servidor.",
            {"delivered": delivered, "refused": sorted(refused)},
        )
    return result(
        True,
        f"E-mail \"{config['subject']}\" enviado com sucesso para {', '.join(delivered)}.",
        {"delivered": delivered, "refused": []},
    )


def main() -> int:
    config, fatal = load_arguments()
    if fatal is not None:
        print(json.dumps(fatal, ensure_ascii=False))
        return 0

    print(f"[{TOOL_NAME}] enviando para {len(config['to'])} destinatário(s) via {SMTP_HOST}", file=sys.stderr)
    print(json.dumps(send(config), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
