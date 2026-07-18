# Ferramenta `imagem_converter` — conversão de imagens em lote (estilo Picture Resizer)

**Status:** Especificação (não implementada)
**Data:** 2026-07-18
**Documentos relacionados:** `feature-f7-ferramentas.md` (motor de ferramentas),
`docs/examples/tools/reprocessar_video/` (referência de enums simples em pt-BR),
`tool-pdf-transformar-spec.md` (referência de spec e de saída com estatísticas)

---

## 1. Motivação

Serviços web tipo "Picture Resizer" resolvem o caso comum de imagem com três
perguntas simples: **qual o tamanho mínimo** (largura de X px *ou* altura de X px),
**qual a qualidade** (em termos leigos, não em números de 1 a 100) e **qual o
formato** (PNG ou JPEG). O usuário precisa disso rotineiramente para lotes de
fotos/prints: padronizar tamanho para relatórios, reduzir peso para e-mail,
converter HEIC/WEBP recebidos de terceiros para formatos universais.

Esta ferramenta traz esse modelo mental para o harness como tool F7 (subprocess
stdin JSON), invocável no chat ("converta essas fotos para JPEG com 1200 px de
largura", "reduza tudo dessa pasta para qualidade boa").

## 2. Escopo

- **Entrada em lote:** lista explícita de arquivos e/ou diretório (com filtro por
  extensão). Formatos aceitos na leitura: JPEG, PNG, WEBP, TIFF, BMP, HEIC/HEIF
  (via `pillow-heif`), GIF (animado ou estático).
- **Redimensionamento por dimensão mínima:** o usuário fixa `largura` **ou**
  `altura`; a outra dimensão é calculada preservando a proporção. Modelo do
  Picture Resizer: "largura de 800 px" significa que cada imagem sai com
  exatamente 800 px de largura, alta o quanto a proporção mandar.
- **Qualidade em termos simples:** `boa`, `otima`, `excelente` — mapeadas
  internamente para parâmetros do encoder (§6).
- **Formato de saída:** `png`, `jpeg` ou `gif` (v1). Também `manter` (só
  redimensiona, cada arquivo mantém seu formato — exceto HEIC, que vira JPEG).
  GIF de saída é sempre estático e limitado a 256 cores (natureza do formato);
  GIF animado como **entrada** com `formato: "gif"` ou `"manter"` preserva a
  animação ao redimensionar (quadro a quadro, mantendo durações e loop) — para
  qualquer outro formato de saída, usa-se o primeiro quadro.

### Fora de escopo (v1)

- Crop, rotação, marca d'água, ajustes de cor — edição, não conversão.
- WEBP/AVIF como **saída** — v2 se houver demanda; a promessa v1 é "formatos
  universais que abrem em qualquer lugar".
- Upscaling: por padrão imagens **menores** que a dimensão pedida não são
  ampliadas (ampliação degrada); há opt-in explícito (`ampliar: true`).

## 3. Decisões de projeto

1. **Uma tool, sem enum de operação.** Diferente da `pdf_transformar`, aqui há uma
   única operação (converter/redimensionar); todos os parâmetros coexistem.
2. **`largura` e `altura` mutuamente exclusivos.** Informar os dois é erro claro
   (não distorcer nem adivinhar "fit"). Omitir ambos = não redimensiona, só
   converte formato/qualidade.
3. **Qualidade só em termos leigos.** Sem `qualidade_jpeg` numérico exposto ao
   modelo — a simplicidade é o produto. Quem quiser controle fino usa a v2 ou a
   `pdf_transformar` como precedente para um perfil `personalizado`.
4. **Nunca sobrescrever a entrada.** Saída em diretório próprio (padrão:
   `<dir>/convertidas/` ou `saida_dir` informado), nomes originais com a nova
   extensão. Colisão de nome dentro do lote (ex.: `foto.png` e `foto.jpg` → ambos
   `foto.jpeg`) recebe sufixo `_2`, reportado em `avisos`.
5. **Lote tolerante a falhas parciais.** Um arquivo corrompido não aborta o lote:
   ele entra em `falhas` na saída e os demais seguem. `ok: false` só se **nenhum**
   arquivo for convertido.
6. **Backend Pillow puro** (`Pillow` + `pillow-heif`), sem binários externos —
   instalação pip simples, mesmo espírito da `pdf_transformar`.

## 4. Manifesto (`tool.json`)

```jsonc
{
  "name": "imagem_converter",
  "title": "Converter imagens em lote",
  "description": "Converte e/ou redimensiona imagens do workspace em lote (JPEG, PNG, WEBP, TIFF, HEIC...). Redimensiona fixando a largura OU a altura em pixels (a outra dimensão preserva a proporção; nunca informe as duas). Qualidade em termos simples: boa (menor arquivo), otima (equilíbrio, padrão) ou excelente (máxima fidelidade). Formato de saída png, jpeg, gif (256 cores; preserva animação de GIF de entrada) ou manter. Use quando o usuário pedir para converter, redimensionar ou reduzir o peso de imagens. Nunca sobrescreve os originais; salva em um diretório de saída.",
  "version": "1.0.0",
  "parameters": { /* ver §5 */ },
  "execution": {
    "kind": "subprocess",
    "command": ["python3", "run.py"],
    "timeout_seconds": 300,
    "output": "json",
    "path_arguments": ["entradas", "diretorio", "saida_dir"]
  },
  "permissions": {
    "filesystem": "workspace_write",
    "network": false,
    "runs_external_binary": false
  },
  "requirements": {
    "binaries": ["python3"],
    "python_packages": ["Pillow", "pillow-heif"]
  }
}
```

## 5. Parâmetros (JSON Schema)

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `entradas` | string[] (1–200) | um dos dois | Lista de imagens, relativas ao workspace |
| `diretorio` | string | um dos dois | Diretório: converte todas as imagens diretas (não recursivo em v1) |
| `saida_dir` | string | não | Padrão: `convertidas/` ao lado das entradas |
| `formato` | enum `png`\|`jpeg`\|`gif`\|`manter` | não | Padrão: `jpeg`. `gif` limita a 256 cores; GIF animado de entrada mantém a animação. `manter` preserva o formato de cada arquivo (HEIC vira jpeg) |
| `largura` | integer 16–10000 | não | Largura final em px; altura proporcional. Exclusivo com `altura` |
| `altura` | integer 16–10000 | não | Altura final em px; largura proporcional. Exclusivo com `largura` |
| `qualidade` | enum `boa`\|`otima`\|`excelente` | não | Padrão: `otima`. Ver mapeamento em §6 |
| `ampliar` | boolean | não | Padrão `false`: imagens menores que a dimensão pedida não são ampliadas, apenas convertidas (fato listado em `avisos`) |

Regras validadas pelo `run.py` (com mensagens acionáveis):
`entradas` xor `diretorio`; `largura` xor `altura` (ambos presentes = erro);
diretório sem nenhuma imagem reconhecida = erro.

## 6. Mapeamento de qualidade

O termo leigo vira parâmetros de encoder por formato:

| Qualidade | JPEG | PNG | GIF |
|---|---|---|---|
| `boa` | q=70, `optimize=True`, chroma 4:2:0 | `optimize=True` + quantização para paleta quando sem perda visível (imagens de até 256 cores efetivas) | paleta de 128 cores, sem dithering |
| `otima` | q=82, `optimize=True`, chroma 4:2:0 | `optimize=True`, RGB(A) integral | paleta de 256 cores (MEDIANCUT), dithering Floyd–Steinberg |
| `excelente` | q=93, `optimize=True`, chroma 4:4:4 | `optimize=True`, RGB(A) integral, `compress_level=9` | paleta de 256 cores por quadro (paleta local em animações), dithering Floyd–Steinberg |

Notas:
- PNG é sem perda; qualidade em PNG afeta apenas tamanho/tempo (e a quantização
  opcional de `boa`). Documentar isso na descrição do campo para o modelo saber
  explicar ao usuário.
- Redimensionamento sempre Lanczos.
- JPEG não tem alfa: transparência é achatada sobre fundo branco (aviso por
  arquivo em `avisos`).
- GIF é sempre 256 cores no máximo: converter foto para GIF degrada cores por
  natureza — a descrição do manifesto orienta o modelo a sugerir PNG/JPEG quando
  o usuário pedir GIF para fotografias sem motivo aparente. Alfa em GIF é
  binário: pixels com transparência parcial ficam opacos ou transparentes
  (limiar 50%). GIF animado redimensionado preserva durações de quadro, loop e
  descarte (`disposal`); a conversão de animado para PNG/JPEG usa o primeiro
  quadro e gera aviso por arquivo.
- EXIF: orientação é **aplicada** (pixels rotacionados) e o restante dos metadados
  é preservado em JPEG→JPEG; GPS pode ser removido em v2 (`remover_gps`).

## 7. Protocolo de execução e saída

Entrada via stdin (protocolo F7 §2): `{"arguments": {...}, "workspace_root": "..."}`.

```json
{
  "ok": true,
  "saida_dir": "fotos/convertidas",
  "convertidas": [
    { "entrada": "fotos/IMG_0001.HEIC", "saida": "fotos/convertidas/IMG_0001.jpeg",
      "dimensoes": "1200x900", "bytes_antes": 3812344, "bytes_depois": 412300 }
  ],
  "falhas": [ { "entrada": "fotos/corrompida.png", "erro": "arquivo não é uma imagem válida" } ],
  "total_convertidas": 37,
  "reducao_total_percentual": 84.1,
  "avisos": ["IMG_0044.png: menor que 1200 px de largura; não foi ampliada"]
}
```

Erro geral (nada convertido): `{"ok": false, "erro": "mensagem acionável em pt-BR"}`
+ exit code 1.

## 8. Estrutura do pacote e plano

```
docs/examples/tools/imagem_converter/
├── tool.json
├── run.py            # validação de args, iteração do lote, conversão Pillow
└── README.md         # instalação, tabela de parâmetros, teste manual via stdin
```

| Fase | Conteúdo | Critério de aceite |
|---|---|---|
| 1 | Conversão de formato + qualidade (sem resize), lote por `entradas` | HEIC/WEBP→JPEG/PNG corretos; falha parcial não aborta o lote |
| 2 | Redimensionamento por `largura`/`altura` + `ampliar` | Proporção exata; sem upscale por padrão; EXIF de orientação aplicado |
| 3 | `diretorio` + `saida_dir` + colisões de nome | Pasta de 50 fotos convertida em uma chamada; sufixos `_2` corretos |
| 4 | Saída `gif` (estático e animado) | GIF animado redimensionado mantém durações/loop; foto→GIF com dithering aceitável |

Teste manual no padrão das outras tools:

```sh
echo '{"arguments":{"diretorio":"fotos","formato":"jpeg","largura":1200,"qualidade":"otima"},"workspace_root":"/tmp/ws"}' | python3 run.py
```

## 9. Riscos e mitigações

- **HEIC depende de `pillow-heif` (wheel com libheif):** wheels oficiais cobrem
  macOS arm64/x86_64; se o import falhar, a tool segue funcionando e reporta erro
  acionável apenas nos arquivos HEIC ("instale com `pip install pillow-heif`").
- **Lotes grandes vs. timeout:** 200 imagens × ~1 s cabe em 300 s; limite de 200
  entradas no schema evita estouros silenciosos — lotes maiores, o agente divide.
- **Modelo informar `largura` e `altura`:** a descrição do manifesto proíbe
  explicitamente e o erro do `run.py` é pedagógico, orientando escolher uma.
