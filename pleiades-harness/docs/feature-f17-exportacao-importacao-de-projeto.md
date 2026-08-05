# F17 — Exportação e importação de projeto (caso completo)

**Status:** **Fases 0–2 implementadas em 2026-08-05** (notas nos §14–§16); a feature está
usável fim a fim. Resta a Fase 4 opcional (integridade da auditoria)
**Data:** 2026-08-05
**Ordem de implementação:** depende da F9 (entregue em 2026-07-25); independente de F10–F16
**Requisitos relacionados:** RF-010 (projetos como pastas), RF-020 (persistência durável),
§9.4 (armazenamento local), §15.2 (dados), §15.6 (perfis de sigilo)
**Documentos relacionados:** `features-overview.md`,
`feature-f9-exportacao-importacao-de-recursos.md` (o formato de
bundle e a UI de conflito reaproveitados aqui), `analise-metadados-no-projeto.md` (o mecanismo
irmão, para o caso de pasta sincronizada), `feature-f11-colar-imagem-clipboard.md` (precedente
do `.pleiades/` na pasta do projeto), `feature-f3-conhecimento-local-okf.md`,
`feature-f4-analise-de-dados.md`, `feature-f6-automacoes.md`

---

## 1. Motivação

O usuário trabalha em duas máquinas. Hoje a pasta do projeto pode ser sincronizada por um
serviço de terceiros (Dropbox, OneDrive, Drive), mas **o estado PLEIADES do caso não vai
junto**: projetos, conversas, políticas, fontes de dados e rotinas vivem todos num arquivo
global por usuário (`~/.pleiades/store.json`, `packages/project-store/src/json-store.ts`).
Chegar na outra máquina significa uma pasta com os documentos e nenhum caso.

Há dois casos de uso distintos por trás disso, e **esta feature atende apenas o segundo**:

| Caso | Necessidade | Mecanismo |
|---|---|---|
| (a) Pasta do projeto já sincronizada entre máquinas | "sento na outra máquina e continuo" | metadados **dentro** da pasta (`.pleiades/meta/`) — ver `analise-metadados-no-projeto.md` |
| (b) Pasta pequena criada avulsa (ex.: `~/Downloads/caso-x/`) | transportar o caso inteiro, uma vez | **esta feature** — snapshot manual |

A distinção é deliberada e está registrada no §6 daquela análise: export/import é *degrau*,
não substituto do sync. Quem usar esta feature como sincronização recorrente vai, mais cedo
ou mais tarde, importar um pacote velho por cima de conversas novas — o §9 abaixo mitiga, mas
não elimina, esse risco. **A resposta correta para o caso (a) continua sendo o `.pleiades/meta/`.**

O que esta feature resolve, e que nenhum outro mecanismo cobre:

- Transportar uma pasta avulsa entre instalações, com o caso inteiro dentro.
- Backup/arquivamento de um caso como artefato único, legível sem o app.
- Entregar um caso pronto a um colega (o análogo do "kit" da F9, no nível do caso).
- Restaurar um projeto excluído por engano, se houver pacote.

## 2. Escopo

### Objetivos

1. **Pacote de projeto** em dois modos: `metadata` (o caso — configurações, instruções,
   conversas, auditoria, metadados F3/F4/F6) e `full` (o mesmo, mais os arquivos do
   workspace).
2. Reaproveitar **integralmente** o formato, o zip e a UI de conflito da F9 — este é outro
   tipo de bundle no mesmo padrão, não um formato novo.
3. **Embutir um bundle F9** com os recursos globais que as sessões do projeto referenciam
   (personas, prompts, skills, ferramentas), sem o que o caso chega quebrado do outro lado.
4. Importação **não destrutiva por padrão**: reimportar o mesmo projeto atualiza em vez de
   duplicar, e nunca sobrescreve estado local mais recente sem o usuário pedir.
5. Nenhum segredo, credencial ou caminho absoluto atravessa o pacote.

### Não objetivos (nesta feature)

- **Sincronização contínua.** É o `.pleiades/meta/`, feature irmã, decisão em aberto.
- **Merge no nível de mensagem.** A unidade de conflito é a sessão (§9). Duas máquinas que
  continuaram a *mesma* conversa produzem duas conversas, não uma mesclada.
- **Sessões avulsas** (`Session.project_id === null`): são globais por definição; entram só
  se um dia existir "mover conversa para projeto" (questão em aberto §12.2).
- **Assinatura criptográfica.** Mesmo nível de confiança da F9 (`signature_status: 'unsigned'`).
- **Transferir o estado interno do Pi.** Ver §3.3.
- **Cifrar o pacote.** O `.zip` da F9 não suporta cifra (`zip.ts` §11.1 da F9) e não é este o
  lugar para introduzi-la. Um caso sigiloso exportado é um arquivo em claro — §8.

## 3. O subgrafo do projeto (inventário)

Este é o coração da spec: o que, exatamente, é "o projeto".

### 3.1 Viaja no modo `metadata`

