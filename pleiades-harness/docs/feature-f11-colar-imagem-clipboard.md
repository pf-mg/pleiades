# F11 — Colar imagem da área de transferência como contexto (estilo Claude Code/Codex)

**Status:** Implementada (Fases 1–4; `pleiades_server` segue fora de escopo) — spike do §8 respondido em 2026-07-09, ver §8.1
**Data:** 2026-07-08
**Ordem de implementação:** independente da sequência corporativa F1–F10 (thread de capacidade multimodal do
Composer); sem dependência das features de colaboração.
**Requisitos relacionados:** RF-011 (escopo de arquivos por menção `@` — mesma disciplina de workspace/
confirmação de saída de conteúdo), RF-017 (política de inferência por projeto/thread)
**Documentos relacionados:** `feature-f7-ferramentas.md` (padrão de "spike obrigatório" seguido aqui),
`embedded-pi-spec.md`

---

## 1. Motivação

- Pedido direto do usuário: colar uma imagem da área de transferência como contexto de uma pergunta, ao estilo
  Claude Code/Codex. O harness já roteia conversas pelo Pi e por Ollama, e muitos modelos (locais e remotos) têm
  visão — falta o caminho de captura no Composer e a entrega multimodal até o modelo.
- Caso de uso pericial natural: colar um print de tela, foto de documento, captura de um laudo ou trecho de
  sistema, direto na conversa — sem salvar o arquivo manualmente e usar o picker `@` (RF-011) para depois
  selecioná-lo.

## 2. Descoberta de arquitetura — três caminhos de inferência distintos, três problemas diferentes

Antes de desenhar a UI, é preciso registrar que **"enviar uma imagem para o modelo" não é um único mecanismo**
no harness hoje — o código percorre três caminhos completamente diferentes conforme a rota de inferência da
sessão (`realBackend.ts`):

| Rota (`InferencePath`) | Como a mensagem é montada | Suporte a conteúdo binário hoje |
|---|---|---|
| `local_only` | Harness chama Ollama/LM Studio **diretamente** (`OllamaClient.chatStream`, `packages/core/src/ollama.ts`) com `ChatTurn { role, content: string }` — **sem Pi no meio**. | Nenhum — payload é `{model, messages, stream:true}` só texto. Ollama real aceita `images: string[]` (base64) por mensagem; a integração atual não usa esse campo. |
| `pi_provider` | Harness invoca o **Pi como subprocesso** (`piHarness.ts` → `piArgs`); menções anexadas (`FileMention.attach=true`) viram argumento `@caminho_relativo` e é o **próprio Pi** quem lê o arquivo do disco — o harness nunca vê os bytes. | Desconhecido — nunca testamos se o Pi embute um `@arquivo.png` como bloco multimodal para o provedor (Anthropic/OpenAI/etc.) ou apenas falha/lê como texto. **Requer spike (§8).** |
| `pleiades_server` | Harness envia `{model, messages:[{role, content:string}]}` para o servidor (`packages/core/server.ts` → `pleiades-server/app/orchestrator/jobs.py`, que hoje só repassa `{"role":"user","content":prompt}` — texto puro, sem histórico multi-turno). | Nenhum — exigiria mudar o contrato harness↔servidor↔node em três repositórios (`pleiades-harness`, `pleiades-server`, o node que atende o job). Fora do escopo desta feature (§3). |

Essa tabela é o motivo de existir um item "Não objetivos" abaixo cobrindo `pleiades_server`: entregar os três
caminhos de uma vez seria um projeto bem maior que "colar imagem no composer".

## 3. Escopo

### Objetivos

1. Colar (Ctrl/Cmd+V) uma imagem da área de transferência no Composer → vira um **anexo de imagem** visível como
   miniatura, sem precisar do picker `@`/"+" de arquivo.
2. Persistir a imagem como arquivo real em local previsível (necessário para o caminho `pi_provider`, que lê por
   `@caminho` — ver §5).
3. Entregar a imagem como conteúdo multimodal real para `local_only` (Ollama `images: [base64]`) e, conforme o
   resultado do spike, para `pi_provider`.
