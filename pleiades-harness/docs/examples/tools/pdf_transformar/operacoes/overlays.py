"""Overlays via reportlab + pypdf: cabecalho_rodape, marca_dagua_texto,
marca_dagua_imagem."""

from __future__ import annotations

import io
import math
from datetime import date

from comum import FerramentaErro, abrir_pdf, parse_paginas, resolver, resolver_saida, resultado

_FONTE = "Helvetica"


def _aplicar_overlay(args: dict, ws: str, operacao: str, sufixo: str, desenhar) -> dict:
    """Gera um PDF de overlay (uma página por página alvo, no mesmo tamanho) e
    mescla sobre a entrada. `desenhar(canvas, num_pagina_1based, total, largura, altura)`."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas as rl_canvas

    reader = abrir_pdf(resolver(ws, args["entrada"], deve_existir=True), args.get("senha"))
    total = len(reader.pages)
    alvo = set(parse_paginas(args["paginas"], total)) if args.get("paginas") else set(range(total))

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer)
    for i in sorted(alvo):
        box = reader.pages[i].mediabox
        largura, altura = float(box.width), float(box.height)
        c.setPageSize((largura, altura))
        desenhar(c, i + 1, total, largura, altura)
        c.showPage()
    c.save()
    buffer.seek(0)
    overlays = PdfReader(buffer)

    writer = PdfWriter()
    pos = 0
    for i, page in enumerate(reader.pages):
        if i in alvo:
            page.merge_page(overlays.pages[pos])
            pos += 1
        writer.add_page(page)
    saida_abs, saida_rel = resolver_saida(ws, args, sufixo)
    with open(saida_abs, "wb") as f:
        writer.write(f)
    return resultado(operacao, saida_rel, [saida_rel], paginas=total)


def _cor_hex(spec: str):
    from reportlab.lib.colors import HexColor

    try:
        return HexColor(spec)
    except ValueError as exc:
        raise FerramentaErro(f"Cor inválida: '{spec}' (use hex, ex. \"#808080\").") from exc


def cabecalho_rodape(args: dict, ws: str) -> dict:
    cabecalho, rodape = args.get("cabecalho"), args.get("rodape")
    if not cabecalho and not rodape:
        raise FerramentaErro("cabecalho_rodape exige 'cabecalho' e/ou 'rodape'.")
    tamanho = float(args.get("fonte_tamanho") or 9)
    hoje = date.today().strftime("%d/%m/%Y")

    def expandir(texto: str, pagina: int, total: int) -> str:
        return (texto.replace("{pagina}", str(pagina))
                     .replace("{total}", str(total))
                     .replace("{data}", hoje))

    def desenhar(c, pagina, total, largura, altura):
        c.setFont(_FONTE, tamanho)
        c.setFillGray(0.25)
        if cabecalho:
            c.drawCentredString(largura / 2, altura - tamanho * 2, expandir(cabecalho, pagina, total))
        if rodape:
            c.drawCentredString(largura / 2, tamanho, expandir(rodape, pagina, total))

    return _aplicar_overlay(args, ws, "cabecalho_rodape", "numerado", desenhar)


def marca_dagua_texto(args: dict, ws: str) -> dict:
    texto = args.get("texto")
    if not texto:
        raise FerramentaErro("marca_dagua_texto exige 'texto'.")
    opacidade = float(args.get("opacidade", 0.15))
    angulo = float(args.get("angulo_graus", 45))
    cor = _cor_hex(args.get("cor") or "#808080")
    tamanho_fixo = args.get("fonte_tamanho")

    def desenhar(c, pagina, total, largura, altura):
        from reportlab.pdfbase.pdfmetrics import stringWidth

        if tamanho_fixo:
            tamanho = float(tamanho_fixo)
        else:
            diagonal = math.hypot(largura, altura) * 0.8
            tamanho = 72.0
            while tamanho > 8 and stringWidth(texto, _FONTE, tamanho) > diagonal:
                tamanho -= 2
        c.saveState()
        c.setFillColor(cor)
        c.setFillAlpha(opacidade)
        c.setFont(_FONTE, tamanho)
        c.translate(largura / 2, altura / 2)
        c.rotate(angulo)
        c.drawCentredString(0, -tamanho / 3, texto)
        c.restoreState()

    return _aplicar_overlay(args, ws, "marca_dagua_texto", "marcado", desenhar)


def marca_dagua_imagem(args: dict, ws: str) -> dict:
    from PIL import Image
    from reportlab.lib.utils import ImageReader

    rel_imagem = args.get("imagem")
    if not rel_imagem:
        raise FerramentaErro("marca_dagua_imagem exige 'imagem' (png/jpg do workspace).")
    opacidade = float(args.get("opacidade", 0.15))
    escala = float(args.get("escala", 0.5))

    caminho_img = resolver(ws, rel_imagem, deve_existir=True)
    try:
        base = Image.open(caminho_img).convert("RGBA")
    except Exception as exc:
        raise FerramentaErro(f"Não foi possível abrir a imagem '{rel_imagem}': {exc}") from exc
    alpha = base.getchannel("A").point(lambda v: int(v * opacidade))
    base.putalpha(alpha)
    leitor = ImageReader(base)
    proporcao = base.height / base.width

    def desenhar(c, pagina, total, largura, altura):
        w = largura * escala
        h = w * proporcao
        c.drawImage(leitor, (largura - w) / 2, (altura - h) / 2, width=w, height=h,
                    mask="auto")

    return _aplicar_overlay(args, ws, "marca_dagua_imagem", "marcado", desenhar)