| Dado | Onde vive hoje | Observação |
|---|---|---|
| `Project` | `store.json` → `projects[]` | menos `root_path` (§3.4) |
| Instruções do projeto | `<projeto>/.AGENTS.md` | arquivo na raiz, lido por `readProjectInstructions` (`realBackend.ts:1672`) |
| `Session[]` do projeto | `store.json` → `sessions[]` | filtro `project_id` |
| `ChatMessage[]` | `store.json` → `messages[session_id]` | inclui `tool_calls`, `artifacts`, `persona_prompt_hash` |
| Imagens coladas (F11) | `<projeto>/.pleiades/pasted-images/` | **viajam no modo `metadata`** — são conteúdo de conversa, não arquivo de trabalho (§3.2) |
| `DataSource[]` (F4) | `store.json` → `dataSources[]` | `relative_path` já é relativo à raiz — viaja limpo |
| `KnowledgeBundle[]` (F3) | `store.json` → `knowledgeBundles[]` | só `root_relative_path`; `root_path` é rederivado (§3.4) |
| `Routine[]` + `BatchRun[]`/`BatchRunItem[]` (F6) | `store.json` | têm `project_id` |
| Auditoria do projeto | `store.json` → `audit[]` | **não é separável hoje** — pré-condição, §3.5 |

### 3.2 Viaja apenas no modo `full`

Os arquivos do workspace, isto é, o conteúdo de `root_path`, com estas exclusões
obrigatórias:

- `node_modules/`, `.venv/`, `__pycache__/`, `dist/`, `build/` — derivável e grande.
- `.git/` — **opcional, desmarcado por padrão**, com aviso de que o histórico contém tudo o
  que já esteve na pasta.
- `.pleiades/pasted-images/` — não duplicar; já vai pelo modo `metadata`.

O cache DuckDB (`~/.pleiades/analysis/<projeto>.duckdb`) fica fora dos dois modos por
morar fora da pasta e ser derivável: a máquina de destino refaz as views a partir de
`dataSources[]` + os arquivos (que só existem no modo `full` — no modo `metadata` as fontes
importam como "arquivo ausente", §7.4).

### 3.3 Não viaja nunca

- **Segredos e conexão**: `~/.pleiades/settings.json`, Node Token, Application API Key,
  configuração sensível de ferramentas. Condição de aceite, não recomendação (§11).
- **Estado interno de sessão do Pi** (`~/.pleiades/pi-sessions/<session_id>/`): retomar uma
  conversa agêntica na outra máquina recomeça o contexto do Pi a partir do histórico de
  mensagens, que viajou. A **memória de trabalho do agente não atravessa máquinas** — tem de
  estar visível na UI de importação, não só documentado.
- **Overrides globais de skill/ferramenta** (`skillOverrides`, `toolOverrides`): são
  configuração de máquina.
- Qualquer caminho absoluto (§3.4).

### 3.4 Caminhos: nada absoluto atravessa

`Project.root_path` é absoluto e específico da máquina (`~/Casos/x` vs `/Users/.../Dropbox/x`).
Ele **não entra no pacote**; na importação o usuário escolhe a pasta local (modo `metadata`)
ou ela é a pasta extraída (modo `full`). Mesma regra para `KnowledgeBundle.root_path`, que o
contrato já acompanha de um `root_relative_path` — só o relativo viaja, e o absoluto é
rederivado no destino.

### 3.5 Pré-condição: a auditoria não é separável hoje

`AuditEvent` (`packages/contracts/src/index.ts`) tem apenas
`{ event_id, kind, summary, timestamp, severity }` — **sem `project_id`**. Não há como
extrair "a trilha deste caso" da lista global de 374 eventos com teto de 500. Exportar um
caso sem sua auditoria contraria o preceito de auditabilidade do produto, então isto vira
pré-condição da Fase 0: acrescentar `project_id` e `session_id` (ambos anuláveis, eventos de
máquina ficam com `null`) ao contrato e ao `pushAudit`. Eventos antigos ficam sem escopo e
não são exportados — aceitável e registrado na migração.

*(Nota lateral encontrada na análise: `JsonStore.deleteProject` (`json-store.ts:279`) hoje
cascateia sessões, mensagens e `knowledgeBundles`, mas **não** `dataSources`, `routines`,
`batchRuns` nem `batchRunItems` — que ficam órfãos apontando para um `project_id` inexistente.
O serializador do subgrafo da Fase 0 é exatamente o lugar onde essa lista deixa de ser
implícita; corrigir a cascata entra junto.)*

## 4. Contratos (zod, em `packages/contracts`)