4. Detectar quando o modelo/rota ativa **não** declara suporte a visão e bloquear o envio com aviso explícito —
   nunca enviar silenciosamente nem degradar para texto (ex.: nunca tentar OCR automático sem o usuário pedir).
5. Reaproveitar a governança já existente (confirmação de saída de conteúdo a destino não local, já usada para
   anexos de arquivo em `Composer.tsx`).

### Não objetivos (nesta feature)

1. **Suporte no caminho `pleiades_server`** — exigiria mudar o contrato harness↔servidor↔node (schemas do
   servidor, `orchestrator/jobs.py`, protocolo do node) para aceitar mensagens multimodais. Registrado como
   fast-follow explícito, não nesta entrega; a UI bloqueia com mensagem clara nessa rota (§7).
2. Edição de imagem (recorte/anotação) antes de enviar — cola e envia como está.
3. Colar vídeo ou áudio — apenas imagens estáticas (PNG, JPEG, WebP, GIF primeiro frame).
4. Drag-and-drop de arquivo de imagem do SO — a mesma infraestrutura de armazenamento (§5) serviria, mas o
   gatilho (evento `drop` em vez de `paste`) fica fora desta entrega; é a extensão natural mais barata para uma
   iteração seguinte.
5. OCR/pré-processamento da imagem no harness — a imagem vai crua para o modelo; extração de texto continua
   responsabilidade da ferramenta `ocr_documento` (F7) quando o modelo não tiver visão.

## 4. Contratos (zod, em `packages/contracts`)

```ts
/** Limite por imagem no MVP — evita estourar contexto/custo sem o usuário perceber. */
export const IMAGE_ATTACHMENT_MAX_BYTES = 8 * 1024 * 1024; // 8 MB

export const ImageAttachment = z.object({
  image_id: z.string(),
  /** Relativo ao workspace do projeto OU ao cwd standalone do Pi — ver §5. */
  relative_path: z.string(),
  mime_type: z.enum(['image/png', 'image/jpeg', 'image/webp', 'image/gif']),
  width: z.number().int().positive().nullable().default(null),
  height: z.number().int().positive().nullable().default(null),
  size_bytes: z.number().int().nonnegative(),
  /** Enum já pronto para 'drop' numa iteração futura (§3, não objetivo 4). */
  source: z.enum(['clipboard']).default('clipboard'),
  created_at: z.string(),
});
export type ImageAttachment = z.infer<typeof ImageAttachment>;
```

Extensões aditivas em contratos existentes:

```ts
export interface SendMessageInput {
  session_id: string;
  content: string;
  mentions: FileMention[];
  images: ImageAttachment[]; // novo — default [] nos call sites existentes
}
```

```ts
// Em ChatMessage — persistido para reabrir a sessão e mostrar a miniatura no histórico.
images: z.array(ImageAttachment).default([]),
```

**Detecção de visão do modelo:** reaproveita `ModelEndpoint.capabilities: string[]` já existente — convenção:
presença de `'vision'` = modelo aceita imagem. Nenhuma mudança de contrato aqui; ver §7 para o quão confiável é
essa informação em cada rota.

## 5. Onde a imagem colada vira arquivo

- **Sessão com projeto ativo:** grava em `<project_root>/.pleiades/pasted-images/<image_id>.<ext>` — pasta
  dentro do workspace, exigida pela mesma regra de RF-011 ("menções fora do workspace são bloqueadas") já que o
  Pi só lê `@caminho` dentro do cwd/workspace.
- **Sessão standalone (sem projeto):** grava em `~/.pleiades/pi-standalone/pasted-images/<image_id>.<ext>` —
  mesmo diretório que já é o cwd do Pi em modo standalone (`standaloneCwd()`, `piHarness.ts`), então
  `@pasted-images/<arquivo>` funciona pela mesma lógica.
- **`.gitignore`:** o harness já cria um `.gitignore` padrão ao inicializar um repositório
  (`DEFAULT_GITIGNORE`, `git.ts`), mas não mexe num `.gitignore` já existente. Adicionar `.pleiades/` a um
  `.gitignore` pré-existente do usuário é uma mudança de comportamento nova — ver questão em aberto §14.4 antes
  de implementar automaticamente.
- **Limpeza:** imagens coladas e nunca enviadas (usuário colou, depois apagou o texto ou trocou de sessão sem
  enviar) ficam órfãs no disco — política de limpeza é questão em aberto (§14).

