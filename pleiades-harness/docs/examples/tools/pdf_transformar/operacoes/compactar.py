"""Operação compactar: reduz PDFs com imagens reamostrando (DPI máximo) e
recomprimindo JPEGs (pikepdf + Pillow), com fallback opcional em Ghostscript."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile

from comum import FerramentaErro, resolver, resolver_saida, resultado

PERFIS = {"leve": (200, 80), "medio": (150, 65), "agressivo": (100, 45)}
# degraus extras usados apenas pela busca de tamanho_alvo_mb
_ESCADA = [("leve", 200, 80), ("medio", 150, 65), ("agressivo", 100, 45), ("extremo", 75, 35)]


def _abrir(caminho_abs: str, senha: str | None):
    import pikepdf

    try:
        return pikepdf.open(caminho_abs, password=senha or "")
    except pikepdf.PasswordError as exc:
        if senha:
            raise FerramentaErro("Senha incorreta para o PDF de entrada.") from exc
        raise FerramentaErro("O PDF é protegido por senha — informe o parâmetro 'senha'.") from exc
    except pikepdf.PdfError as exc:
        raise FerramentaErro(f"PDF inválido ou corrompido: {exc}") from exc


def _processar_imagens(pdf, dpi_max: int, qualidade: int, cinza: bool) -> tuple[int, int, list[str]]:
    """Reamostra/recomprime as imagens do PDF in-place.
    Devolve (processadas, ignoradas, avisos)."""
    import pikepdf
    from PIL import Image
    from pikepdf import Name, PdfImage

    processadas = ignoradas = 0
    avisos: list[str] = []
    vistas: set[tuple[int, int]] = set()

    for pagina in pdf.pages:
        recursos = pagina.get("/Resources", {})
        xobjects = recursos.get("/XObject", {}) if recursos else {}
        largura_pag = 612.0
        try:
            box = pagina.mediabox
            largura_pag = float(box[2]) - float(box[0])
        except Exception:
            pass
        # aproximação do DPI efetivo: assume a imagem desenhada na largura da página
        alvo_px = max(64, int(dpi_max * largura_pag / 72.0))

        for nome in list(xobjects.keys()):
            obj = xobjects[nome]
            if obj.objgen in vistas:
                continue
            vistas.add(obj.objgen)
            try:
                if obj.get("/Subtype") != Name.Image:
                    continue
                if int(obj.get("/BitsPerComponent", 8)) == 1:
                    ignoradas += 1  # 1-bit (CCITT/JBIG2): recomprimir só pioraria
                    continue
                if "/SMask" in obj:
                    ignoradas += 1  # transparência seria perdida no JPEG
                    continue
                original = len(obj.read_raw_bytes())
                pil = PdfImage(obj).as_pil_image()
                if pil.mode not in ("RGB", "L"):
                    pil = pil.convert("L" if cinza else "RGB")
                elif cinza and pil.mode == "RGB":
                    pil = pil.convert("L")
                if pil.width > alvo_px:
                    pil = pil.resize(
                        (alvo_px, max(1, round(pil.height * alvo_px / pil.width))),
                        Image.LANCZOS)
                buf = io.BytesIO()
                pil.save(buf, format="JPEG", quality=qualidade, optimize=True)
                dados = buf.getvalue()
                if len(dados) >= original:
                    ignoradas += 1  # recomprimir não ajudou
                    continue
                obj.write(dados, filter=Name.DCTDecode)
                obj.Width, obj.Height = pil.width, pil.height
                obj.BitsPerComponent = 8
                obj.ColorSpace = Name.DeviceGray if pil.mode == "L" else Name.DeviceRGB
                for chave in ("/DecodeParms", "/Decode", "/Interpolate"):
                    if chave in obj:
                        del obj[chave]
                processadas += 1
            except Exception as exc:
                ignoradas += 1
                avisos.append(f"Imagem não processada ({exc.__class__.__name__}: {exc}) — mantida intacta.")
    return processadas, ignoradas, avisos


def _compactar_uma_vez(entrada_abs: str, senha: str | None, destino: str,
                       dpi_max: int, qualidade: int, cinza: bool) -> tuple[int, int, int, list[str]]:
    import pikepdf

    pdf = _abrir(entrada_abs, senha)
    try:
        processadas, ignoradas, avisos = _processar_imagens(pdf, dpi_max, qualidade, cinza)
        pdf.save(destino, compress_streams=True,
                 object_stream_mode=pikepdf.ObjectStreamMode.generate)
        paginas = len(pdf.pages)
    finally:
        pdf.close()
    return processadas, ignoradas, paginas, avisos


def _fallback_ghostscript(entrada_abs: str, destino: str, dpi_max: int) -> bool:
    gs = shutil.which("gs")
    if not gs:
        return False
    proc = subprocess.run([
        gs, "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5", "-dNOPAUSE", "-dQUIET",
        "-dBATCH", "-dDownsampleColorImages=true", "-dDownsampleGrayImages=true",
        f"-dColorImageResolution={dpi_max}", f"-dGrayImageResolution={dpi_max}",
        "-dAutoRotatePages=/None", f"-sOutputFile={destino}", entrada_abs,
    ], capture_output=True, text=True)
    return proc.returncode == 0 and os.path.exists(destino)


def compactar(args: dict, ws: str) -> dict:
    entrada_abs = resolver(ws, args["entrada"], deve_existir=True)
    tamanho_original = os.path.getsize(entrada_abs)
    cinza = bool(args.get("converter_para_cinza", False))
    senha = args.get("senha")

    perfil = args.get("perfil", "medio")
    if perfil == "personalizado":
        dpi_max = args.get("dpi_maximo")
        qualidade = args.get("qualidade_jpeg")
        if not dpi_max or not qualidade:
            raise FerramentaErro("perfil personalizado exige 'dpi_maximo' e 'qualidade_jpeg'.")
    else:
        dpi_max, qualidade = PERFIS[perfil]
        dpi_max = args.get("dpi_maximo", dpi_max)
        qualidade = args.get("qualidade_jpeg", qualidade)

    alvo_bytes = None
    if args.get("tamanho_alvo_mb"):
        alvo_bytes = int(float(args["tamanho_alvo_mb"]) * 1024 * 1024)

    saida_abs, saida_rel = resolver_saida(ws, args, "compactado")
    avisos: list[str] = []

    # degraus a tentar: o pedido e, se houver tamanho-alvo, os mais agressivos
    tentativas = [(perfil, int(dpi_max), int(qualidade))]
    if alvo_bytes:
        alem = [t for t in _ESCADA if t[1] < int(dpi_max)]
        tentativas += alem[: max(0, 3 - len(tentativas))]

    detalhes = {}
    for rotulo, dpi_t, q_t in tentativas:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            temporario = tmp.name
        try:
            processadas, ignoradas, paginas, avisos_img = _compactar_uma_vez(
                entrada_abs, senha, temporario, dpi_t, q_t, cinza)
            tamanho_final = os.path.getsize(temporario)

            if processadas == 0 and ignoradas > 0 and tamanho_final >= tamanho_original:
                if _fallback_ghostscript(entrada_abs, temporario, dpi_t):
                    tamanho_final = os.path.getsize(temporario)
                    avisos_img.append("Compactação via fallback Ghostscript (imagens fora do caminho pikepdf/Pillow).")

            detalhes = {
                "perfil_aplicado": rotulo, "dpi_maximo": dpi_t, "qualidade_jpeg": q_t,
                "tamanho_original_bytes": tamanho_original,
                "tamanho_final_bytes": tamanho_final,
                "reducao_percentual": round(100 * (1 - tamanho_final / tamanho_original), 1),
                "imagens_processadas": processadas, "imagens_ignoradas": ignoradas,
            }
            avisos = avisos_img
            if tamanho_final >= tamanho_original:
                shutil.copyfile(entrada_abs, saida_abs)
                detalhes["tamanho_final_bytes"] = tamanho_original
                detalhes["reducao_percentual"] = 0.0
                avisos.append("O PDF já estava otimizado — a saída é uma cópia idêntica da entrada.")
                break
            shutil.copyfile(temporario, saida_abs)
            if not alvo_bytes or tamanho_final <= alvo_bytes:
                break
        finally:
            os.unlink(temporario)
    else:
        if alvo_bytes and detalhes.get("tamanho_final_bytes", 0) > alvo_bytes:
            avisos.append(
                f"Não foi possível atingir {args['tamanho_alvo_mb']} MB mesmo no perfil mais "
                f"agressivo; melhor resultado: {detalhes['tamanho_final_bytes'] / 1048576:.1f} MB.")

    if alvo_bytes and os.path.getsize(saida_abs) > alvo_bytes and not any("Não foi possível atingir" in a for a in avisos):
        avisos.append(
            f"Não foi possível atingir {args['tamanho_alvo_mb']} MB; melhor resultado: "
            f"{os.path.getsize(saida_abs) / 1048576:.1f} MB.")

    return resultado("compactar", saida_rel, [saida_rel], paginas=paginas,
                     detalhes=detalhes, avisos=avisos)