```ts
export const PROJECT_BUNDLE_FORMAT = 'pleiades-project-bundle';

export const ProjectBundleMode = z.enum(['metadata', 'full']);
export type ProjectBundleMode = z.infer<typeof ProjectBundleMode>;

/** Contagens exibidas no preview, sem abrir os arquivos de sessão. */
export const ProjectBundleContents = z.object({
  sessions: z.number().int().nonnegative(),
  messages: z.number().int().nonnegative(),
  audit_events: z.number().int().nonnegative(),
  data_sources: z.number().int().nonnegative(),
  knowledge_bundles: z.number().int().nonnegative(),
  routines: z.number().int().nonnegative(),
  pasted_images: z.number().int().nonnegative(),
  /** Apenas modo 'full'. */
  workspace_files: z.number().int().nonnegative().default(0),
  total_bytes: z.number().int().nonnegative().default(0),
});

export const ProjectBundleManifest = z.object({
  format: z.literal(PROJECT_BUNDLE_FORMAT),
  version: z.literal(1),
  mode: ProjectBundleMode,
  generated_at: z.string(),
  generated_by: z.string().default(''),
  /** Identidade estável do projeto — é o que permite reimportar sem duplicar (§9). */
  project_id: z.string(),
  project_name: z.string(),
  /** Espelha Project.secrecy_profile na origem; a UI de importação o exibe. */
  secrecy_profile: SecrecyProfile,
  contents: ProjectBundleContents,
  /** Manifesto do bundle F9 embutido em resources/, quando houver. */
  resources: ResourceBundleManifest.nullable().default(null),
  /** Ids globais referenciados que a origem não conseguiu empacotar (§7.4). */
  unresolved_references: z.array(z.string()).default([]),
});
export type ProjectBundleManifest = z.infer<typeof ProjectBundleManifest>;

/** Hash de conteúdo da sessão, ignorando metadados locais — mesmo critério do
 *  personaContentHash da F9 (§11 daquela spec). */
// sessionContentHash(session, messages): string

export const ProjectBundleSessionConflict = z.object({
  session_id: z.string(),
  title: z.string(),
  message_count: z.number().int().nonnegative(),
  local_match: z.enum([
    'none',              // não existe localmente → importa direto
    'identical',         // mesmo content_hash → nada a fazer
    'bundle_newer',      // divergem; o pacote é mais recente
    'local_newer',       // divergem; o LOCAL é mais recente → default 'skip' (§9)
  ]),
  bundle_updated_at: z.string(),
  local_updated_at: z.string().nullable(),
});

export const ProjectBundlePreview = z.object({
  manifest: ProjectBundleManifest,
  /** Projeto de mesmo project_id já existe nesta máquina. */
  project_exists: z.boolean(),
  session_conflicts: z.array(ProjectBundleSessionConflict),
  /** Conflitos do bundle F9 embutido, calculados pela mecânica já existente. */
  resource_conflicts: z.array(ResourceBundleConflict),
  /** Avisos não bloqueantes: sigilo, Pi não transferido, fontes ausentes, tamanho. */
  warnings: z.array(z.string()),
});
```

`ProjectBundleConflictResolution` reusa o enum da F9 (`'skip' | 'overwrite' | 'duplicate'`)
— não se cria um segundo vocabulário para a mesma decisão.

## 5. Layout físico do pacote

Pasta ou `.zip`, exatamente como a F9 (detecção por extensão; `isZipPath` em
`packages/project-store/src/resource-bundle.ts:74` já resolve).

```
caso-x-2026-08-05/
├── project-bundle.json        # ProjectBundleManifest
├── project.json               # Project, SEM root_path
├── instructions.md            # conteúdo do .AGENTS.md do projeto (§3.1)
├── sessions/
│   └── <session_id>.json      # { session: Session, messages: ChatMessage[] }
├── audit.jsonl                # eventos do projeto, append-only, ordem cronológica
├── data-sources.json          # DataSource[]
├── knowledge.json             # KnowledgeBundle[] (sem root_path absoluto)
├── routines.json              # { routines: Routine[], runs: BatchRun[], items: {...} }
├── pasted-images/             # espelho de <projeto>/.pleiades/pasted-images/
├── resources/                 # bundle F9 completo e válido por si só (§6)
│   ├── bundle.json
│   ├── personas.json
│   ├── prompt_templates.json
│   ├── skills/
│   └── tools/
└── workspace/                 # SOMENTE modo 'full' — arquivos do projeto
```

Duas propriedades desejadas do layout:

- **Uma sessão por arquivo**, como em `analise-metadados-no-projeto.md` §4.1 — reduz o raio de
  conflito e é o mesmo formato que o `.pleiades/meta/` usaria. Se aquela feature for aprovada,
  `sessions/` e `audit.jsonl` são literalmente o conteúdo dela, e a migração vira quase de graça.
- **`resources/` é um bundle F9 válido**: pode ser importado sozinho pela tela existente, e a
  importação do projeto o consome pela mesma orquestração (`importBundleItems`,
  `resource-bundle.ts:492`), sem caminho de dados paralelo.

## 6. Recursos globais referenciados — o principal risco de "chegar quebrado"

Uma `Session` aponta `persona_id`, `enabled_skill_ids`, `enabled_tool_ids`; o `Project` aponta
`default_skill_ids`, `default_tool_ids`, `default_workflow_ids`; prompts usados na conversa são
templates globais. **Nada disso pertence ao projeto** — tudo mora no store global. Um pacote
que leve só o subgrafo do projeto entrega, do outro lado, um caso salpicado de "persona não
instalada".