## 6. Fluxo de captura (Composer)

- Handler `onPaste` no `<textarea>` do Composer: se `event.clipboardData.items` contém um item com
  `kind === 'file'` e `type` iniciando em `image/`, previne o comportamento padrão de colar texto, converte o
  `Blob` para bytes e chama o novo método de cliente `savePastedImage(sessionId, bytesBase64, mimeType)` (via
  IPC), que grava o arquivo conforme §5 e devolve o `ImageAttachment` pronto.
- Miniatura aparece nos chips do Composer, ao lado dos chips de `FileMention` existentes — mesmo padrão visual,
  com preview ao clicar e botão de remover.
- Funciona também sem projeto ativo (grava em standalone); só não funciona sem nenhuma sessão ativa — mesma UX
  implícita do resto do Composer.

## 7. Verificação de suporte a visão do modelo ativo

- **`local_only` (Ollama):** `ModelEndpoint.capabilities.includes('vision')` já vem do próprio Ollama
  (`/api/tags`/`/api/show` reportam `capabilities` nativamente para modelos como `llava`, `qwen2.5vl`,
  `gemma3`) — nenhum trabalho extra de detecção, só consumir o campo que já existe.
- **`pi_provider` (provedores autenticados):** o harness não introspecciona capacidades por modelo dos
  provedores externos hoje. Duas opções, a decidir conforme o spike (§8):
  - **MVP mínimo:** tabela estática curada no harness (ex.: famílias `claude-3-5-*`/`claude-4-*`,
    `gpt-4o*`/`gpt-4.1*`, `gemini-1.5*`/`gemini-2.*` = vision; resto = desconhecido → trata como sem visão).
  - **Robusta:** se o spike encontrar metadados de capacidade expostos pelo próprio Pi, preferir isso à tabela
    estática (evita ficar desatualizado a cada modelo novo lançado).
- **`pleiades_server`:** fora de escopo (§3). Se o usuário colar imagem nessa rota, a UI bloqueia o envio da
  imagem com mensagem clara: "Esta rota ainda não suporta imagens; troque para um modelo local ou provedor
  externo, ou remova a imagem colada."
- **Regra geral:** quando o modelo/rota não declara suporte a visão, o harness **nunca** envia a imagem
  silenciosamente nem a converte em texto (ex.: nunca dispara OCR automático sem pedido explícito — decisão
  silenciosa demais para contexto pericial). Bloqueia o envio com mensagem acionável até o usuário resolver
  (trocar de modelo ou remover a imagem).

## 8. Spike obrigatório (Fase 0)

Mesma disciplina do F7 §2/§7 (que já validou a API de extensões do Pi antes de desenhar o motor de ferramentas).
Perguntas a responder antes de fechar o desenho de `pi_provider`:

(a) Ao ler um `@arquivo.png` (mesmo mecanismo hoje usado por `FileMention.attach`), o Pi efetivamente embute a
    imagem como bloco multimodal na chamada ao provedor (Anthropic/OpenAI/etc.), ou apenas tenta ler como texto
    (lixo binário/erro)?
(b) O Pi expõe, para o modelo selecionado, alguma indicação de que ele suporta visão (ex.: metadados de um
    comando `pi models`, se existir) — evitaria depender da tabela estática curada do §7?
(c) Há limite de tamanho/formato que o Pi aceita para um `@arquivo` de imagem?
(d) Qual o comportamento quando o modelo **não** suporta visão e um `@imagem.png` é passado mesmo assim — erro
    claro, ou o Pi tenta enviar como texto (silencioso e ruim, o pior caso para §7)?

O resultado decide entre reaproveitar 100% o mecanismo `@relative_path` já existente (melhor caso, zero código
novo de transporte) ou implementar um mecanismo alternativo para anexos de imagem no Pi.

### 8.1 Resultado do spike (2026-07-09 — inspeção estática do Pi 0.80.3 embutido)

Respondido lendo o código-fonte do pacote embutido (`dist/cli/file-processor.js`, `dist/utils/image-*.js`,
`docs/usage.md`, `docs/models.md`, `@earendil-works/pi-ai/dist/api/transform-messages.js`) — sem chamadas reais:

- **(a) Sim — melhor caso.** `processFileArguments` detecta imagem por *sniffing de conteúdo* (não extensão)
  em qualquer `@arquivo` e a converte em anexo multimodal real (`{type:'image', mimeType, data:base64}`).
  Documentado oficialmente: `pi -p @screenshot.png "What's in this image?"`. O transporte reaproveita 100%
  o mecanismo `@relative_path`.
- **(b) Sim.** `pi --list-models` expõe a coluna `images`, que o harness **já** mapeia para a capability
  `'vision'` em `parsePiModelLine` (piHarness.ts) — a tabela estática curada do §7 é desnecessária.
  Para modelos custom do `models.json` (ex.: Ollama via Pi), o campo `input: ["text","image"]` por modelo
  declara visão; `ensureOllamaProvider` agora o preenche a partir das capabilities do `/api/tags`.
- **(c) Sem limite bloqueante.** PNG/JPEG/GIF/WebP nativos; BMP é convertido a PNG; PNG animado é rejeitado.
  O Pi auto-redimensiona para ≤2000×2000 px e ≤4,5 MB base64 (folga sob o limite de 5 MB da Anthropic),
  reduzindo qualidade/dimensões progressivamente — nunca falha por tamanho, degrada a resolução.
- **(d) Pior caso confirmado: degradação silenciosa.** Com modelo sem visão o Pi substitui a imagem pelo
  placeholder `(image omitted: model does not support images)` sem erro. Isso torna **obrigatório** o
  bloqueio no harness (§7) — implementado em duas camadas: banner bloqueante no Composer e checagem
  defensiva em `runInference` antes de qualquer rota.

## 9. Governança e segurança

- Mesma confirmação de saída de conteúdo não local já usada para anexos de arquivo (`Composer.tsx#submit`) —
  imagem colada conta no fluxo de confirmação antes do envio em rota não local (contagem exata é questão em
  aberto, §14.4).
- **Tamanho máximo por imagem:** 8 MB no MVP (`IMAGE_ATTACHMENT_MAX_BYTES`) — acima disso, bloqueia com
  mensagem. Redimensionamento automático antes de gravar é cogitado como parte do MVP (não fast-follow) — ver
  §14.3, já que é barato e evita o bloqueio no caso comum de captura de tela em 4K.
- **`payload_storage_policy`** (mesmo enum já usado por `ToolCall`/`HarnessEvent`): uma imagem colada pode
  conter documento sensível, rosto, placa de veículo etc. — o MVP grava sempre em claro no disco do projeto
  (mesma política de qualquer arquivo do workspace hoje); isso é uma limitação a documentar explicitamente, não
  resolvida por esta feature. Se surgir demanda pericial real por `redacted`/`encrypted_content` também para
  imagens, é trabalho futuro.
- `AuditEvent` para colagem e para envio de imagem — mesmo padrão já usado para anexo de arquivo.
- **F8 (prompt injection):** imagens não passam pelo scanner de texto hoje — lacuna conhecida (conteúdo visual
  não confiável não é escaneável pelo F8 atual). Fora de escopo desta feature; registrar como dependência
  futura se F8 ganhar análise de imagem.

## 10. API do cliente (`PleiadesClient`)

```ts
/** Grava os bytes colados como arquivo (regra do §5) e devolve o attachment pronto para enviar. */
savePastedImage(sessionId: string, bytesBase64: string, mimeType: string): Promise<ImageAttachment>;
/** Remove um attachment ainda não enviado (limpeza ao remover o chip antes do envio). */
discardPastedImage(imageId: string): Promise<void>;
```

`sendMessage` (já existente) passa a aceitar `images: ImageAttachment[]` dentro de `SendMessageInput`.

## 11. UI (`Composer.tsx` e arredores)

- Novo estado `images: ImageAttachment[]` no Composer, ao lado do `mentions` já existente.
- Handler `onPaste` no `<textarea>` (§6).
- Chip de imagem: miniatura pequena (não ícone genérico como os chips de arquivo) + botão remover; clique abre
  preview maior (modal simples, reaproveitável pelo histórico — §11 último item).
