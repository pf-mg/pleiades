# F13 — Applets governados (mini-aplicações visuais sob a governança do harness)

**Status:** Fases 0–3 implementadas (2026-07-13 — host, manifesto/launcher, bridge
completo com gates, hash/selos/atividade); fases 4–5 pendentes. Notas de implementação
e divergências da spec no §17.
**Data:** 2026-07-13
**Ordem de implementação:** proposta — após F7 Fase 4 (biblioteca) e F4 Fase 3; antes da
criação assistida vale ter F8 (prompt injection) ao menos parcialmente ativa
**Requisitos relacionados:** RF-007 (harness agêntico), RF-012 (ferramentas locais),
RF-013 (permission gates), RF-014 (sandbox), RF-017 (política de inferência por projeto)
**Documentos relacionados:** `features-overview.md`, `feature-f7-ferramentas.md`,
`feature-f4-analise-de-dados.md`, `feature-f6-automacoes.md`,
`feature-f8-prompt-injection.md`, `feature-f9-exportacao-importacao-de-recursos.md`,
`feature-f10-registro-de-recursos.md`, `feature-f12-importacao-de-clis.md`,
`pacotes-de-dominio-e-edicoes.md`, `embedded-pi-spec.md`

---

## 1. Motivação

O harness hoje entrega valor por **conversa**: o usuário pede, o modelo responde, tool
calls e artefatos aparecem no fluxo do chat. Isso cobre bem o trabalho exploratório, mas
deixa de fora uma classe inteira de tarefas que são **visuais e recorrentes**: acompanhar
um painel de dados que se atualiza, preencher um formulário estruturado, revisar uma
lista de achados, navegar por um inventário de arquivos.

O mercado já se moveu nessa direção (Artifacts do Claude, Apps no ChatGPT). Competir em
"plataforma de apps genérica" seria chegar atrasado. O ângulo que só o PLEIADES tem — e
que esta feature explora — é o **applet governado**: uma mini-aplicação que roda dentro
do harness e cujo acesso a arquivos, inferência e ferramentas passa **pelos mesmos gates,
perfis de sigilo e trilha de auditoria** de todo o resto. Nenhum concorrente oferece "o
app que a IA criou para você é auditável e não escapa do perímetro do projeto".

Três observações estruturam a proposta:

1. **O embrião já existe.** Os artefatos do F4 (`data_table`, `chart`, `image` — contrato
   `DataArtifact`) já são "pedaços de UI" gerados por conversa. O applet é a evolução
   natural: um artefato que ganha vida própria, persiste fora da conversa e reage a
   interação do usuário.
2. **Não criar um segundo ecossistema.** A F7 já resolveu empacotamento, instalação
   (pasta/Git/npm), hash, selos de permissão, habilitação por projeto/thread e gates.
   O applet **reutiliza o mesmo pacote**: é um `ToolPackage` com uma face visual.
   Com isso, F9 (export/import), F10 (registro do time) e os pacotes de domínio
   funcionam para applets sem trabalho adicional.