Regra: ao exportar, o harness calcula o fecho das referências do projeto e monta um bundle F9
com elas em `resources/`, marcado no manifesto. A UI mostra o que será incluído e permite
desmarcar (um kit de ferramentas pesado pode já existir no destino).

O que não for empacotável — ferramenta cuja pasta de instalação sumiu, persona de sistema (que
a F9 §11.5 não exporta por serem semeadas em toda instalação) — entra em
`unresolved_references` e aparece como aviso, nunca como erro: a degradação segue a regra já
estabelecida na F9 (importa mesmo assim, com aviso visível).

## 7. API do cliente (`PleiadesClient`)

```ts
exportProjectBundle(
  projectId: string,
  options: {
    mode: ProjectBundleMode;
    include_resources: boolean;
    include_git: boolean;          // só faz sentido com mode: 'full'
    label?: string;                // → generated_by
  },
  destPath: string,
): Promise<{ path: string; manifest: ProjectBundleManifest }>;

/** Estimativa antes de gravar — o modo 'full' precisa disso (§7.3). */
estimateProjectBundle(
  projectId: string,
  options: { mode: ProjectBundleMode; include_git: boolean },
): Promise<ProjectBundleContents>;

previewProjectBundle(path: string): Promise<ProjectBundlePreview>;

importProjectBundle(
  path: string,
  input: {
    /** Pasta local do projeto. Modo 'full': destino da extração de workspace/. */
    root_path: string;
    project_resolution: ProjectBundleConflictResolution;
    session_resolutions: Record<string /* session_id */, ProjectBundleConflictResolution>;
    resource_resolutions: Record<string /* item id */, ResourceBundleConflictResolution>;
  },
): Promise<{
  project: Project;
  imported_sessions: string[];
  skipped_sessions: string[];
  imported_resources: ResourceBundleManifestItem[];
  errors: { item: string; message: string }[];
}>;
```

Como na F9 (§11), a orquestração fica em `packages/project-store` atrás de uma interface de
store, **não** no `realBackend` — que puxa Electron e não seria testável. O `realBackend` fica
com a cola, os diálogos nativos e o `AuditEvent`. A cadeia de camadas é a convencional
(`features-overview.md`): `contracts` → `json-store` → `realBackend.ts` → `main/index.ts`
(allowlist IPC) → `preload` → `client.ts` → `store.tsx` → componentes, com o mock
`shared/backend.ts` atualizado junto para manter o `preview:web` vivo (§10.5).

## 8. Governança e segurança

1. **Sigilo — consentimento informado.** Exportar um projeto `local_strict` produz um arquivo
   em claro com prompts, respostas do modelo e trechos citados de documentos. A tela de
   exportação exibe aviso explícito, com o perfil de sigilo do projeto nomeado, e exige
   confirmação. Coerente com o preceito de "transparência de sigilo: o usuário escolhe" — o
   que se exige é que a escolha seja informada, não que seja impedida.
2. **Segredos jamais.** `settings.json`, tokens e configuração sensível de ferramenta ficam
   fora por construção, com **teste dedicado** que falha se qualquer chave conhecida aparecer
   no pacote (§11).
3. **Skills e ferramentas passam pelo gate da F7.** Estar dentro de um pacote de projeto não
   contorna a aprovação de instalação — vale a mesma regra da F9 §7.
4. **Nada é aplicado automaticamente.** Importar não ativa rotinas (F6) nem executa nada: as
   rotinas chegam desabilitadas, com aviso. Um pacote recebido de terceiro não pode agendar
   execução na máquina de destino.
5. **Políticas do projeto não se afrouxam sozinhas.** Se o projeto já existe localmente, a
   resolução `overwrite` sobre `project.json` altera políticas de leitura/escrita/comando/rede
   e o perfil de sigilo — a UI mostra o **diff das políticas** e o default é preservar o local
   (§9). Governança local não é sobrescrita silenciosamente por um arquivo.
6. **Git.** No modo `full` com `include_git`, o histórico carrega tudo o que já esteve na pasta
   — aviso explícito. E se o projeto de destino for repositório, o harness oferece acrescentar
   `.pleiades/` ao `.gitignore` (com aprovação, como toda escrita), para que conversas e
   imagens coladas não entrem no histórico.
7. **Auditoria dos dois lados**: um `AuditEvent` na exportação (o que saiu, em que modo, com
   que perfil de sigilo) e um na importação (o que entrou, o que foi pulado), além dos eventos
   por item que a F9 já emite.
8. **Zip defensivo.** Reusa `zip.ts`, que já valida zip-slip e recusa zip64/cifra com mensagem
   acionável. Pacote de projeto no modo `full` é o caso mais provável de estourar os limites do
   writer — a estimativa (§7) avisa antes, e o erro é acionável.

## 9. Identidade e conflitos (reimportação)

O `project_id` viaja e é **estável**. Disso decorre o comportamento:

- **Projeto não existe localmente** → importa como projeto novo, preservando o id; o usuário
  escolhe a pasta local. Zero conflito.
- **Projeto existe** → não se cria um segundo; a importação é uma **atualização incremental**,
  resolvida por sessão:

