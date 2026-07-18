"""Helpers compartilhados pelas operações de pdf_transformar."""

from __future__ import annotations

import os
import re
import shutil


class FerramentaErro(Exception):
    """Erro com mensagem acionável para o usuário/modelo."""


def resolver(workspace_root: str, caminho: str, deve_existir: bool = False) -> str:
    """Resolve um caminho relativo ao workspace, bloqueando escapes."""
    if not caminho:
        raise FerramentaErro("Caminho vazio.")
    absoluto = os.path.realpath(os.path.join(workspace_root, caminho))
    raiz = os.path.realpath(workspace_root)
    if absoluto != raiz and not absoluto.startswith(raiz + os.sep):
        raise FerramentaErro(f"Caminho fora do workspace: {caminho}")
    if deve_existir and not os.path.exists(absoluto):
        raise FerramentaErro(f"Arquivo não encontrado no workspace: {caminho}")
    return absoluto


def resolver_saida(workspace_root: str, args: dict, sufixo: str, ext: str = "pdf") -> tuple[str, str]:
    """Devolve (caminho absoluto, caminho relativo) da saída, garantindo que não
    sobrescreve nada. Padrão: <entrada sem ext>_<sufixo>.<ext>."""
    rel = args.get("saida")
    if not rel:
        base = os.path.splitext(args.get("entrada") or args["entradas"][0])[0]
        rel = f"{base}_{sufixo}.{ext}"
    absoluto = resolver(workspace_root, rel)
    entrada = args.get("entrada")
    if entrada and os.path.realpath(resolver(workspace_root, entrada)) == absoluto:
        raise FerramentaErro("A saída não pode ser igual à entrada — escolha outro nome em 'saida'.")
    if os.path.exists(absoluto):
        raise FerramentaErro(f"O arquivo de saída já existe: {rel}. Escolha outro nome em 'saida'.")
    os.makedirs(os.path.dirname(absoluto), exist_ok=True)
    return absoluto, rel


def parse_paginas(spec: str, total: int) -> list[int]:
    """Converte "1-3,7,10-" (1-based) em índices 0-based ordenados na ordem dada.

    Aceita "n", "a-b", "a-" (até o fim) e "-b" (do início)."""
    indices: list[int] = []
    for parte in [p.strip() for p in spec.split(",") if p.strip()]:
        m = re.fullmatch(r"(\d+)?\s*-\s*(\d+)?", parte)
        if m and (m.group(1) or m.group(2)) and "-" in parte:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else total
        elif parte.isdigit():
            a = b = int(parte)
        else:
            raise FerramentaErro(f"Intervalo de páginas inválido: '{parte}' (use ex.: \"1-3,7,10-\").")
        if a < 1 or b > total or a > b:
            raise FerramentaErro(
                f"Intervalo '{parte}' fora do documento (o PDF tem {total} página(s))."
            )
        indices.extend(range(a - 1, b))
    if not indices:
        raise FerramentaErro("Nenhuma página selecionada em 'paginas'.")
    return indices


def abrir_pdf(caminho_abs: str, senha: str | None):
    """Abre um PDF com pypdf, tratando proteção por senha com mensagens claras."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(caminho_abs)
    except PdfReadError as exc:
        raise FerramentaErro(f"PDF inválido ou corrompido: {exc}") from exc
    if reader.is_encrypted:
        if not senha:
            raise FerramentaErro("O PDF é protegido por senha — informe o parâmetro 'senha'.")
        if not reader.decrypt(senha):
            raise FerramentaErro("Senha incorreta para o PDF de entrada.")
    return reader


def exigir_binario(nome: str, pacote_brew: str) -> str:
    caminho = shutil.which(nome)
    if not caminho:
        raise FerramentaErro(
            f"O binário '{nome}' não está no PATH. Instale com: brew install {pacote_brew}"
        )
    return caminho


def resultado(operacao: str, saida_rel, arquivos: list[str], paginas: int | None = None,
              detalhes: dict | None = None, avisos: list[str] | None = None) -> dict:
    out = {
        "ok": True,
        "operacao": operacao,
        "saida": saida_rel,
        "arquivos_gerados": arquivos,
        "avisos": avisos or [],
    }
    if paginas is not None:
        out["paginas"] = paginas
    if detalhes:
        out["detalhes"] = detalhes
    return out
