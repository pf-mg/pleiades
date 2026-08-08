# pdf_transformar — ferramenta de exemplo (F7)

Transformações de PDF no workspace, no espírito do PDFill PDF Tools (Windows),
seguindo o protocolo subprocess stdin JSON do motor de ferramentas
(`feature-f7-ferramentas.md`, §2). Especificação completa:
`docs/tool-pdf-transformar-spec.md`.

Uma única tool multi-operação (parâmetro `operacao`):

| Operação | O que faz |
|---|---|
| `juntar` | Merge de 2–50 PDFs na ordem de `entradas` |
| `dividir` | Um PDF por página (`por_pagina`) ou blocos de N páginas (`em_partes`) |
| `extrair_paginas` | Extrai `paginas` (ex.: `"1-3,7,10-"`) |
| `reordenar` | `nova_ordem` = `"3,1,2"`; páginas omitidas são descartadas |
| `rotacionar` | 90/180/270° horário, todas as páginas ou `paginas` |
| `recortar` | Margens em pontos aplicadas à CropBox |
| `criptografar` / `descriptografar` | AES-256 (R6), permissões imprimir/copiar/modificar |
| `cabecalho_rodape` | Macros `{pagina}`, `{total}`, `{data}` |
| `marca_dagua_texto` / `marca_dagua_imagem` | Overlay diagonal/central com opacidade |
| `imagens_para_pdf` / `pdf_para_imagens` | img2pdf / pdftoppm (poppler) |
| `metadados` | Title/Author/Subject/Keywords (string vazia limpa) |
| **`compactar`** | Reamostra imagens (DPI máx.) e recomprime JPEG — perfis leve/medio/agressivo, `tamanho_alvo_mb`, tons de cinza |

Garantias: nunca sobrescreve a entrada; falha se `saida` já existir; caminhos
restritos ao workspace; PDFs protegidos exigem `senha` com mensagem clara;
`compactar` nunca rasteriza páginas (preserva camada OCR) e nunca entrega saída
maior que a entrada (copia a original e avisa).

## Instalação

View "Skills & Ferramentas" → aba Ferramentas → "Instalar ferramenta…" →
pasta local → apontar para este diretório.

## Requisitos

- `python3` no PATH com: `python3 -m pip install pypdf pikepdf Pillow img2pdf reportlab`
- Opcionais (checados só quando usados, com mensagem acionável):
  - `poppler` (`pdftoppm`) para `pdf_para_imagens` — `brew install poppler`
  - `ghostscript` (`gs`) como fallback de `compactar` — `brew install ghostscript`

## Teste manual (fora do harness)

```sh
echo '{"arguments":{"operacao":"compactar","entrada":"laudo.pdf","perfil":"agressivo"},"workspace_root":"/tmp/ws"}' | python3 run.py
echo '{"arguments":{"operacao":"juntar","entradas":["a.pdf","b.pdf"],"saida":"ab.pdf"},"workspace_root":"/tmp/ws"}' | python3 run.py
```

Saída sucesso: `{"ok": true, "operacao": ..., "saida": ..., "arquivos_gerados": [...],
"paginas": N, "detalhes": {...}, "avisos": [...]}`. Erro: `{"ok": false, "erro": "..."}` + exit 1.

## Estrutura

```
pdf_transformar/
├── tool.json              # manifesto F7
├── run.py                 # dispatcher stdin JSON → operações
├── comum.py               # paths seguros, intervalos de páginas, saída padrão
└── operacoes/
    ├── estrutura.py       # juntar, dividir, extrair, reordenar, rotacionar, recortar, metadados
    ├── seguranca.py       # criptografar, descriptografar (pikepdf AES-256)
    ├── overlays.py        # cabeçalho/rodapé e marcas d'água (reportlab + pypdf)
    ├── conversao.py       # imagens↔PDF (img2pdf, pdftoppm)
    └── compactar.py       # downsampling + recompressão JPEG (pikepdf + Pillow, fallback gs)
```
