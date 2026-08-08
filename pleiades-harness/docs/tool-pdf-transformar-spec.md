# Ferramenta `pdf_transformar` — transformações de PDF (estilo PDFill PDF Tools)

**Status:** Implementada em `docs/examples/tools/pdf_transformar/` (2026-07-18; todas as fases)
**Data:** 2026-07-18
**Documentos relacionados:** `feature-f7-ferramentas.md` (motor de ferramentas),
`docs/examples/tools/reprocessar_video/` (referência de tool multi-parâmetro com
binário externo), `docs/examples/tools/send_email/` (referência de `config`)

---

## 1. Motivação

O PDFill PDF Tools (Windows) oferece 15 operações básicas de manipulação de PDF em
uma única ferramenta gratuita. Não há equivalente direto no macOS, e o trabalho
pericial/documental do usuário exige essas operações rotineiramente. Além disso, o
PDFill **não** cobre a necessidade mais frequente do usuário: **compactar PDFs
escaneados/com imagens**, reduzindo resolução (downsampling) e qualidade JPEG.

Esta ferramenta implementa o subconjunto útil do PDFill como uma tool F7 (subprocess
stdin JSON), invocável pelo agente no chat ("junte esses três PDFs", "comprima esse
laudo para caber em 10 MB", "extraia as páginas 3–7").

## 2. Escopo

### 2.1 Operações cobertas (mapeamento com o PDFill)

| # PDFill | Funcionalidade | Operação da tool | Backend |
|---|---|---|---|
| 1 | Merge PDF Files | `juntar` | pypdf |
| 2 | Split or Reorder Pages | `dividir`, `extrair_paginas`, `reordenar` | pypdf |
| 3 | Encrypt and Decrypt | `criptografar`, `descriptografar` | pypdf (AES-256 via pikepdf) |
| 4 | Rotate or Crop Pages | `rotacionar`, `recortar` | pypdf |
| 6 | Add Header and Footer | `cabecalho_rodape` | reportlab (overlay) + pypdf |
| 7 | Add Watermark by Text | `marca_dagua_texto` | reportlab (overlay) + pypdf |
| 8 | Add Watermark by Image | `marca_dagua_imagem` | reportlab (overlay) + pypdf |
| 9 | Convert Images to PDF | `imagens_para_pdf` | img2pdf |
| 10 | Convert PDF to Images | `pdf_para_imagens` | pdftoppm (poppler) |
| 13 | Add PDF Information | `metadados` | pypdf |
| — | **Compactar (novidade)** | `compactar` | pikepdf + Pillow (fallback Ghostscript) |

### 2.2 Fora de escopo (v1)

- #5 Reformat Multiple Pages (n-up/imposição) — raro; possível v2 via pypdf.
- #11 Form Field Operations — complexidade alta, pouco uso relatado.
- #12 PostScript → PDF — exigiria Ghostscript sempre; adiar.
- #14 Scan into Image or PDF — depende de hardware/driver de scanner.
- #15 Create Transparent Image — edição de imagem, não de PDF.

## 3. Decisões de projeto

1. **Uma única tool multi-operação** (`operacao` como enum discriminante), como o
   `reprocessar_video`, em vez de 11 tools separadas. Motivos: menor poluição do
   catálogo de function calling; descrição única ensina o modelo a rotear; instala-se
   um pacote só. Os parâmetros irrelevantes para a operação escolhida são ignorados
   (e reportados em `avisos` na saída, para depuração).
2. **Backend primário em Python puro** (`pypdf`, `pikepdf`, `Pillow`, `img2pdf`,
   `reportlab`) — instaláveis via pip, sem binários pesados. Binários externos só
   quando inevitável: `pdftoppm` (poppler) para PDF→imagens e, opcionalmente,
   `gs` (Ghostscrip) como fallback de compactação.
3. **Nunca sobrescrever a entrada.** `saida` sempre distinta; padrão =
   `<nome>_<operacao>.pdf`. Se `saida` já existir, falha com erro claro (o agente pode
   pedir outro nome).
4. **Caminhos relativos ao workspace**, validados pelo motor F7
   (`path_arguments`), como nas tools existentes.
5. **Senhas via argumento, não via config.** Senhas de PDF são por documento, não
   segredo de ambiente; o modelo as recebe do usuário no chat. Documentar na
   `description` que a senha aparece no log da sessão (transparência).

## 4. Manifesto (`tool.json`)

```jsonc
{
  "name": "pdf_transformar",
  "title": "Transformar PDF",
  "description": "Manipula arquivos PDF do workspace: juntar (merge), dividir, extrair ou reordenar páginas, rotacionar, recortar (crop), criptografar/descriptografar com senha, adicionar cabeçalho/rodapé, marca d'água de texto ou imagem, converter imagens em PDF e PDF em imagens, editar metadados e COMPACTAR PDFs com imagens (reduz resolução e qualidade JPEG). Use quando o usuário pedir qualquer transformação de PDF. Escolha a operação em 'operacao' e preencha apenas os parâmetros pertinentes. Nunca sobrescreve o arquivo de entrada.",
  "version": "1.0.0",
  "parameters": { /* ver §5 */ },
  "execution": {
    "kind": "subprocess",
    "command": ["python3", "run.py"],
    "timeout_seconds": 600,
    "output": "json",
    "path_arguments": ["entrada", "entradas", "saida", "imagem"]
  },
  "permissions": {
    "filesystem": "workspace_write",
    "network": false,
    "runs_external_binary": true
  },
  "requirements": {
    "binaries": ["python3"],
    "python_packages": ["pypdf", "pikepdf", "Pillow", "img2pdf", "reportlab"]
  }
}
```

Notas:
- `timeout_seconds: 600` — compactar um PDF escaneado de centenas de páginas é a
  operação mais lenta; 10 min cobre com folga.
- `pdftoppm` e `gs` **não** entram em `requirements.binaries` (que exigiria ambos
  sempre); o `run.py` os checa em runtime apenas nas operações que os usam e devolve
  erro acionável ("instale com `brew install poppler`") — mesmo espírito do RF-020.

## 5. Parâmetros (JSON Schema)

Campos comuns:

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `operacao` | enum (§2.1) | sim | Qual transformação executar |
| `entrada` | string | quase sempre | PDF de origem, relativo ao workspace |
| `entradas` | string[] (2–50) | só `juntar`/`imagens_para_pdf` | Lista ordenada de arquivos |
| `saida` | string | não | Padrão: `<entrada>_<operacao>.<ext>`; nunca igual à entrada |
| `paginas` | string | conforme op | Intervalos estilo impressão: `"1-3,7,10-"` (1-based) |
| `senha` | string | conforme op | Senha do PDF (abrir entrada protegida ou proteger saída) |

Campos por operação (apenas os principais; o schema completo replica os padrões
de descrição bilíngue-para-o-modelo do `reprocessar_video`):

- **`juntar`** — `entradas` (ordem = ordem no resultado).
- **`dividir`** — `modo`: `"por_pagina"` (um PDF por página) ou `"em_partes"` +
  `tamanho_parte` (n páginas por arquivo). Saída vira diretório com sufixos `_p001…`.
- **`extrair_paginas`** — `paginas` (obrigatório).
- **`reordenar`** — `nova_ordem`: string de páginas (`"3,1,2"`); páginas omitidas são
  descartadas (documentar isso na descrição do campo).
- **`rotacionar`** — `angulo`: enum 90/180/270 (sentido horário); `paginas` opcional
  (padrão: todas).
- **`recortar`** — `margens`: `{topo, base, esquerda, direita}` em **pontos** (1 pt =
  1/72"), aplicadas à CropBox; `paginas` opcional.
- **`criptografar`** — `senha` (abrir) obrigatória; `senha_proprietario` opcional;
  `permissoes` opcional: subset de `["imprimir", "copiar", "modificar"]` (padrão:
  todas negadas exceto imprimir). AES-256.
- **`descriptografar`** — `senha` obrigatória.
- **`cabecalho_rodape`** — `cabecalho` e/ou `rodape` (string; macros `{pagina}`,
  `{total}`, `{data}`), `fonte_tamanho` (padrão 9), `paginas` opcional.
- **`marca_dagua_texto`** — `texto` obrigatório; `opacidade` 0–1 (padrão 0.15);
  `angulo_graus` (padrão 45, diagonal); `fonte_tamanho` (padrão: auto para caber na
  diagonal); `cor` hex (padrão `#808080`).
- **`marca_dagua_imagem`** — `imagem` (png/jpg do workspace); `opacidade` (padrão
  0.15); `escala` 0–1 relativa à largura da página (padrão 0.5); posição central.
- **`imagens_para_pdf`** — `entradas` = imagens (png/jpg/tiff/webp); `tamanho_pagina`:
  `"auto"` (página = imagem, sem reamostrar — comportamento do img2pdf) ou `"a4"`.
- **`pdf_para_imagens`** — `formato_imagem`: `png`|`jpeg` (padrão png); `dpi` (padrão
  150); `paginas` opcional. Saída em diretório `<entrada>_imagens/`.
- **`metadados`** — `titulo`, `autor`, `assunto`, `palavras_chave` (só os fornecidos
  são alterados; string vazia limpa o campo).
- **`compactar`** — ver §6.

## 6. Operação `compactar` (a funcionalidade nova)

Objetivo: reduzir drasticamente o tamanho de PDFs dominados por imagens (scans,
laudos com fotos) controlando **DPI máximo** e **qualidade JPEG**.

Parâmetros:

| Parâmetro | Padrão | Descrição |
|---|---|---|
| `perfil` | `"medio"` | Atalho: `leve` (200 dpi / q80), `medio` (150 dpi / q65), `agressivo` (100 dpi / q45), `personalizado` |
| `dpi_maximo` | do perfil | Imagens acima deste DPI efetivo são reamostradas (Lanczos) |
| `qualidade_jpeg` | do perfil | 1–100, qualidade de recompressão JPEG |
| `converter_para_cinza` | `false` | Converte imagens coloridas para tons de cinza |
| `tamanho_alvo_mb` | — | Se informado, tenta perfis progressivamente mais agressivos até caber (máx. 3 tentativas); reporta se não atingir |

Algoritmo (pikepdf + Pillow):

1. Abrir com pikepdf; iterar objetos de imagem (`/XObject` `/Image`) por página.
2. Calcular o DPI efetivo de cada imagem (pixels ÷ dimensão em que é desenhada).
   Se > `dpi_maximo`, reamostrar com Pillow (Lanczos) para o alvo.
3. Recomprimir como JPEG (`DCTDecode`) com `qualidade_jpeg`; imagens 1-bit
   (texto scaneado B&W) são mantidas/convertidas para CCITT/JBIG2 se já o forem —
   não recomprimir o que só pioraria.
4. `pdf.save(..., compress_streams=True, object_stream_mode=generate)` — também
   comprime streams de conteúdo e remove objetos órfãos.
5. Se o resultado ficar **maior** que a entrada (PDF já otimizado), descartar e
   copiar a entrada para `saida`, avisando em `avisos`.

Fallback: se houver imagens em espaços de cor exóticos que o caminho
pikepdf/Pillow não trate e `gs` estiver no PATH, usar
`gs -sDEVICE=pdfwrite -dPDFSETTINGS` com downsampling equivalente; caso contrário,
manter essas imagens intactas e listar o fato em `avisos`.

Saída específica: `tamanho_original_bytes`, `tamanho_final_bytes`,
`reducao_percentual`, `imagens_processadas`, `imagens_ignoradas`.

## 7. Protocolo de execução e saída

Entrada via stdin (protocolo F7 §2): `{"arguments": {...}, "workspace_root": "..."}`.

Saída JSON no stdout, sucesso:

```json
{
  "ok": true,
  "operacao": "compactar",
  "saida": "laudo_compactado.pdf",
  "arquivos_gerados": ["laudo_compactado.pdf"],
  "paginas": 42,
  "detalhes": { "tamanho_original_bytes": 48211234, "tamanho_final_bytes": 6120450, "reducao_percentual": 87.3 },
  "avisos": []
}
```

Erro: `{"ok": false, "erro": "mensagem acionável em pt-BR"}` + exit code 1.
Erros previstos com mensagem dedicada: entrada inexistente, PDF protegido sem
`senha`, senha incorreta, `saida` já existe, intervalo de `paginas` fora do
documento, binário ausente (`pdftoppm`/`gs`) com o comando `brew install` sugerido,
PDF corrompido.

## 8. Estrutura do pacote

```
docs/examples/tools/pdf_transformar/
├── tool.json
├── run.py            # dispatcher: valida args → roteia para operações
├── operacoes/        # um módulo por operação (juntar.py, compactar.py, ...)
├── comum.py          # parsing de intervalos de páginas, resolução de saída, overlay helper
└── README.md         # instalação, requisitos, tabela de parâmetros, teste manual
```

`run.py` mantém o padrão de teste manual das outras tools:

```sh
echo '{"arguments":{"operacao":"compactar","entrada":"laudo.pdf","perfil":"agressivo"},"workspace_root":"/tmp/ws"}' | python3 run.py
```

## 9. Requisitos e instalação

- `python3` no PATH; pacotes pip: `pypdf`, `pikepdf`, `Pillow`, `img2pdf`, `reportlab`
  (declarados em `requirements.python_packages` para o diagnóstico do harness).
- Opcionais, checados em runtime: `poppler` (`pdftoppm`, só para `pdf_para_imagens`)
  e `ghostscript` (`gs`, só como fallback de `compactar`) — `brew install poppler
  ghostscript`.
- Instalação no harness: View "Skills & Ferramentas" → aba Ferramentas →
  "Instalar ferramenta…" → pasta local.

## 10. Plano de implementação

| Fase | Conteúdo | Critério de aceite |
|---|---|---|
| 1 | Esqueleto + `juntar`, `extrair_paginas`, `dividir`, `reordenar`, `rotacionar` | Operações estruturais funcionando via stdin JSON e no chat |
| 2 | **`compactar`** (perfis, DPI, qualidade, tamanho-alvo) | Scan de 50 MB reduz >70% legível; PDF já otimizado não cresce |
| 3 | `criptografar`, `descriptografar`, `metadados`, `recortar` | Senhas AES-256 abrem no Preview/Acrobat |
| 4 | Overlays: `marca_dagua_texto`, `marca_dagua_imagem`, `cabecalho_rodape` | Macros `{pagina}/{total}` corretas; opacidade visível |
| 5 | Conversões: `imagens_para_pdf`, `pdf_para_imagens` | Round-trip imagem→PDF→imagem sem surpresas de DPI |

Testes: fixtures pequenos em `tests/` do pacote (PDF de 3 páginas gerado por
reportlab + um JPEG), cada operação testada chamando `run.py` via stdin como o
harness faz. A fase 2 é prioridade do usuário e pode ser antecipada logo após o
esqueleto da fase 1.

## 11. Riscos e mitigações

- **DPI efetivo difícil de calcular** (imagem usada em várias páginas/escalas):
  usar o menor tamanho de desenho encontrado; na dúvida, não reamostrar (só
  recomprimir) — perder qualidade silenciosamente é pior que compactar menos.
- **PDFs com camada OCR:** a recompressão preserva a camada de texto (não é
  rasterização de página); documentar que `compactar` nunca rasteriza páginas.
- **Marca d'água sobre conteúdo escuro:** overlay é aplicado *sobre* a página;
  opacidade baixa por padrão mitiga; v2 pode oferecer `posicao: "fundo"`.
- **pikepdf depende de qpdf (wheel binário):** wheels oficiais cobrem macOS
  arm64/x86_64; sem compilação local esperada.
