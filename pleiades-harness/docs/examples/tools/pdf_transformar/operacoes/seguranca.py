"""Operações de senha: criptografar e descriptografar (AES-256 via pikepdf)."""

from __future__ import annotations

from comum import FerramentaErro, resolver, resolver_saida, resultado


def _abrir_pikepdf(caminho_abs: str, senha: str | None):
    import pikepdf

    try:
        return pikepdf.open(caminho_abs, password=senha or "")
    except pikepdf.PasswordError as exc:
        if senha:
            raise FerramentaErro("Senha incorreta para o PDF de entrada.") from exc
        raise FerramentaErro("O PDF é protegido por senha — informe o parâmetro 'senha'.") from exc
    except pikepdf.PdfError as exc:
        raise FerramentaErro(f"PDF inválido ou corrompido: {exc}") from exc


def criptografar(args: dict, ws: str) -> dict:
    import pikepdf

    senha = args.get("senha")
    if not senha:
        raise FerramentaErro("criptografar exige 'senha' (senha de abertura do PDF).")
    pdf = _abrir_pikepdf(resolver(ws, args["entrada"], deve_existir=True), None)
    concedidas = set(args.get("permissoes") or ["imprimir"])
    invalidas = concedidas - {"imprimir", "copiar", "modificar"}
    if invalidas:
        raise FerramentaErro(f"Permissões desconhecidas: {sorted(invalidas)}.")
    permissions = pikepdf.Permissions(
        print_highres="imprimir" in concedidas,
        print_lowres="imprimir" in concedidas,
        extract="copiar" in concedidas,
        modify_annotation="modificar" in concedidas,
        modify_assembly="modificar" in concedidas,
        modify_form="modificar" in concedidas,
        modify_other="modificar" in concedidas,
    )
    saida_abs, saida_rel = resolver_saida(ws, args, "protegido")
    pdf.save(saida_abs, encryption=pikepdf.Encryption(
        user=senha, owner=args.get("senha_proprietario") or senha, R=6,
        allow=permissions))
    paginas = len(pdf.pages)
    pdf.close()
    return resultado("criptografar", saida_rel, [saida_rel], paginas=paginas,
                     detalhes={"permissoes": sorted(concedidas), "criptografia": "AES-256 (R6)"})


def descriptografar(args: dict, ws: str) -> dict:
    if not args.get("senha"):
        raise FerramentaErro("descriptografar exige 'senha'.")
    pdf = _abrir_pikepdf(resolver(ws, args["entrada"], deve_existir=True), args["senha"])
    saida_abs, saida_rel = resolver_saida(ws, args, "aberto")
    pdf.save(saida_abs)
    paginas = len(pdf.pages)
    pdf.close()
    return resultado("descriptografar", saida_rel, [saida_rel], paginas=paginas)
