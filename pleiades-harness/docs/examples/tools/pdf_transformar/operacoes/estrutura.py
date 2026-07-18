"""Operações estruturais: juntar, dividir, extrair_paginas, reordenar,
rotacionar, recortar e metadados."""

from __future__ import annotations

import os

from comum import (FerramentaErro, abrir_pdf, parse_paginas, resolver,
                   resolver_saida, resultado)


def _gravar(writer, caminho_abs: str) -> None:
    with open(caminho_abs, "wb") as f:
        writer.write(f)


def juntar(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    entradas = args.get("entradas") or []
    if len(entradas) < 2:
        raise FerramentaErro("juntar exige pelo menos 2 arquivos em 'entradas'.")
    writer = PdfWriter()
    total = 0
    for rel in entradas:
        reader = abrir_pdf(resolver(ws, rel, deve_existir=True), args.get("senha"))
        writer.append(reader)
        total += len(reader.pages)
    args_saida = dict(args, entrada=entradas[0])
    saida_abs, saida_rel = resolver_saida(ws, args_saida, "juntado")
    _gravar(writer, saida_abs)
    return resultado("juntar", saida_rel, [saida_rel], paginas=total)


def dividir(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    total = len(reader.pages)
    modo = args.get("modo", "por_pagina")
    if modo == "em_partes":
        tamanho = args.get("tamanho_parte")
        if not tamanho:
            raise FerramentaErro("dividir com modo em_partes exige 'tamanho_parte'.")
    else:
        tamanho = 1
    base = os.path.splitext(args["entrada"])[0]
    dir_rel = args.get("saida") or f"{base}_dividido"
    dir_abs = resolver(ws, dir_rel)
    if os.path.exists(dir_abs):
        raise FerramentaErro(f"O diretório de saída já existe: {dir_rel}.")
    os.makedirs(dir_abs)
    nome = os.path.basename(base)
    arquivos = []
    for inicio in range(0, total, tamanho):
        writer = PdfWriter()
        for i in range(inicio, min(inicio + tamanho, total)):
            writer.add_page(reader.pages[i])
        rel = f"{dir_rel}/{nome}_p{inicio + 1:03d}.pdf"
        _gravar(writer, os.path.join(dir_abs, os.path.basename(rel)))
        arquivos.append(rel)
    return resultado("dividir", dir_rel, arquivos, paginas=total)


def extrair_paginas(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    if not args.get("paginas"):
        raise FerramentaErro("extrair_paginas exige o parâmetro 'paginas'.")
    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    indices = parse_paginas(args["paginas"], len(reader.pages))
    writer = PdfWriter()
    for i in indices:
        writer.add_page(reader.pages[i])
    saida_abs, saida_rel = resolver_saida(ws, args, "extraido")
    _gravar(writer, saida_abs)
    return resultado("extrair_paginas", saida_rel, [saida_rel], paginas=len(indices))


def reordenar(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    if not args.get("nova_ordem"):
        raise FerramentaErro("reordenar exige o parâmetro 'nova_ordem' (ex.: \"3,1,2\").")
    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    total = len(reader.pages)
    indices = parse_paginas(args["nova_ordem"], total)
    writer = PdfWriter()
    for i in indices:
        writer.add_page(reader.pages[i])
    saida_abs, saida_rel = resolver_saida(ws, args, "reordenado")
    _gravar(writer, saida_abs)
    avisos = []
    descartadas = total - len(set(indices))
    if descartadas > 0:
        avisos.append(f"{descartadas} página(s) omitida(s) em nova_ordem foram descartadas.")
    return resultado("reordenar", saida_rel, [saida_rel], paginas=len(indices), avisos=avisos)


def rotacionar(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    angulo = args.get("angulo")
    if angulo not in (90, 180, 270):
        raise FerramentaErro("rotacionar exige 'angulo' de 90, 180 ou 270 graus.")
    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    total = len(reader.pages)
    alvo = set(parse_paginas(args["paginas"], total)) if args.get("paginas") else set(range(total))
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        if i in alvo:
            page.rotate(angulo)
        writer.add_page(page)
    saida_abs, saida_rel = resolver_saida(ws, args, "rotacionado")
    _gravar(writer, saida_abs)
    return resultado("rotacionar", saida_rel, [saida_rel], paginas=total)


def recortar(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    margens = args.get("margens") or {}
    if not any(margens.get(k) for k in ("topo", "base", "esquerda", "direita")):
        raise FerramentaErro("recortar exige 'margens' com ao menos uma borda > 0 (em pontos).")
    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    total = len(reader.pages)
    alvo = set(parse_paginas(args["paginas"], total)) if args.get("paginas") else set(range(total))
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        if i in alvo:
            box = page.cropbox
            nova_esq = float(box.left) + float(margens.get("esquerda", 0))
            nova_dir = float(box.right) - float(margens.get("direita", 0))
            nova_base = float(box.bottom) + float(margens.get("base", 0))
            novo_topo = float(box.top) - float(margens.get("topo", 0))
            if nova_esq >= nova_dir or nova_base >= novo_topo:
                raise FerramentaErro(
                    f"As margens de recorte eliminam toda a página {i + 1} "
                    f"({float(box.width):.0f}x{float(box.height):.0f} pt)."
                )
            page.cropbox.lower_left = (nova_esq, nova_base)
            page.cropbox.upper_right = (nova_dir, novo_topo)
        writer.add_page(page)
    saida_abs, saida_rel = resolver_saida(ws, args, "recortado")
    _gravar(writer, saida_abs)
    return resultado("recortar", saida_rel, [saida_rel], paginas=total)


def metadados(args: dict, ws: str) -> dict:
    from pypdf import PdfWriter

    campos = {"titulo": "/Title", "autor": "/Author", "assunto": "/Subject",
              "palavras_chave": "/Keywords"}
    fornecidos = {chave: args[chave] for chave in campos if chave in args}
    if not fornecidos:
        raise FerramentaErro("metadados exige ao menos um campo: titulo, autor, assunto ou palavras_chave.")
    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    writer = PdfWriter()
    writer.append(reader)
    atuais = {k: str(v) for k, v in (reader.metadata or {}).items()}
    for chave, nome_pdf in campos.items():
        if chave in fornecidos:
            atuais[nome_pdf] = fornecidos[chave]
    writer.add_metadata({k: v for k, v in atuais.items() if v != ""})
    saida_abs, saida_rel = resolver_saida(ws, args, "metadados")
    _gravar(writer, saida_abs)
    return resultado("metadados", saida_rel, [saida_rel], paginas=len(reader.pages),
                     detalhes={"campos_alterados": sorted(fornecidos)})