- Banner de saída de conteúdo não local (já existente, `nonLocal && mentions.some(...)`) passa a considerar
  também imagens coladas.
- Aviso inline quando o modelo ativo não declara visão e há imagem colada: banner de bloqueio explícito (não
  apenas desabilitar o botão "Enviar" sem explicação — o usuário precisa entender por quê).
- **Histórico (`Message.tsx`):** mensagens do usuário com imagem mostram a miniatura junto do texto ao reabrir a
  sessão, usando `ChatMessage.images`.

## 12. Plano de implementação (fases)

1. **Fase 0 — Spike Pi** (§8): responde as 4 perguntas; decide o desenho fino de `pi_provider`.
2. **Fase 1 — captura e armazenamento:** contrato `ImageAttachment`, `savePastedImage`/`discardPastedImage`,
   `onPaste` no Composer, chips com miniatura, persistência em disco (§5).
3. **Fase 2 — entrega em `local_only`:** `ChatTurn` (packages/core/src/ollama.ts) ganha `images?: string[]`
   (base64), `OllamaClient.chatStream` inclui o campo no payload de `/api/chat`, checagem de
   `capabilities.includes('vision')` antes de habilitar o envio.
4. **Fase 3 — entrega em `pi_provider`:** conforme resultado do spike — reaproveita `@relative_path` (melhor
   caso) ou implementa o mecanismo alternativo encontrado.
5. **Fase 4 — histórico e polish:** `ChatMessage.images` persistido/exibido, limpeza de órfãos, preview modal.
6. *(Fast-follow, fora desta entrega)* suporte em `pleiades_server` — exige mudança de contrato
   harness↔servidor↔node em três repositórios.

## 13. Critérios de aceite

- Colar um print no Composer numa sessão `local_only` com modelo cujo `capabilities` inclui `'vision'` (ex.:
  `llava`) → miniatura aparece, envio funciona, a resposta do modelo reflete o conteúdo da imagem.
- Colar imagem com modelo sem `'vision'` em `local_only` → bloqueio explícito antes do envio, nunca envia
  silenciosamente.
- Colar imagem em sessão `pleiades_server` → bloqueio explícito com mensagem de rota não suportada.
- Colar imagem maior que 8 MB → bloqueado com mensagem de tamanho (ou redimensionada automaticamente, se a
  questão §14.3 for resolvida nesse sentido).
- Fechar e reabrir a sessão → mensagem antiga com imagem mostra a miniatura (via `ChatMessage.images`).
- `preview:web` (mock) simula colar/remover imagem sem Electron real (ao menos a parte de UI/contrato; envio
  efetivo a um modelo real fica restrito ao app Electron com Ollama/Pi rodando).

## 14. Questões em aberto (para a sessão de detalhamento)

1. **Bloqueante:** resultado do spike (§8) — sem ele não dá para fechar o desenho de `pi_provider`.
2. Tabela estática de modelos com visão para `pi_provider` (curada à mão) é aceitável no MVP, ou vale esperar o
   spike resolver isso de forma dinâmica antes de liberar a feature nesse caminho?
3. Limite de 8 MB é adequado para capturas de tela em telas de alta resolução (4K)? Considerar redimensionamento
   automático (ex.: máx. 2000px no maior lado, via `sharp` ou canvas nativo do Electron) como parte do MVP em
   vez de bloquear — evita o caso comum de captura grande esbarrar no limite.
4. O contador da confirmação "saída de conteúdo não local" deve somar imagens e arquivos juntos, ou mostrar
   separado ("2 arquivo(s) e 1 imagem(ns) serão enviados")?
5. Escrever automaticamente `.pleiades/` num `.gitignore` **já existente** do projeto (não criado pelo harness)
   é aceitável, ou deve ser só uma sugestão/confirmação na primeira vez que uma imagem é colada nesse projeto?
6. Vale já tratar `Ctrl+V` de um caminho de arquivo de imagem copiado do explorador do SO como um attach de
   arquivo comum (picker `@`/"+") em vez de "imagem colada" nova? No Chromium, `clipboardData.items` costuma
   trazer `kind:'file'` com o Blob da imagem nos dois cenários — provavelmente o mecanismo desta feature já
   cobre ambos de graça; validar na prototipagem da Fase 1.
