"""Conversões: imagens_para_pdf (img2pdf) e pdf_para_imagens (pdftoppm/poppler)."""

from __future__ import annotations

import os
import subprocess

from comum import (FerramentaErro, abrir_pdf, exigir_binario, parse_paginas,
                   resolver, resolver_saida, resultado)


def imagens_para_pdf(args: dict, ws: str) -> dict:
    import img2pdf

    entradas = args.get("entradas") or []
    if not entradas:
        raise FerramentaErro("imagens_para_pdf exige 'entradas' com as imagens, na ordem desejada.")
    caminhos = [resolver(ws, rel, deve_existir=True) for rel in entradas]

    layout = None
    if args.get("tamanho_pagina") == "a4":
        a4 = (img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297))
        layout = img2pdf.get_layout_fun(a4)

    args_saida = dict(args, entrada=entradas[0])
    saida_abs, saida_rel = resolver_saida(ws, args_saida, "convertido")
    try:
        pdf_bytes = img2pdf.convert(caminhos, layout_fun=layout) if layout else img2pdf.convert(caminhos)
    except Exception as exc:
        raise FerramentaErro(
            f"Falha ao converter imagens (formatos aceitos: png/jpg/tiff/webp sem alpha): {exc}"
        ) from exc
    with open(saida_abs, "wb") as f:
        f.write(pdf_bytes)
    return resultado("imagens_para_pdf", saida_rel, [saida_rel], paginas=len(entradas))


def pdf_para_imagens(args: dict, ws: str) -> dict:
    pdftoppm = exigir_binario("pdftoppm", "poppler")
    entrada_abs = resolver(ws, args["entrada"], deve_existir=True)
    # valida senha/integridade e obtém o total de páginas antes de renderizar
    reader = abrir_pdf(entrada_abs, args.get("senha"))
    total = len(reader.pages)

    formato = args.get("formato_imagem", "png")
    dpi = int(args.get("dpi", 150))
    indices = parse_paginas(args["paginas"], total) if args.get("paginas") else list(range(total))

    dir_rel = args.get("saida") or f"{os.path.splitext(args['entrada'])[0]}_imagens"
    dir_abs = resolver(ws, dir_rel)
    if os.path.exists(dir_abs):
        raise FerramentaErro(f"O diretório de saída já existe: {dir_rel}.")
    os.makedirs(dir_abs)

    base = os.path.join(dir_abs, "pagina")
    flag = "-png" if formato == "png" else "-jpeg"
    comum = [pdftoppm, flag, "-r", str(dpi)]
    if args.get("senha"):
        comum += ["-upw", args["senha"]]
    # pdftoppm só aceita intervalos contíguos (-f/-l); para seleções arbitrárias,
    # uma chamada por página mantém a numeração correta no nome do arquivo
    lotes = [(min(indices) + 1, max(indices) + 1)] if len(indices) == max(indices) - min(indices) + 1 \
        else [(i + 1, i + 1) for i in sorted(set(indices))]
    for primeiro, ultimo in lotes:
        proc = subprocess.run(
            comum + ["-f", str(primeiro), "-l", str(ultimo), entrada_abs, base],
            capture_output=True, text=True)
        if proc.returncode != 0:
            raise FerramentaErro(f"pdftoppm falhou: {proc.stderr.strip() or 'erro desconhecido'}")
    arquivos = sorted(
        f"{dir_rel}/{nome}" for nome in os.listdir(dir_abs)
    )
    return resultado("pdf_para_imagens", dir_rel, arquivos, paginas=len(indices),
                     detalhes={"dpi": dpi, "formato": formato})