| `local_match` | Default | Comportamento |
|---|---|---|
| `none` | importar | sessão nova entra inteira |
| `identical` | nada | mesmo `sessionContentHash`; não aparece na lista de conflitos |
| `bundle_newer` | `overwrite` | o pacote tem mais mensagens/mais recentes |
| `local_newer` | **`skip`** | protege contra "importei um pacote velho por cima" |

`duplicate` cria uma sessão nova com novo `session_id` e título sufixado "(importado)" — é a
saída para quem continuou a mesma conversa nas duas máquinas e quer as duas versões. Não há
merge de mensagens: está no §2 como não objetivo, e tentar mesclar dois históricos divergentes
de LLM produz um terceiro que nunca aconteceu — o que é inaceitável numa trilha pericial.

A auditoria **sempre mescla por união de `event_id`**, ordenada por `timestamp`, nunca
sobrescreve: perder eventos de auditoria por resolução de conflito seria o pior default
possível.

## 10. UI

1. **Exportar projeto…** — no menu de contexto do projeto na Sidebar (o ponto de entrada
   natural; a F9 §11.4 aprendeu que ícone permanente no Rail para ação ocasional é caro).
   Diálogo com: escolha de modo (`Só o caso` / `Caso completo`), checkbox "Incluir recursos
   referenciados (N)", checkbox "Incluir histórico Git" (só no modo completo), campo "Rótulo",
   **estimativa de tamanho ao vivo** e o aviso de sigilo do §8.1. Botões separados para pasta e
   `.zip` (F9 §11.6: Windows e Linux não aceitam um diálogo nativo que seja das duas coisas).
2. **Importar projeto…** — na mesma tela de criação/abertura de projeto. Fluxo: escolher
   arquivo/pasta → preview → escolher a pasta local do projeto → resolver conflitos → importar.