3. **A API nativa do navegador não serve.** A ideia original ("páginas HTML usando a
   File System Access API do Chrome/Edge para gravar na pasta do projeto") daria à página
   acesso *bruto* ao filesystem, **por fora** dos gates e da auditoria — exatamente o que
   o harness existe para evitar. A resposta desta spec é um **bridge mediado**
   (`window.pleiades`): a página nunca toca o disco; ela *pede* ao harness, e o harness
   aplica política, gate e auditoria antes de executar.

## 2. O que é um applet (explicação simples)

Um applet é uma **página HTML que roda numa "sala de vidro" dentro do harness**:

- ela **vê** apenas o que o harness entrega pelo guichê (o bridge `window.pleiades`);
- ela **não tem** internet, não tem acesso ao Node.js, não enxerga o disco;
- tudo o que ela pede (ler arquivo, gravar arquivo, chamar um modelo de IA, executar uma
  ferramenta F7) passa pelo guichê, onde valem as regras do projeto — e fica registrado.

Do ponto de vista do usuário, um applet aparece como um card na aba **Applets** do
projeto; clicar abre a mini-aplicação em tela cheia dentro do app. Exemplos concretos:

| Applet | O que faz | O que pede ao harness |
|---|---|---|
| Painel de dados | Dashboard com tabelas/gráficos do F4 que se re-executam ao abrir | ler fontes de dados, executar `executar_sql` |
| Formulário de caso | Edita um JSON estruturado do projeto (metadados de caso, checklist) | ler e gravar 1 arquivo JSON |
| Triagem de achados | Lista entidades extraídas (F7) com botões aprovar/descartar | ler dataset, gravar decisões |
| Revisor de texto | Cola-se um trecho; o modelo aponta problemas conforme uma persona | inferência (com teto de sigilo) |
| Galeria de evidências | Miniaturas dos arquivos de imagem do workspace com anotações | listar/ler arquivos, gravar anotações |

**Diferença entre ferramenta e applet:** a ferramenta F7 é uma capacidade para **o
modelo** invocar (headless, schema tipado, roda e termina). O applet é uma interface para
**o humano** usar (visual, persistente, interativa). São duas faces do mesmo pacote: um
pacote pode ter só a face tool, só a face applet, ou as duas (ex.: o pacote
`extrair_entidades` traz a tool para o modelo **e** o applet de triagem para o perito).

## 3. Decisões estruturantes

1. **Um pacote, duas faces.** Applet não é um novo tipo de recurso com registro próprio;
   é um bloco opcional `applet` no `tool.json` de um `ToolPackage`. `execution` (face
   tool) passa a ser opcional quando `applet` está presente; pelo menos uma das faces é
   obrigatória. Instalação, hash, selos, habilitação por projeto/thread, export (F9),
   registro (F10) e pacotes de domínio: tudo herdado da F7 sem duplicação.
2. **Bridge mediado, nunca API nativa de filesystem.** O HTML do applet roda em webview
   sandboxed sem integração Node e sem rede. A única porta para o mundo é
   `window.pleiades`, cuja implementação real vive no processo **main** do Electron
   (nunca confiar no renderer). File System Access API, `fetch` externo, `XMLHttpRequest`
   e WebSocket ficam bloqueados por CSP e por sessão de rede negada.
3. **Sem rede no v1, sem exceção.** Applet que "precisa de internet" não existe nesta
   fase. Se um fluxo exigir dado externo, ele entra via ferramenta F7/F12 com
   `network: true` e gate próprio — o applet chama a ferramenta, não a rede.
4. **Governança pelo mais restritivo.** Como em toda a plataforma: vale sempre o mais
   restritivo entre política central, perfil de sigilo do projeto, teto da persona,
   manifesto do applet e decisão do usuário no gate. O manifesto declara o **máximo** que
   o applet pode pedir; nunca amplia nada.
5. **Gates renderizam fora do vidro.** Diálogos de permissão, confirmações de escrita
   (diff) e avisos de sigilo são desenhados pelo **harness**, na UI própria, nunca dentro
   da webview — um applet malicioso não consegue desenhar um gate falso convincente
   porque o gate verdadeiro tem lugar fixo e visual próprio fora da área do applet.
6. **Fail closed.** Sem manifesto válido, sem permissão declarada, sem resposta do
   usuário no gate, chamada fora do schema → a operação não acontece e o applet recebe
   um erro estruturado. Igual ao shim da F7 Fase 3.

## 4. Escopo

### Objetivos

1. **Superfície de execução (host):** webview sandboxed com CSP restritiva, servida por
   protocolo customizado que só enxerga a pasta do applet instalado.
2. **Bridge `window.pleiades` v1:** contexto do projeto, leitura/listagem de arquivos do
   workspace, escrita gated com diff, inferência governada, execução de ferramentas F7
   habilitadas, armazenamento próprio do applet (chave/valor pequeno).
3. **Extensão do manifesto F7:** bloco `applet` no `tool.json`, com `execution` opcional.
4. **UI:** galeria de applets do projeto (cards + abertura em tela cheia), selos de
   permissão iguais aos de ferramentas, tema claro/escuro herdado.
   > **Emenda 2026-07-13:** a "aba Applets" original foi substituída por um **launcher
   > na barra do projeto** (galeria em overlay) + gestão na aba **Recursos** — ver
   > `feature-aba-recursos.md`.
5. **Applets do sistema:** 2–3 applets embutidos que provam o conceito e viram material
   de demonstração (painel de dados F4 persistente; formulário sobre JSON do projeto).
6. **Auditoria completa:** toda chamada de bridge relevante gera `AuditEvent` com applet,
   hash do pacote, operação, alvo e resultado.

### Não objetivos (nesta feature)

- **Rede para applets** (nem mesmo com allowlist) — reavaliar depois da sandbox RF-014 e
  do modelo de rede por destino (loopback × institucional × internet) do Core.
- **Applet embutido na conversa como artefato interativo** — o v1 abre applet em aba;
  direção futura decidida no §16.4: applets minimizados no mesmo host, quando chegar a
  hora; artefatos F4 continuam como estão até lá.
- **Criação assistida por IA dentro do harness** — é a Fase 5 do plano (§14), depois que
  host, bridge e gates estiverem maduros; não faz parte do MVP.
- **Loja/distribuição pública** — distribuição é a existente: pasta/Git/npm (F7), bundle
  (F9), registro do time (F10), pacote de domínio.
- **Editor de código embutido** — quem quiser editar o applet usa o editor que preferir;
  o harness no máximo abre a pasta.
- **Visualizador genérico de arquivos** (imagens, PDF, Office) — feature própria (F14
  futura); o host desta spec é a fundação para a parte HTML dela (§13).

## 5. Conceito e formato do pacote

Mesmo layout de pasta da F7, com a face visual ao lado da face executável:

```
triagem-entidades/
├── tool.json          # manifesto único (obrigatório)
├── run.py             # face tool (opcional — presente se houver "execution")
├── applet/
│   ├── index.html     # entrada da face applet (referenciada no manifesto)
│   ├── app.js         # opcional — o applet pode ser um único index.html
│   └── styles.css
└── README.md
```

### `tool.json` estendido (manifesto)

Campos novos comentados; os demais são exatamente os da F7 §2.

```jsonc
{
  "name": "triagem_entidades",
  "title": "Triagem de entidades",
  "description": "Revisa entidades extraídas (CPF, CNPJ, IP...) com aprovação item a item.",
  "version": "1.0.0",

  // FACE TOOL (F7) — opcional quando houver "applet".
  // Se presente, funciona exatamente como hoje (schema, subprocess, shim do Pi).
  "parameters": { /* ... */ },
  "execution": { /* ... */ },

  // FACE APPLET (F13) — opcional quando houver "execution".
  "applet": {
    "entry": "applet/index.html",       // caminho relativo à pasta do pacote
    "display": {
      "icon": "🔍",                      // emoji ou arquivo dentro do pacote
      "category": "análise"              // agrupamento na galeria (livre)
    },
    // Ferramentas F7 que o applet pode invocar via bridge. Só entram as que
    // TAMBÉM estiverem habilitadas para o projeto/thread — vale o mais restritivo.
    "uses_tools": ["extrair_entidades"],
    // Inferência: ausente = applet não chama modelo nenhum.
    "inference": {
      "purpose": "Classificar entidades ambíguas",  // exibido no gate e no card
      "max_calls_per_minute": 6                      // teto declarado (harness impõe o menor entre este e o global)
    },
    // Quota do armazenamento próprio (chave/valor). Teto global do harness: 1 MB (1024 KB).
    "storage_quota_kb": 64
  },

  // PERMISSÕES — mesmo bloco da F7, valendo para as DUAS faces.
  "permissions": {
    "filesystem": "workspace_write",     // none | workspace_read | workspace_write
    "network": false,                    // para applets, SEMPRE false no v1 (rejeitado se true sem execution)
    "runs_external_binary": false
  },

  "requirements": { /* igual F7 — diagnóstico de binários/pacotes da face tool */ }
}
```

Regras de validação do manifesto (em `parseToolManifest`, estendido):

- pelo menos uma face (`execution` ou `applet`) presente;
- `applet.entry` deve resolver para um arquivo **dentro** da pasta do pacote (mesma regra
  anti-escape dos caminhos de workspace);
- `applet` + `permissions.network: true` → **rejeitado** (rede é privilégio de face tool,
  e mesmo lá com gate);
- `uses_tools` só admite nomes válidos de tool (`[a-z0-9_]+`); a resolução para tools
  realmente instaladas/habilitadas acontece em runtime, não na instalação.

## 6. A superfície de execução (host)

Como o HTML roda de forma que a "sala de vidro" seja de vidro mesmo:

1. **Protocolo customizado.** O harness registra `pleiades-applet://` (via
   `protocol.handle` do Electron). Uma URL como
   `pleiades-applet://<applet_id>/applet/index.html` serve **apenas** arquivos contidos
   na pasta do pacote instalado (normalização de caminho + verificação de prefixo, mesma
   lógica do `fs-workspace.ts`). Nada de `file://` — isso elimina por construção o risco
   de a página referenciar arquivos arbitrários do disco.
2. **Webview sandboxed.** O applet carrega numa `WebContentsView`/`<webview>` com
   `sandbox: true`, `contextIsolation: true`, `nodeIntegration: false` e uma **session
   própria** (partition por applet) com handler de rede que nega qualquer request cujo
   esquema não seja `pleiades-applet:`.
3. **CSP restritiva** injetada pelo protocolo em toda resposta HTML:
   `default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'none'`.
   Traduzindo: scripts e estilos só do próprio pacote (inline permitido para viabilizar
   applets de arquivo único, como os Artifacts fazem); imagens locais; **nenhuma**
   conexão de rede (`fetch`/XHR/WebSocket morrem aqui, além do bloqueio da session).
4. **Preload do bridge.** Um preload dedicado (não o preload do app principal) expõe
   `window.pleiades` via `contextBridge`. O preload é burro de propósito: só serializa a
   chamada e repassa por IPC ao main. **Toda** validação, política, gate e auditoria
   acontecem no main — o renderer do applet é considerado hostil por padrão.
5. **Tema herdado.** O host injeta as variáveis CSS do design system (papel quente /
   verde floresta, claro/escuro, fontes) como `:root { --pleiades-* }` + atributo
   `data-theme`. Applets bem-comportados usam as variáveis e ficam com cara nativa;
   applets que ignoram continuam funcionando, só ficam feios.

## 7. O bridge `window.pleiades` (API v1)

Todas as funções retornam Promise e podem rejeitar com erro estruturado
`{ code, message }` (ex.: `PERMISSION_DENIED`, `OUT_OF_WORKSPACE`, `QUOTA_EXCEEDED`,
`GATE_TIMEOUT`, `TOOL_NOT_ENABLED`). Códigos estáveis fazem parte do contrato.

### 7.1 Contexto (sempre disponível, somente leitura)

```ts
pleiades.context.get(): Promise<{
  applet: { id: string; name: string; version: string };
  project: { id: string; name: string; sigilo_profile: string };
  theme: 'light' | 'dark';
  locale: string;                    // 'pt-BR'
  capabilities: {                    // o que ESTE applet pode, já resolvido pelo mais restritivo
    filesystem: 'none' | 'workspace_read' | 'workspace_write';
    inference: boolean;
    tools: string[];                 // uses_tools ∩ habilitadas no projeto/thread
  };
}>
```

`capabilities` permite ao applet desabilitar botões de antemão em vez de falhar na hora —
melhor experiência, mesma segurança (o main revalida tudo de qualquer forma).

### 7.2 Workspace (arquivos do projeto)

| Função | Exige no manifesto | Gate | Observações |
|---|---|---|---|
| `workspace.list(glob?)` | `workspace_read` | não | mesma varredura boundary-checked do `fs-workspace.ts`; ignora `.git/` etc. |
| `workspace.read(path)` | `workspace_read` | não | equivale à leitura de menção `@`; limite de 20 MB por arquivo (binário via base64) |
| `workspace.write(path, content)` | `workspace_write` | **sim — diff** | ver abaixo |
| `workspace.watch(glob, cb)` | `workspace_read` | não | **fora da v1** (§16.6) — reservado; botão "Atualizar" do applet cobre o MVP |

**Escrita com diff (o coração da governança de applets):** `workspace.write` **não grava
direto**. O main computa o diff contra o arquivo atual e dispara o fluxo de aprovação de
escrita **já existente** (`PermissionRequest.kind='write'` + UI de diff usada pelo Pi e
pela F7 Fase 3). O usuário vê "Applet *Triagem de entidades* quer gravar
`decisoes.json`" com o diff completo, aprova ou nega, e a Promise resolve/rejeita.
Caminho fora do workspace → bloqueio e auditoria, mesma regra das menções `@`.

Para não transformar uso legítimo em fadiga de clique: aprovação pode valer **por
arquivo + applet + sessão de uso** ("continuar permitindo que este applet grave neste
arquivo até eu fechá-lo"), escolha exposta no próprio gate — espelha o cache de
aprovações de rede da F7 Fase 3 (`sessionNetworkGrants`).

### 7.3 Inferência governada

```ts
pleiades.infer(req: {
  system?: string;
  messages: { role: 'user' | 'assistant'; content: string }[];
  json_schema?: object;              // se presente, resposta validada contra o schema
}): Promise<{ text: string; json?: unknown; route: string; model: string }>
```

Regras:

- o applet **não escolhe modelo nem rota**: o harness resolve pela política do projeto
  (RF-017), exatamente como uma conversa faria. Projeto `local_strict` → só rota local.
  O nome da rota/modelo volta na resposta e aparece na UI (ponto colorido com o hue do
  caminho: verde/azul/violeta/terracota — vocabulário visual já existente);
- **primeira chamada de inferência do applet na sessão de uso → gate** ("Este applet quer
  usar IA: *Classificar entidades ambíguas* — rota local (Ollama)"). As seguintes ficam
  cobertas pela aprovação, com contador visível;
- rate limit: menor valor entre `max_calls_per_minute` do manifesto e o teto global;
- sem streaming na v1 — Promise única (§16.5); `onChunk` pode entrar na Fase 2+ se um
  applet real precisar de texto longo;
- cada chamada gera `AuditEvent` (applet, rota, modelo, tamanho de entrada/saída,
  duração) respeitando `payload_storage_policy`;
- **atenção F8:** conteúdo que o applet manda para `infer` pode conter texto hostil
  (veio de arquivo do workspace). O retorno é **dado**, não comando: o harness nunca
  interpreta a resposta como instrução, e a spec do applet recomenda renderizar via
  `textContent` (não `innerHTML`). A checagem de injection da F8 se aplica aqui quando
  existir.

### 7.4 Ferramentas F7

```ts
pleiades.tools.run(name: string, args: object): Promise<{ result: unknown }>
```

- só funciona para `name` presente em `capabilities.tools` (interseção manifesto ∩
  habilitadas no projeto/thread);
- argumentos validados contra o JSON Schema da tool **antes** de executar (igual F7);
- os gates da própria tool valem normalmente: tool com `workspace_write` pede aprovação
  de escrita, com `network: true` pede gate de rede — o applet não "lava" permissão de
  ninguém, apenas dispara o mesmo fluxo;
- a execução aparece na UI de atividades como tool call, com origem "applet X".

### 7.5 Armazenamento próprio

```ts
pleiades.storage.get(key: string): Promise<unknown>
pleiades.storage.set(key: string, value: unknown): Promise<void>   // rejeita se estourar a quota
pleiades.storage.keys(): Promise<string[]>
```

Estado interno do applet (preferências, rascunhos, layout do dashboard), escopado por
**projeto + applet**, persistido no store (`~/.pleiades/store.json`, seção `applet_storage`,
alvo SQLite depois como todo o resto). Quota do manifesto, teto global 1 MB (§16.7). Não é
lugar de dado do usuário — dado do usuário vive em arquivo do workspace, visível e
versionável; o gate de escrita existe justamente para isso.

### 7.6 O que o bridge deliberadamente NÃO tem

- `fetch`/rede em qualquer forma;
- caminho absoluto ou fora do workspace (nem para leitura);
- escolha de modelo/rota/credencial na inferência;
- execução de subprocess ou shell;
- acesso a outras conversas, outros projetos, segredos ou configurações do harness;
- APIs de UI do harness (abrir diálogos nativos, notificações) na v1 — evita que applet
  imite interface do sistema (§3, decisão 5).

## 8. Modelo de segurança

### 8.1 Ameaças principais

| # | Ameaça | Mitigação |
|---|---|---|
| A1 | Applet malicioso exfiltra dados do projeto | sem rede (CSP + session); única saída de dados é escrita gated com diff visível |
| A2 | Applet lê além do devido | leitura limitada ao workspace boundary-checked; `filesystem: none` não lê nada |
| A3 | Applet grava/destrói arquivo do projeto | toda escrita passa por diff + aprovação; auditoria com hash do pacote |
| A4 | Applet finge ser o harness (gate falso, "aprovado!") | gates verdadeiros renderizam fora da webview, em chrome próprio do app (§3.5) |
| A5 | Prompt injection: arquivo hostil → `infer` → resposta manipula o fluxo | resposta é dado, nunca comando; recomendação `textContent`; F8 quando ativa; o applet não tem capacidade de agir fora do que o manifesto já limita |
| A6 | XSS dentro do applet (renderizou HTML vindo de arquivo/modelo) | dano contido na própria sala de vidro: mesmo "dominado", o applet continua sem rede e sem poderes além do manifesto — os gates continuam valendo |
| A7 | Pacote adulterado após instalação | hash SHA-256 do pacote (F7 Fase 3) verificado ao abrir o applet; divergência → applet não abre, aviso ao usuário |
| A8 | Applet gerado por IA a partir de conteúdo não confiável | fase de criação assistida marca origem `generated_local`, exibe aviso e exige revisão do manifesto antes de habilitar (§12.3) |
| A9 | Fadiga de aprovação (usuário clica "sim" sem ler) | aprovações com escopo claro (arquivo+applet+sessão), diffs legíveis, selos permanentes no card e na janela do applet |

### 8.2 Invariantes (não negociáveis)

1. O renderer do applet é **não confiável**: toda decisão de política vive no main.
2. Nenhuma chamada de bridge executa sem manifesto validado + permissão declarada +
   política do projeto permitindo + gate aprovado (quando exigido). **Fail closed.**
3. Applet nunca acessa rede, nem loopback, no v1.
4. Applet nunca vê caminho fora do workspace do projeto onde está aberto.
5. Gate verdadeiro nunca renderiza dentro da webview do applet.
6. Toda operação com efeito (escrita, inferência, tool call) gera `AuditEvent` com
   identidade e hash do applet.
7. O manifesto declara o teto; a permissão efetiva é sempre a **interseção** com projeto,
   persona e política central. Instalar ou habilitar um applet não amplia nada.
8. Quando a sandbox RF-014 chegar, o host do applet herda o confinamento — registrar
   como dependência, igual F7 §4.

## 9. Contratos e API (esboço)

Seguindo a cadeia de camadas padrão (`contracts` → `json-store` → `realBackend.ts` →
`main/index.ts` allowlist IPC → `preload` → `client.ts` → `store.tsx` → componentes;
mock `shared/backend.ts` atualizado junto para o `preview:web` continuar funcional —
no preview web, applets abrem com bridge simulado somente leitura).

```ts
// packages/contracts — extensões
export const AppletManifest = z.object({
  entry: z.string(),
  display: z.object({ icon: z.string().optional(), category: z.string().optional() }).optional(),
  uses_tools: z.array(z.string().regex(/^[a-z0-9_]+$/)).default([]),
  inference: z.object({
    purpose: z.string(),
    max_calls_per_minute: z.number().int().min(1).max(60).default(6),
  }).optional(),
  storage_quota_kb: z.number().int().min(1).max(1024).default(64),
});
// ToolManifest ganha `applet: AppletManifest.optional()` e a regra "pelo menos uma face".

// PleiadesClient — métodos novos
listApplets(projectId: string): Promise<AppletSummary[]>;       // ToolPackages com face applet, já filtrados por habilitação
openApplet(projectId: string, appletId: string): Promise<AppletSessionInfo>;  // valida hash, resolve capabilities, cria sessão de uso
closeApplet(sessionToken: string): Promise<void>;               // encerra sessão (limpa aprovações por sessão)

// Canal do bridge (IPC dedicado, fora do PleiadesClient da UI principal):
// applet-bridge:call { sessionToken, method, args } → validação zod por método no main.
```

A **sessão de uso** (`sessionToken`) é o que delimita as aprovações "até fechar o
applet": abrir o applet cria a sessão; fechar (ou fechar o app) revoga tudo.

## 10. UI

- **Galeria de applets do projeto** *(emenda 2026-07-13 — era "aba Applets"; abre por
  um launcher na barra do projeto, ver `feature-aba-recursos.md`)*: cards com ícone,
  título, descrição, selos de permissão iguais aos de ferramentas + selo de inferência
  quando houver, status de hash/origem. Card de applet desabilitado no projeto aparece
  esmaecido com o motivo.
- **Applet aberto:** ocupa a área principal com uma **barra do harness** no topo (fora
  da webview): nome + ícone, selos ativos, contador de chamadas de inferência da sessão,
  ponto colorido da rota usada, botão "Atividade" (audit trail filtrado por este applet)
  e botão fechar. Essa barra é o "chrome de confiança" — o que estiver abaixo dela é o
  applet; o que estiver nela é o harness.
- **Gates:** os fluxos existentes (aprovação de escrita com diff, permissão de
  inferência) aparecem como hoje, no chrome do app, com a identificação do applet
  requisitante em destaque.
- **Skills & Ferramentas:** a view existente passa a mostrar o selo "applet" nos pacotes
  com face visual; instalação/remoção/diagnóstico continuam lá (fonte única de gestão).
- **Idioma:** pt-BR, como o restante do app.

## 11. Applets do sistema (embutidos)

Dois applets de primeira parte, instalados com o harness (origem `builtin`, sem gate de
instalação, mas com os mesmos gates de execução), que provam o conceito e calibram o
bridge antes de abrir a criação a terceiros:

1. **Painel de dados** (`painel_de_dados`): materializa a evolução natural do F4 — o
   usuário "fixa" tabelas/gráficos gerados na conversa (botão "Fixar no painel" no
   artefato) e o applet re-executa as consultas DuckDB ao abrir, via
   `tools.run('executar_sql', ...)`. Permissões: `workspace_read` + tools F4. É o applet
   de maior efeito-demo com menor risco.
2. **Formulário de projeto** (`formulario_json`): edita um arquivo JSON do workspace com
   base num schema (formulário gerado automaticamente: campos, tipos, validação).
   Permissões: `workspace_read` + `workspace_write` (1 arquivo). É o applet que exercita
   o fluxo de escrita com diff de ponta a ponta.

Candidato a terceiro (decidir depois dos dois primeiros): **triagem de achados** sobre
datasets do F7 §11.2 (uma linha por entidade/arquivo/segmento, com aprovar/descartar) —
já apontando para o pacote pericial.

## 12. Ciclo de vida

### 12.1 Instalação e habilitação

Idênticas à F7: instalar por pasta/Git/npm, manifesto exibido com permissões em
destaque (agora incluindo a seção applet), hash calculado e persistido, habilitação por
projeto/thread com a mesma UI de herança. Um pacote com as duas faces é habilitado como
unidade (questão em aberto 2 discute granularidade).

### 12.2 Distribuição

De graça, por construção: export/import F9 (pacote = pasta, igual skills/tools), registro
do time F10, e inclusão em `DomainPack.resources.tools` (o pacote de domínio
`pleiades-knowledge` pode embarcar um applet de revisão de vault; o `pleiades-cyber`, um
de triagem de IOCs).

### 12.3 Criação assistida por IA (Fase 5 — visão)

O fluxo que transforma o harness em fábrica dos próprios applets:

1. Usuário: "Novo applet" → descreve o que quer em conversa;
2. O Pi gera a pasta (manifesto + HTML) num diretório de rascunho gerenciado;
3. Preview imediato na sala de vidro (bridge em modo leitura durante o rascunho);
4. "Instalar" → fluxo normal de instalação com manifesto exibido, origem
   `generated_local`, hash, e aviso F8 quando houver conteúdo não confiável envolvido na
   geração;
5. Iteração: "adicione um filtro por data" → o Pi edita, preview atualiza.

Pré-requisitos deliberados: host/bridge maduros (Fases 1–3), gates estáveis, e um guia de
estilo de applet (variáveis de tema, `textContent`, uso do bridge) que entra no contexto
do Pi como skill — é o que garante que applets gerados nasçam bem-comportados.

## 13. Relação com o visualizador de arquivos (F14 futura)

O host desta spec (protocolo customizado + webview sandboxed + CSP) é exatamente a
infraestrutura necessária para **visualizar HTML do workspace com segurança** — um
"visualizador de HTML" é um caso degenerado de applet sem bridge. A futura F14
(visualizador de imagens, PDF, Office) deve reutilizar este host para HTML e acrescentar
renderizadores específicos (pdf.js etc.) para os demais formatos. Registrado aqui para a
F14 não reinventar a superfície.

## 14. Plano de implementação (fases)

0. **Spike do host (obrigatório, ~1–2 dias):** protocolo `pleiades-applet://` +
   webview sandboxed + preload com `context.get()`. Validar com um applet de teste que:
   (a) Node/`require` inacessíveis; (b) `fetch` externo e loopback bloqueados;
   (c) `file://` e path traversal no protocolo bloqueados; (d) tema injetado funciona.
   Resultado do spike confirma ou ajusta o desenho do §6.
1. **Fase 1 — host + bridge de leitura:** manifesto estendido (`parseToolManifest`),
   aba Applets, `context` + `workspace.list/read` + `storage`, sessão de uso,
   auditoria de abertura/fechamento. Applet do sistema **painel de dados** em modo
   somente leitura (sem re-execução — mostra artefatos fixados).
2. **Fase 2 — efeitos governados:** `workspace.write` com diff + aprovação por
   arquivo/sessão; `infer` com gate de primeira chamada, rate limit e ponto de rota;
   `tools.run` com interseção de habilitação. Applet **formulário de projeto** completo;
   painel de dados ganha re-execução via `executar_sql`.
3. **Fase 3 — gestão e polimento:** verificação de hash ao abrir (A7), selos na view
   Skills & Ferramentas, trilha "Atividade" filtrada por applet, mock do preview:web,
   testes (parse do manifesto, boundary do protocolo, validação zod por método do bridge).
4. **Fase 4 — distribuição:** export/import via F9, publicação no registro F10, inclusão
   em DomainPack; documentação "como escrever um applet" com exemplo vivo em
   `docs/examples/applets/`.
5. **Fase 5 — criação assistida por IA** (§12.3), condicionada a F8 parcial e ao guia de
   estilo de applet.

## 15. Critérios de aceite

- Instalar pacote com face applet por pasta → card aparece na aba Applets do projeto;
  abrir → HTML renderiza com tema herdado; `context.get()` reflete capabilities corretas.
- No applet aberto: `fetch('https://...')` e `fetch('http://127.0.0.1:...')` falham;
  `require`/`process` indefinidos; `pleiades-applet://../../` e equivalentes → erro.
- `workspace.read('../fora.txt')` → `OUT_OF_WORKSPACE`, auditado, applet segue vivo.
- `workspace.write` exibe diff no chrome do harness; negar → Promise rejeita com
  `PERMISSION_DENIED` e nada foi gravado; aprovar "até fechar" → segunda escrita no mesmo
  arquivo não pede de novo; fechar e reabrir o applet → pede de novo.
- Primeira chamada de `infer` numa sessão de uso → gate com propósito e rota; projeto
  `local_strict` nunca resolve para rota remota; contador e ponto de rota visíveis na
  barra do applet.
- `tools.run` de tool não habilitada na thread → `TOOL_NOT_ENABLED`, sem execução.
- Pacote adulterado no disco (hash divergente) → applet não abre, aviso claro.
- Toda operação acima presente na auditoria com applet, hash e resultado.
- Applet desabilitado no projeto → não abre e não aparece ativo; `preview:web` mostra a
  galeria com bridge simulado sem crash.

## 16. Questões em aberto — decisões do detalhamento (2026-07-13)

Todas as questões foram decididas com o usuário em 2026-07-13; a implementação está
liberada a partir da Fase 0.

1. ~~Nome do manifesto~~ → **manter `tool.json`**. Zero quebra na F7 já implementada
   (parser, instalação, hash); renomear só se/quando houver uma terceira face.
2. ~~Granularidade de habilitação~~ → **como unidade** no MVP. Habilitar o pacote liga as
   duas faces; granularidade por face só se surgir demanda real.
3. ~~Escopo da aprovação de escrita~~ → **arquivo + applet + sessão de uso**, como
   proposto no §7.2. Por chamada foi considerado seguro demais para o custo em fadiga;
   por applet inteiro, arriscado demais (o diff deixaria de ser visto por gravação).
4. ~~Applet na conversa~~ → **direção registrada: applets minimizados no mesmo host**
   quando artefatos interativos chegarem ao chat (fora do MVP). Evita um segundo
   mecanismo de UI interativa; artefatos F4 continuam como estão até lá.
5. ~~Streaming em `infer`~~ → **Promise única na v1**. Os casos mapeados (classificar,
   revisar, extrair) são curtos; `onChunk` será reavaliado na Fase 2+ se um applet real
   precisar de texto longo.
6. ~~`workspace.watch`~~ → **fora da v1**. Painel de dados re-executa ao abrir + botão
   "Atualizar"; watch entra quando houver demanda real (ex.: Rotinas F6 gravando
   datasets enquanto o dashboard está aberto).
7. ~~Quotas~~ → **ajustadas na validação**: storage por applet **1 MB** (teto do
   manifesto 1024 KB; default 64 KB), leitura **20 MB por arquivo**, inferência
   **6 chamadas/min**. Valores centralizados em constantes únicas (`packages/contracts`)
   para ajuste futuro sem refatorar.
8. ~~Janela destacável~~ → **só área principal no MVP**. Janela própria do SO exigiria
   replicar o chrome de confiança e a gestão de sessão de uso; pode vir depois sem
   quebrar nada.

## 17. Notas de implementação (Fases 0–3 — 2026-07-13; seção adicionada em 2026-07-16)

- **Host** (`apps/desktop/src/main/appletProtocol.ts` + `appletHost.ts`): protocolo
  `pleiades-applet://` com boundary testado (`appletProtocol.test.ts`, roda no
  `npm test`), webview sandboxed com session por applet, CSP injetada, tema herdado.
  Applet de teste do spike em `apps/desktop/resources/applets/spike-teste/`.
- **Manifesto e contratos** (`packages/contracts`): `AppletManifest`, `AppletSummary`,
  `AppletSessionInfo`, `APPLET_LIMITS` (fonte única das quotas do §16.7);
  `parseToolManifest` estendido com as regras do §5 (pelo menos uma face, entry
  anti-escape, `network: true` rejeitado em pacote só-applet).
- **Bridge** (`appletHost.ts`, validação zod por método no main): `context.get`,
  `workspace.list/read`, `workspace.write` com gate por arquivo+applet+sessão,
  `storage.get/set/keys` com quota, `infer` com gate de 1ª chamada + rate limit,
  `tools.run` com interseção `uses_tools` ∩ habilitadas. A interseção usa
  `project.default_tool_ids`; a face tool do **próprio pacote** entra pela habilitação
  como unidade (§16.2 — correção de 2026-07-16: não há UI que edite `default_tool_ids`,
  então sem essa regra um pacote de duas faces nunca conseguiria chamar a própria tool).
  Tools **externas** em `uses_tools` seguem exigindo presença em `default_tool_ids` —
  hoje só ajustável editando `~/.pleiades/store.json`; UI de defaults do projeto é
  pendência registrada.
- **Backend/UI**: `listApplets`/`openApplet` (com verificação de hash A7) /
  `closeApplet` no `realBackend`; galeria/launcher em
  `renderer/components/AppletGallery.tsx` (padrão da `feature-aba-recursos.md`);
  atividade filtrável por applet; mock do `preview:web` com applet de exemplo.

### Divergências da spec (simplificações do MVP, a polir)

1. **`infer` resolve sempre rota local (Ollama)** — o applet continua sem escolher
   rota/modelo, mas rotas institucionais/Pi só entram quando a política RF-017 for
   exposta como serviço único no main. Sem modelo local disponível → erro claro.
2. **Gate de escrita mostra o *stat* do diff** (linhas +/−) num diálogo do harness,
   não o diff completo na UI de aprovação existente prevista no §7.2.
3. **Applets do sistema (§11) não entregues**: só o `spike-teste` embarca; o painel
   de dados existe apenas no mock do `preview:web`. Pendência da Fase 4 junto com
   distribuição (F9/F10) e a documentação "como escrever um applet".
