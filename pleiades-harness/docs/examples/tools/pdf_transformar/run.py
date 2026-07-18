#!/usr/bin/env python3
"""pdf_transformar — dispatcher do protocolo subprocess stdin JSON (F7 §2).

Entrada (stdin): {"arguments": {...}, "workspace_root": "..."}
Saída (stdout):  JSON {"ok": true, ...} ou {"ok": false, "erro": "..."} (exit 1).
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from comum import FerramentaErro  # noqa: E402

EXIGEM_ENTRADA = {
    "dividir", "extrair_paginas", "reordenar", "rotacionar", "recortar",
    "criptografar", "descriptografar", "cabecalho_rodape", "marca_dagua_texto",
    "marca_dagua_imagem", "pdf_para_imagens", "metadados", "compactar",
}


def _despachar(operacao: str):
    from operacoes import compactar as m_compactar
    from operacoes import conversao, estrutura, overlays, seguranca

    mapa = {
        "juntar": estrutura.juntar,
        "dividir": estrutura.dividir,
        "extrair_paginas": estrutura.extrair_paginas,
        "reordenar": estrutura.reordenar,
        "rotacionar": estrutura.rotacionar,
        "recortar": estrutura.recortar,
        "metadados": estrutura.metadados,
        "criptografar": seguranca.criptografar,
        "descriptografar": seguranca.descriptografar,
        "cabecalho_rodape": overlays.cabecalho_rodape,
        "marca_dagua_texto": overlays.marca_dagua_texto,
        "marca_dagua_imagem": overlays.marca_dagua_imagem,
        "imagens_para_pdf": conversao.imagens_para_pdf,
        "pdf_para_imagens": conversao.pdf_para_imagens,
        "compactar": m_compactar.compactar,
    }
    return mapa.get(operacao)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        args = payload.get("arguments") or {}
        ws = payload.get("workspace_root")
        if not ws or not os.path.isdir(ws):
            raise FerramentaErro("workspace_root ausente ou inexistente.")

        operacao = args.get("operacao")
        funcao = _despachar(operacao or "")
        if not funcao:
            raise FerramentaErro(f"Operação desconhecida: {operacao!r}.")
        if operacao in EXIGEM_ENTRADA and not args.get("entrada"):
            raise FerramentaErro(f"A operação {operacao} exige o parâmetro 'entrada'.")

        saida = funcao(args, ws)
        print(json.dumps(saida, ensure_ascii=False))
        return 0
    except FerramentaErro as exc:
        print(json.dumps({"ok": False, "erro": str(exc)}, ensure_ascii=False))
        return 1
    except ModuleNotFoundError as exc:
        print(json.dumps({
            "ok": False,
            "erro": f"Dependência Python ausente: {exc.name}. Instale com: "
                    f"python3 -m pip install pypdf pikepdf Pillow img2pdf reportlab",
        }, ensure_ascii=False))
        return 1
    except Exception as exc:  # último recurso: nunca vazar traceback pro stdout JSON
        print(json.dumps({"ok": False, "erro": f"Erro inesperado ({exc.__class__.__name__}): {exc}"},
                         ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