3. **Tela de preview** — cabeçalho com nome do projeto, modo, origem e data; contagens do
   `ProjectBundleContents`; lista de sessões com selo de conflito e ação por item ("aplicar a
   todos", como na F9); seção de recursos reaproveitando o componente existente
   (`ResourceBundle.tsx`); e o painel de avisos.
4. **Avisos que precisam estar visíveis** (não só na documentação):
   - "A memória de trabalho do agente (Pi) não é transferida — conversas agênticas recomeçam o
     contexto a partir do histórico." (§3.3)
   - "N fontes de dados apontam para arquivos que não vieram no pacote" (modo `metadata`) —
     importam como ausentes e se resolvem quando os arquivos aparecerem na pasta.
   - "N referências a recursos não puderam ser resolvidas" (`unresolved_references`).
   - Sigilo, quando o pacote declara `local_strict`.
5. **`preview:web`** — a seleção e o preview são reais sobre o mock; gravar/ler arquivo exige o
   desktop, com faixa de aviso. Mesma limitação já documentada na F9 §9.

## 11. Plano de implementação (fases)

**Fase 0 — pré-condições, sem mudança de comportamento visível.** ✅ **Entregue em 2026-08-05** — ver §14.
`project_id`/`session_id` em `AuditEvent` e em `pushAudit` (§3.5); serializador
`projectSubgraph(projectId)` no `project-store`, com o inventário do §3 explícito num só lugar;
correção da cascata órfã de `deleteProject`; escrita atômica (`writeFileSync(tmp)` +
`renameSync`) no `persist()`. *Tudo isto é compartilhado com o `.pleiades/meta/` — se aquela
decisão for tomada depois, esta fase não é retrabalho, é a migração dela.*

**Fase 1 — núcleo do modo `metadata`.** ✅ **Entregue em 2026-08-05** — ver §15.
Contratos do §4; escrita e leitura do layout do §5
(pasta e zip); bundle F9 embutido (§6); importação sem conflito (projeto novo). Entregável
isoladamente: já resolve o caso de uso (b) da motivação.

**Fase 2 — reimportação e conflitos.** ✅ **Entregue em 2026-08-05** — ver §16.
`sessionContentHash`, cálculo de `local_match`,
resoluções por sessão, diff de políticas do projeto, união da auditoria (§9), e a tela de
preview completa (§10.3).

**Fase 3 — modo `full`.** ✅ **Entregue junto das fases 1 e 2** — `workspace/` no pacote,
exclusões do §3.2, `estimateProjectBundle` e a estimativa ao vivo na UI, opção de incluir
`.git`. *Resta apenas a oferta de acrescentar `.pleiades/` ao `.gitignore` (§8.6).*

**Fase 4 (opcional) — integridade.** Encadeamento de hash no `audit.jsonl` (cada evento carrega
o hash do anterior) e verificação na importação, tornando adulteração *detectável* a custo
quase zero. É a mesma proposta do §5.5 da `analise-metadados-no-projeto.md`; se aquela feature
avançar, implementa-se uma vez só.

## 12. Critérios de aceite

- Exportar um projeto com 3 conversas, 1 persona, 2 fontes de dados e 1 rotina no modo
  `metadata`; importar numa instalação limpa → projeto aparece com as 3 conversas íntegras
  (incluindo `tool_calls` e artefatos F4), a persona instalada via bundle embutido, as fontes
  registradas como ausentes e a rotina **desabilitada**.
- Mesmo pacote no modo `full` → os arquivos do workspace chegam na pasta escolhida, sem
  `node_modules/`, e as fontes de dados resolvem para arquivos existentes.
- Conversa com imagem colada (F11) → a miniatura renderiza no destino no modo `metadata`
  (as imagens viajam, §3.1).
- Reimportar o mesmo pacote sobre o projeto já importado → nenhuma duplicação; sessões
  idênticas nem aparecem na lista de conflitos.
- Continuar uma conversa localmente e importar o pacote antigo → o conflito é `local_newer`, o
  default é `skip`, e aceitar o default **não perde nenhuma mensagem local**.
- Escolher `duplicate` numa sessão divergente → duas conversas, ids distintos, nenhuma
  mensagem perdida em qualquer uma delas.
- Alterar `write_policy` no destino e importar pacote com a política antiga → o diff aparece e
  o default preserva o local.
- **Teste de vazamento**: exportar com `PLEIADES_NODE_TOKEN` e segredos de ferramenta
  configurados → varredura do pacote inteiro não encontra nenhum deles. Falha ⇒ build quebra.
- Auditoria: exportação e importação registram eventos dos dois lados; a auditoria importada é
  união, nunca substituição.
- Pacote corrompido/versão futura → mensagem acionável, nenhum estado local alterado
  (importação é tudo-ou-nada por item, como na F9).

## 13. Questões em aberto

1. **Nome do artefato.** `.pleiades-project` como extensão própria (associável ao app,
   duplo-clique importa) ou `.zip` simples (inspecionável, anexável em qualquer lugar)? A F9
   usa `.zip`; a extensão própria só se paga se houver registro de protocolo/arquivo no
   Electron — o que a F2 Fase 3 já precisa para o deep link.
2. **Sessões avulsas.** Ficam fora (§2). Se "mover conversa para projeto" existir um dia, elas
   entram sem mudança de formato — vale decidir se essa ação é pré-requisito.
3. **Teto da auditoria exportada.** O store global tem teto de 500 eventos; o caso pericial
   favorece trilha completa. Exportar tudo o que houver do projeto e não aplicar teto ao
   `audit.jsonl` parece certo — mas isso só tem efeito depois que a auditoria por projeto
   deixar de competir pelo mesmo teto global (§3.5).
4. **`institutional_internal`.** A organização pode querer vetar exportação de projeto por
   política central (RF-017), como se cogita para o toggle do `.pleiades/meta/`. Mesma decisão,
   e vale resolvê-la uma vez para as duas features.
5. **Ordem em relação ao `.pleiades/meta/`.** Esta spec assume que a Fase 0 é comum às duas e
   que esta feature vem primeiro (é menor e destrava o caso (b)). Se a decisão do `meta/` vier
   antes, a Fase 1 aqui encolhe: exportar passa a ser "zipar o `meta/`".

## 14. Notas de implementação — Fase 0 (2026-08-05)

### Onde ficou o quê

- **Contrato** (`packages/contracts/src/index.ts`): `AuditEvent` ganhou `project_id` e
  `session_id`, ambos `nullable().default(null)`, mais o tipo auxiliar `AuditScope`.
- **Serializador** (`packages/project-store/src/project-subgraph.ts`): `projectSubgraph(source,
  projectId)` sobre a interface estreita `ProjectSubgraphSource` — satisfeita tanto pelo
  `JsonStore` quanto pelo `ProjectStore` em memória —, sem I/O e sem Electron, pelo mesmo motivo
  que levou a orquestração da F9 para fora do `realBackend`: lá não seria testável.
- **Cascata e escrita atômica** (`json-store.ts`), com paridade no mock (`index.ts`).
- **Testes** (`project-subgraph.test.ts`, 10 casos) exercitam o `JsonStore` real contra um
  `~/.pleiades` temporário via `PLEIADES_DATA_DIR` — um dublê repetiria justamente o
  esquecimento que os testes existem para pegar. Suíte completa: 379 testes, todos passando.

### Divergências e decisões tomadas na implementação

1. **`pushAudit` deriva o projeto a partir da sessão.** Passar `{ session_id }` basta: o store
   resolve o `project_id` pela sessão. Sem isso, cada call site precisaria saber das duas
   coisas, e o escopo dependeria da ordem em que o chamador as descobriu.
2. **`persona.use` mudou de lugar.** Era emitido antes de a sessão existir, o que o condenava a
   nascer sem `session_id`; passou para depois do `unshift`. Mesma mudança nos dois stores.
3. **Eventos antigos ficam com `null`, sem heurística.** `normalizePersisted` só preenche os
   campos ausentes. Inferir escopo pelo texto do `summary` contaminaria a trilha com palpites
   — e trilha pericial com palpite é pior do que trilha incompleta.
4. **O Anexo de Método deixou de filtrar por nome — para os eventos que têm escopo.**
   `buildMethodAnnex` selecionava a seção 8 por menção ao nome do projeto no texto, e o
   `realBackend` lhe passava a lista global. Agora o chamador passa `listAuditEvents({
   project_id })` e o builder usa `project_id` quando existe, caindo na heurística antiga só
   para eventos legados. Sem isso, a mudança teria **estreitado** silenciosamente o anexo, para
   a interseção dos dois critérios. A seção "Limitações" do anexo foi reescrita de acordo.
5. **A auditoria não é cascateada em `deleteProject`.** A trilha sobrevive ao que ela audita, e
   o próprio `project.delete` faz parte dela.
6. **`PROJECT_SCOPED_COLLECTIONS`** existe para o próximo `project_id` não repetir a história:
   é a lista das coleções do projeto, e o lugar onde uma entidade nova precisa ser declarada.
7. **Escopo dos call sites.** Dos ~67 `pushAudit` do `realBackend`, receberam escopo os que têm
   projeto ou sessão em mãos (git, dados, conhecimento, rotinas, imagens, prompt injection de
   anexo, anexo de método, truncamento de conversa). Continuam sem escopo, corretamente, os de
   máquina — inventário de modelos, atualização do Pi, configurações — e os de recurso global
   (persona, template, skill, ferramenta). Três ficaram sem escopo **por limitação real, não
   por escolha**: `permission.grant`/`deny` e `patch.apply` só recebem `requestId`/`proposalId`,
   sem a sessão; e os callbacks de applet/deep link (`setAppletAudit`, `setDeepLinkAudit`) têm
   assinatura de três parâmetros. Resolver os dois casos exige mudar assinaturas fora do
   escopo da Fase 0 — anotado para a Fase 1, que precisa desses eventos no pacote.

### Achado colateral

`npm run typecheck` na raiz do harness está quebrado e provavelmente há tempo: o script é
`tsc -b`, que procura um `tsconfig.json` na raiz, e esse arquivo não existe (nem no histórico do
Git — só `tsconfig.base.json` e `apps/desktop/tsconfig.json`). O comando que de fato verifica a
árvore inteira, incluindo `packages/*/src`, é:

```
npx tsc -p apps/desktop/tsconfig.json --noEmit
```

Foi o usado nesta fase. Corrigir o script (ou criar o `tsconfig.json` raiz como solution file)
é item à parte — não entra nesta feature.

## 15. Notas de implementação — Fase 1 (2026-08-05)

### Onde ficou o quê

- **Contratos** (`packages/contracts/src/index.ts`): tudo o que o §4 previa, mais
  `sessionContentHash` e os três métodos novos do `PleiadesClient`.
- **Artefato e adoção** (`packages/project-store/src/project-bundle.ts`): escrita (pasta e
  zip), leitura validada pelos contratos, cálculo de conflito por sessão, adoção,
  restauração de imagens coladas e de arquivos do workspace, e os avisos do §10.4.
- **Adoção no store** (`json-store.ts`): `adoptProject`, `adoptSession`, `adoptRoutine`,
  `adoptAuditEvents`. Existem porque `create*` **gera id novo**, e adotar é o oposto: a
  entidade chega com identidade própria e precisa entrar preservando-a. É o que faz
  reimportar atualizar em vez de duplicar — e é o que a adoção de pasta do `.pleiades/meta/`
  vai reaproveitar inteira.
- **Orquestração** (`realBackend.ts`): resolve o fecho de recursos referenciados num bundle
  F9 embutido, e na importação consome esse bundle pela mecânica da própria F9 — cada
  skill/ferramenta passa pelo mesmo `gatePackageManifest` da instalação avulsa.
- **Testes** (`project-bundle.test.ts`, 16 casos): round-trip entre duas máquinas isoladas
  por `PLEIADES_DATA_DIR`, em pasta e em zip. Suíte: 395 testes.

### Decisões tomadas na implementação

1. **O modo `full` entrou junto.** A spec o colocava na Fase 3, mas a serialização do
   workspace é ~40 linhas sobre o mesmo writer, e adiá-la significaria mexer no formato do
   pacote depois. O que fica para a Fase 3 é a **UI**: estimativa de tamanho ao vivo,
   checkbox de `.git`, oferta de `.gitignore`.
2. **`restoreWorkspaceFiles` nunca sobrescreve.** O usuário pode apontar a importação para
   uma pasta que já tem trabalho dentro; a importação de um caso não é lugar para decidir
   sozinho por cima disso. Os arquivos pulados voltam na lista de resultado.
3. **Imagens coladas por basename.** O nome é `<image_id>.<ext>`, único por construção, então
   `pasted-images/<basename>` basta como chave, e a restauração as devolve ao
   `relative_path` que a própria mensagem declara — sem supor onde ficam.
4. **Auditoria em JSONL, ordem cronológica crescente** (a lista em memória é decrescente).
   Linha corrompida é pulada, não fatal: perder o pacote inteiro por um evento ilegível é
   pior do que importar a trilha com um evento a menos.
5. **`project.json` e `knowledge.json` validam com `root_path: ''`.** Os contratos exigem o
   campo, o pacote não pode carregá-lo (§3.4). Valida-se com placeholder e devolve-se o
   objeto sem ele; o absoluto nasce na adoção, a partir da pasta escolhida. Há teste de que
   nenhum caminho da máquina de origem aparece no pacote.
6. **Personas de sistema não são exportadas** — semeadas em toda instalação, como na F9 §11.5.
7. **`project-bundle.ts` não é reexportado pelo índice do pacote.** É node-only, e o índice
   é importado pelo renderer: reexportá-lo quebra o build do browser. Vai por subpath
   (`@pleiades/project-store/project-bundle`), como `resource-bundle` — e o alias precisa
   existir nos **dois** lugares, `tsconfig.json` e `electron.vite.config.ts`.

### Bug encontrado e corrigido no caminho

`adoptSession` guardava o array de mensagens **do chamador**, por referência. Efeito: o
estado do store e o objeto de quem importou passavam a mutar juntos, e uma mensagem
acrescentada depois da importação aparecia como "já presente" no pacote lido — escondendo
exatamente a divergência que a resolução de conflito precisa enxergar. O teste de
`local_newer` pegou. Os três `adopt*` agora clonam na entrada e na saída.

### O que falta para a feature ser usável

**Não há UI.** Os três métodos existem e estão na allowlist de IPC, mas nada no renderer os
chama: exportar e importar ainda não têm ponto de entrada. É a Fase 2 (§11), que traz o menu
de contexto do projeto, o diálogo de exportação e a tela de preview/conflito. Até lá, a
feature é exercitável por teste e por chamada direta ao cliente, não pelo usuário.

## 16. Notas de implementação — Fase 2 (2026-08-05)

Com esta fase a feature fecha o ciclo: há por onde exportar e importar pela interface, e a
Fase 3 (modo `full`) entrou junto — só a oferta de `.gitignore` do §8.6 ficou de fora.

### Onde ficou o quê

- **Telas** (`renderer/components/ProjectBundle.tsx`): `ExportProjectModal` e
  `ImportProjectModal`, no padrão visual do `ResourceBundle.tsx` da F9.
- **Pontos de entrada** (`Sidebar.tsx`): "Exportar projeto…" no menu ⋮ do projeto — onde já
  moram editar, arquivar e excluir — e um botão de importar no cabeçalho do grupo
  **Projetos**, à esquerda de "adicionar projeto".
- **`refreshProjects()`** no `store.tsx`: recarrega projetos, conversas e auditoria de uma
  vez. Sem ele, o projeto importado só apareceria na Sidebar depois de reabrir o app.
- **Núcleo restante**: `duplicate` por sessão, `projectPolicyDifferences` e a preservação da
  governança local por padrão.

### Decisões de interface

1. **Os rótulos de resolução não são "pular/substituir/duplicar".** Na F9 a unidade é o
   recurso e o vocabulário genérico serve; aqui a unidade é uma conversa, e o que o usuário
   precisa entender é *de quem fica a versão*. Ficaram **"Manter a daqui" / "Trazer do
   pacote" / "Ficar com as duas"**.
2. **Default por conversa, não global.** Conversa nova entra; divergente com o local mais
   recente nasce em "Manter a daqui"; divergente com o pacote mais recente nasce em "Trazer
   do pacote"; idêntica não oferece decisão nenhuma — não há o que decidir.
3. **A governança tem seção própria, com tabela lado a lado.** "Aqui" × "No pacote" por
   política divergente, e o default é manter a daqui. Um pacote não afrouxa política de
   escrita ou perfil de sigilo sem ato explícito (§8.5).
4. **A pasta do projeto é escolhida antes de importar, e o botão fica desabilitado sem ela.**
   É ela que reconstrói todo caminho absoluto; deixar para depois seria pedir uma decisão
   estrutural no meio de um fluxo já confirmado.
5. **Aviso de sigilo condicionado ao perfil.** Aparece em `local_strict` e
   `institutional_internal`, com o texto dizendo que a exportação não está sendo impedida —
   o preceito exige escolha informada, não tutela.
6. **Estimativa ao vivo por gravação descartável.** `estimateProjectBundle` grava num
   temporário e mede. Contar bytes "na mão" divergiria do writer assim que o layout mudasse,
   e é justamente no modo `full` — onde a conta importa — que o erro seria maior.

### Ajuste pedido na revisão

Os botões **Importar** e **Adicionar projeto** trocaram de posição no cabeçalho do grupo, a
pedido do usuário durante a verificação: importar vem primeiro.

### Verificação

`npx tsc -p apps/desktop/tsconfig.json --noEmit` limpo, 397 testes passando, build do
Electron OK. As duas telas foram abertas e navegadas no `preview:web`: modal de importação
com a faixa de "só no desktop", modal de exportação com a troca de modo revelando o checkbox
de `.git` e o aviso de sigilo estrito do projeto de exemplo. Sem erros no console.

### O que ainda falta na feature

- Oferta de acrescentar `.pleiades/` ao `.gitignore` ao importar num repositório (§8.6).
- Fase 4 opcional: encadeamento de hash no `audit.jsonl` e verificação na importação (§11).
