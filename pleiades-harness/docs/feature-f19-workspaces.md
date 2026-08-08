# F19 — Workspaces (Fase 1: isolamento de ambiente)

**Status:** Implementado — Fase 1 completa (1a a 1e) em 2026-08-08. As notas de cada
sub-fase estão nos §§14–18.
**Data:** 2026-08-08
**Ordem de implementação:** depende da Fase 0 (concluída); independente de F10–F18
**Requisitos relacionados:** RF-010 (projetos como pastas), RF-020 (persistência durável),
§9.4 (armazenamento local), §15.2 (dados)
**Documentos relacionados:** [`workspaces-and-packs.md`](workspaces-and-packs.md) (a
arquitetura — este documento implementa a Fase 1 do §36 de lá),
[`cyber-workspace.md`](cyber-workspace.md) (o caso de uso que motivou),
[`feature-f17-exportacao-importacao-de-projeto.md`](feature-f17-exportacao-importacao-de-projeto.md)
(precedente de cascata de exclusão e de vistoria antes de escrever),
[`features-overview.md`](features-overview.md)

---

## 1. Motivação

Hoje o harness tem **um único ambiente global**. Todo projeto, conversa, persona, prompt e
rotina que o usuário cria vive na mesma lista, e toda skill ou ferramenta instalada fica
visível para tudo. Isso funcionou enquanto o uso era um assunto por vez.

Não funciona mais em dois cenários concretos:

**(a) Assuntos que não deveriam se ver.** Uma investigação de crime cibernético e um trabalho
de análise documental administrativa compartilham hoje a mesma lista de projetos, o mesmo
histórico de conversas e o mesmo conjunto de ferramentas. Não há erro de segurança aqui — é o
mesmo usuário, na mesma máquina —, mas há erro de **atenção**: o investigador vê 40 projetos
para encontrar 3, e o agente recebe ferramentas que não têm nada a ver com a pergunta.

**(b) Ambientes especializados.** O [`cyber-workspace.md`](cyber-workspace.md) descreve um
ambiente com dezenas de ferramentas forenses. Instalá-las hoje significa despejá-las no
ambiente de todo mundo. Não existe o conceito de "este conjunto de capacidades pertence a
este tipo de trabalho".

O Workspace resolve os dois: um boundary com seus próprios projetos, conversas e recursos,
trocável pela interface, com o estado do ambiente anterior preservado intacto.

**Esta Fase 1 entrega o boundary completo sobre os recursos que já existem** — projetos,
conversas, personas, prompts, **skills e ferramentas**. O que fica para depois é o formato de
distribuição (Pack v2), a wiki de nível Workspace e o Capability Resolver.

Isso difere do faseamento originalmente proposto no §36 de `workspaces-and-packs.md`, que
deixava skills e ferramentas para a Fase 2. O motivo da mudança está no §7.1: separar skills
por Workspace ficou **mais barato** que a alternativa, uma vez descartada a exigência de
instalação única.

## 2. Escopo

### Objetivos

1. Entidade `Workspace`, com um `Default` reservado, não excluível e criado automaticamente.
2. Migração semanticamente neutra: quem atualiza encontra no `Default` exatamente o que tinha.
3. `workspace_id` em projetos, conversas, personas, prompts, execuções em lote e auditoria.
4. **Skills e ferramentas instaladas e carregadas por Workspace** (§7) — instalação física
   separada, versões podendo divergir entre ambientes.
5. **Isolamento aplicado no store**, não na UI — um único ponto de verdade (§6).
6. Interface para trocar, criar, renomear, duplicar, arquivar e excluir Workspace (§9).
7. Conversas avulsas pertencendo a um Workspace como qualquer outra (§5.3).

O objetivo 4 é o **motivo pelo qual esta feature existe**, e não uma consequência dela: o
interesse declarado do usuário (2026-08-08) é isolar conjuntos de skills, ferramentas e
conhecimento por tipo de trabalho. Uma versão que isolasse apenas projetos e conversas
resolveria o problema secundário e deixaria o principal de fora.

### Não objetivos (nesta fase)

- **Pack v2.** O manifesto versionado, o registry, as dependências e os providers novos
  continuam sendo trabalho próprio e independente (§36 da arquitetura). O que esta fase
  entrega é o *isolamento* das skills e ferramentas que já existem — não um formato novo de
  distribuição.
- **Wiki de nível Workspace.** Decidido em 2026-08-08 (§13.5): nesta fase as wikis OKF
  continuam por projeto, apenas isoladas junto com eles. A base compartilhada pelo Workspace
  (MITRE ATT&CK no Cyber, por exemplo) vem numa fase seguinte, com uso real para orientar o
  desenho. **É a lacuna conhecida desta entrega.**
- **Políticas por Workspace.** A política efetiva continua sendo instalação ∩ projeto.
- **Secrets por Workspace.** Segredos de ferramenta continuam globais (Fase 4).
- **Runtime snapshot e Capability Resolver** (Fase 4).
- **Mover projeto entre Workspaces** como comando próprio. Decidido em 2026-08-08 (§13.1): o
  export/import da F17 cobre o caso, que é raro por construção (§13.4). **Mas a integridade
  de identidade que isso exige é obrigatória nesta fase** — §13.1.1.
- **Export/import de Workspace.** A F17 exporta projeto; o análogo no nível do ambiente fica
  para depois.

## 3. O que pertence ao Workspace

Este é o inventário que define o boundary. Ele é derivado do §17 de
`workspaces-and-packs.md`, resolvido contra o que o harness de fato persiste hoje.

### 3.1 Ganham `workspace_id` direto

| Entidade | Onde vive | Observação |
|---|---|---|
| `Project` | `store.json` → `projects[]` | não confundir com `sandbox_id` (Fase 0) |
| `Session` | `store.json` → `sessions[]` | **inclusive as avulsas** (`project_id: null`) |
| `Persona` | `store.json` → `personas[]` | as de `origin: 'system'` são exceção — §3.4 |
| `PromptTemplate` | `store.json` → `promptTemplates[]` | |
| `AuditEvent` | `store.json` → `audit[]` | log continua global e append-only; `null` = evento de máquina |

### 3.2 Herdam via projeto (nenhuma mudança de schema)

| Entidade | Chave de herança |
|---|---|
| `Routine` | `project_id` (obrigatório — rotina sempre pertence a um projeto) |
| `BatchRun` / `BatchRunItem` | `project_id` (obrigatório — mesma razão) |
| `KnowledgeBundle` | `project_id` |
| `DataSource` | `project_id` |
| `ChatMessage` | `session_id` |
| Arquivos do projeto | a própria `root_path` |

Herdar é preferível a duplicar o campo: um `workspace_id` gravado numa rotina pode divergir
do projeto dela, e aí existem duas respostas para a mesma pergunta.

### 3.3 Skills e ferramentas: separadas em disco, não por campo

`SkillPackage` e `ToolPackage` **não** recebem `workspace_id` — mas não porque sejam globais.
É o contrário: elas passam a ser **fisicamente instaladas por Workspace** (§7), e o Workspace
a que pertencem é o diretório onde moram. Um campo seria uma segunda fonte de verdade sobre a
mesma coisa.

Isso reverte o WF-06 da arquitetura ("ativar um Pack não duplica arquivos físicos"). A
justificativa está no §7.1.

### 3.4 Personas de sistema

`buildSystemPersonas` semeia personas embutidas a cada startup (`origin: 'system'`, não
editáveis, não removíveis). Elas existem em **todos** os Workspaces.

A implementação mais simples é `workspace_id: null` significando "vale em todos", e o filtro
tratando `null` como sempre visível. Isso evita N cópias da mesma persona de sistema e evita
que `ensureSystemPersonas` tenha que iterar Workspaces.

O mesmo tratamento vale para eventos de auditoria de máquina, que hoje já têm
`project_id: null` com o sentido de "não pertence a caso nenhum".

## 4. Contratos (`packages/contracts`)

```ts
export const Workspace = z.object({
  workspace_id: z.string(),
  slug: z.string(),
  name: z.string(),
  description: z.string().default(''),
  icon: z.string().default('🗂'),
  color: z.string().default('slate'),
  /** Só o `Default`. `deletable` NÃO é campo: é derivado daqui (§16.2 da arquitetura). */
  builtin: z.boolean().default(false),
  /** Arquivado sai do seletor e não dispara rotinas; nada é apagado (§30.1). */
  archived: z.boolean().default(false),
  /** Sugestão inicial de persona ao abrir conversa — não é restrição (§16.1). */
  active_persona_id: z.string().nullable().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});

export const WORKSPACE_DEFAULT_ID = 'default';

export type CreateWorkspaceInput = {
  name: string;
  description?: string;
  icon?: string;
  color?: string;
  /** `minimal` = piso funcional (§29.1); `duplicate` exige `source_workspace_id`. */
  start_from: 'minimal' | 'duplicate';
  source_workspace_id?: string;
};

/** Vistoria antes de excluir — nada é gravado (mesma disciplina de `inspectProjectMove`). */
export interface WorkspaceDeletionCheck {
  workspace_id: string;
  name: string;
  projects: number;
  sessions: number;
  routines: number;
  batch_runs: number;
  audit_events: number;
  /** Pastas de projeto que NÃO serão tocadas — o diálogo precisa dizer isso (§9.4). */
  untouched_root_paths: string[];
}
```

Campos acrescentados às entidades do §3.1:

```ts
// Project, PromptTemplate, BatchRun
workspace_id: z.string(),

// Session — obrigatório e não-nulo, inclusive nas avulsas
workspace_id: z.string(),

// Persona, AuditEvent — null = vale em todos (§3.4)
workspace_id: z.string().nullable().default(null),
```

`start_from: 'default'` do §29 da arquitetura **não** entra: "copiar do Default" é o mesmo
código de `duplicate` com a origem fixada, e duas opções para um comportamento só é armadilha
de manutenção. A UI pode apresentar as duas; o contrato tem uma.

## 5. Migração

### 5.1 Onde

Em `normalizePersisted` (`packages/project-store/src/json-store.ts`), no mesmo lugar onde a
Fase 0 já resolveu o rename, e **depois** dele — a ordem importa, porque a Fase 0 é o que
garante que nenhum `workspace_id` legado seja confundido com este.

`Persisted.version` sobe para `2`. `load()` passa a aceitar `1` e `2`, normalizando `1`.

### 5.2 O quê

```text
1. Criar `workspaces: [Default]` se ausente.
   id: 'default', slug: 'default', name: 'Default', builtin: true

2. Todo projeto sem workspace_id      → 'default'
   Toda sessão sem workspace_id       → 'default'
   Todo prompt sem workspace_id       → 'default'

3. Personas: origin 'system'          → workspace_id null  (§3.4)
             origin local/imported    → 'default'

4. Auditoria: eventos com project_id ou session_id → 'default'
              eventos de máquina                   → null

(Sessões avulsas não exigem movimentação em disco — ver §5.3.)
```

### 5.3 Sandbox das conversas avulsas — revisado (2026-08-08)

**A versão anterior desta seção estava errada, e a correção economiza a parte mais arriscada
da migração.**

Ela afirmava que as conversas avulsas compartilham uma árvore global e que isso viola o
critério "não recupera arquivos de B" do §34. A leitura do código desmente:

- o cwd de uma avulsa **já é isolado por sessão** — `standaloneSessionDir(session_id)` em
  `piHarness.ts:700`, e esse diretório é também o `workspace_root` do registro de ferramentas;
- o shim **recusa caminho fora dessa raiz** (`pleiadesToolsExtension.ts:234`, *"Caminho fora
  do workspace bloqueado"*).

Ou seja: o isolamento entre conversas avulsas já existe, e como toda conversa pertence a um
só Workspace, o isolamento entre Workspaces vem junto. Não há vazamento a fechar.

**O que restava justificar a partição era a exclusão em cascata** (§6.5): apagar o Workspace
precisa apagar os sandboxes das avulsas dele. Mas isso se resolve por enumeração — as sessões
do Workspace são conhecidas, e apagar o diretório de cada uma é direto.

**Decisão: não particionar.** Mover diretórios de sessão em disco tem risco real (arquivo em
uso, permissão, migração parcial) e o benefício seria estético. A cascata do §6.5 enumera.

O único resquício global é `standaloneLegacyRoot()`, usado como *fallback de leitura* de
imagens coladas antes do cwd por sessão (`realBackend.ts:366`). É caminho de leitura por
caminho relativo conhecido, não diretório exposto ao agente, e some sozinho conforme as
conversas antigas forem sendo apagadas.

### 5.4 Idempotência

Toda a migração é `if (campo === undefined)`. Reexecutar não muda nada, e um store já migrado
que passe de novo por `normalizePersisted` sai idêntico. Mesmo contrato da Fase 0.

## 6. Onde o isolamento é aplicado

**Regra: `JsonStore` e `ProjectStore` nunca devolvem registro de outro Workspace que não o
ativo.**

### 6.1 Por que não na UI

O renderer não é o único consumidor do store. Ao montar um turno, o backend do main consulta
o store diretamente para resolver skills, ferramentas e persona, materializa esse conjunto num
registro por sessão (`PLEIADES_TOOLS_REGISTRY`) e só então spawna o Pi. A extensão que o Pi
carrega lê o registro já pronto — ela nunca vê o store.

Ou seja: **o que o agente enxerga é decidido no main, antes de qualquer coisa que a UI faça.**
Um filtro só no renderer deixaria a tela correta e o agente com o Workspace inteiro. É a pior
categoria de falha — invisível em teste manual, e contrária à garantia que o usuário leu.

### 6.2 Estado ativo

O Workspace ativo é estado do processo main, persistido em `settings.json`
(`packages/project-store/src/settings.ts`), não em `store.json`: é preferência de sessão de
trabalho, não conteúdo do usuário.

```ts
activeWorkspaceId: string   // default: WORKSPACE_DEFAULT_ID
```

Um `activeWorkspaceId` apontando para Workspace inexistente ou arquivado cai para `default`
no startup, sem erro. É o caminho que um store restaurado de backup vai percorrer.

### 6.3 Métodos afetados

Filtro por `workspace_id === active` (ou `null`, onde o §3.4 se aplica):

| Método | Arquivo |
|---|---|
| `listProjects` | `json-store.ts:258` |
| `getProject` | `json-store.ts:261` — retorna `undefined` se for de outro Workspace |
| `listSessions` | `json-store.ts:377` |
| `getSession` | `json-store.ts:382` |
| `listPersonas` | `json-store.ts:505` |
| `getPersona` | `json-store.ts:508` |
| `listPromptTemplates` | `json-store.ts:605` |
| `listRoutines` | `json-store.ts:1202` — via `project_id` |
| `getRoutine` | `json-store.ts:1207` |
| `listBatchRuns` | `json-store.ts:1240` |
| `getBatchRun` | `json-store.ts:1245` |
| `listAuditEvents` | `json-store.ts:1287` |
| `getMessages` | `json-store.ts:483` — via `session_id` |

Os `get*` importam tanto quanto os `list*`: são eles que uma chamada com id de outro Workspace
atingiria. **O filtro dos `get*` é o que fecha o WF-08**, porque a API que executa ferramenta
resolve a sessão por id antes de qualquer coisa.

`ProjectStore` (o mock em memória do `preview:web`) recebe o mesmo tratamento — a paridade
entre os dois já é disciplina estabelecida (F17 Fase 0), e é ela que faz a revisão de design
no navegador exercitar o comportamento real.

### 6.4 Escrita

`createProject`, `createSession`, `savePersona` e `savePromptTemplate` carimbam o
Workspace ativo. Nenhum deles aceita `workspace_id` do chamador — se aceitasse,
o renderer poderia escrever fora do boundary, que é exatamente o que o §6.1 recusa.

### 6.5 Exclusão de Workspace

Estende a cascata que `deleteProject` já implementa (`json-store.ts:359`), um nível acima:

```text
deleteWorkspace(id)
  → para cada projeto do workspace: a cascata de deleteProject
  → sessões avulsas do workspace + suas mensagens + o sandbox de cada uma
    (enumerado a partir das sessões — ver §5.3)
  → personas e prompts locais do workspace
  → o registro do workspace

  → o diretório de recursos em ~/.pleiades/workspaces/<id>/ (skills e tools do §7)

  NÃO cascateia:
  → auditoria (a trilha sobrevive ao que ela audita — mesma regra do deleteProject,
    e o próprio workspace.delete faz parte dela)
  → pastas de projeto no disco (são do usuário)
  → skills e ferramentas instaladas em OUTROS workspaces
```

O diálogo de exclusão precisa dizer quantas skills e ferramentas serão desinstaladas — com a
separação física do §7, elas somem de verdade, e o usuário pode ter instalado ali algo que não
tem em mais lugar nenhum.

---

## 7. Skills e ferramentas por Workspace

Esta é a seção que responde ao interesse principal declarado: **isolar conjuntos de
capacidades por tipo de trabalho.**

### 7.1 Decisão: separação física, não habilitação

Há dois desenhos possíveis:

| | **A — instalar uma vez, habilitar em vários** | **B — instalar por Workspace** |
|---|---|---|
| Disco | uma cópia | uma cópia por Workspace |
| Habilitação | mapa de override por Workspace | é o próprio diretório |
| Versões divergentes | exige caminho versionado + namespaces | de graça |
| Atualizar | uma vez, afeta todos | por Workspace |
| Instalar para todos | um passo | N passos |

A arquitetura escolhia **A** (WF-06). **Esta spec escolhe B**, por três razões:

1. **O usuário declarou que divergência de versão é aceitável** (2026-08-08: *"pode acontecer
   até de eu ter [uma ferramenta] numa versão antiga num workspace e numa versão nova em
   outro, e isso não é nenhum problema"*). Era a exigência oposta que forçava o desenho A.
2. **A parte cara desaparece.** Sustentar versões divergentes em A exige caminho de instalação
   versionado (§5.1 da arquitetura) e namespaces globais (§12 de lá) — a Fase 3 inteira. Em B,
   duas versões são duas pastas.
3. **O modelo mental do usuário é B.** "Instaladas e carregadas por workspace" foi a
   formulação dele. Um desenho onde a ferramenta está instalada mas invisível é mais difícil
   de explicar do que um onde ela simplesmente não está ali.

O custo aceito é duplicação em disco. Para skills (markdown) é desprezível; para ferramentas
com dependências pesadas, é real e deve aparecer na UI como tamanho ocupado por Workspace.

### 7.2 Layout em disco

```text
~/.pleiades/
├── pi-home/agent/              ← PI_CODING_AGENT_DIR — permanece GLOBAL
│   ├── auth.json               ← credenciais (§10): nunca por Workspace
│   ├── models.json
│   └── extensions/             ← o shim pleiades-tools.ts
│
└── workspaces/
    ├── default/
    │   ├── skills/
    │   └── tools/
    ├── cyber/
    │   ├── skills/
    │   └── tools/
    └── <workspace_id>/…
```

**`PI_CODING_AGENT_DIR` não pode ser particionado.** É onde vive o `auth.json` do Pi; um dir
por Workspace faria o usuário reautenticar em cada ambiente, violando o critério de aceite 5
da migração (§12.1). Partiona-se apenas `skills/` e `tools/`.

`embeddedPiSkillsDir()` e `embeddedPiToolsDir()` (`json-store.ts:97,105`) passam a receber o
Workspace e a devolver o caminho particionado.

### 7.3 Como o Pi carrega — o que já funciona e o que muda

**Já funciona.** Os dois caminhos de carga são explícitos por caminho absoluto:

- **Skills:** `--no-skills` + `--skill <dir>`, aditivo (`piHarness.ts:648`). O harness já
  passa pastas explícitas quando há persona ativa.
- **Ferramentas:** `PLEIADES_TOOLS_REGISTRY` aponta para um arquivo por sessão com `tool_dir`
  absoluto de cada ferramenta (`piHarness.ts:325`). O shim lê aquele registro e nada mais.

Ou seja: o runtime não precisa saber que Workspaces existem. Ele carrega o que recebe.

**O que muda.** Hoje, uma sessão **de projeto sem persona** não recebe `--no-skills`, e o Pi
faz descoberta automática em `<PI_CODING_AGENT_DIR>/skills`. Esse é o único caminho que
atravessaria Workspaces. Correção: `piArgs` passa a **sempre** usar a forma explícita —
`--no-skills` mais um `--skill` por skill habilitada do Workspace ativo.

É a única mudança real no runtime, e ela também elimina uma descoberta implícita de disco que
já era difícil de auditar.

### 7.4 Identidade dos pacotes é escopada ao Workspace

O id de uma skill deriva hoje do nome da pasta (`sk_<pasta>`). Com diretórios por Workspace,
a mesma pasta em dois Workspaces produz o mesmo id.

**Isso é correto e deliberado:** `sk_impeccable` no Cyber e `sk_impeccable` no Dev são a mesma
capacidade em versões possivelmente diferentes. `Persona.enabled_skill_ids` e
`Session.enabled_skill_ids` referenciam esses ids, e tanto personas quanto sessões são
escopadas ao Workspace — a referência resolve sempre dentro do ambiente certo.

Assimetria a documentar no código, porque é contraintuitiva e alguém vai tentar "consertar":

```text
project_id, session_id, persona_id, template_id, routine_id   → únicos na INSTALAÇÃO (§13.1.1)
skill_package_id, tool_package_id                             → únicos no WORKSPACE
```

### 7.5 Instalação, cópia e atualização

**Instalar age só no Workspace ativo** (decisão do usuário, 2026-08-08). Sem diálogo de
seleção múltipla: o caso comum é instalar uma capacidade específica de um assunto, e perguntar
sempre penalizaria o caso comum para atender o raro.

Para levar a outro ambiente, uma ação na lista:

```text
Impeccable  v1.2                       [Detalhes] [Atualizar] [⋮]
                                                              ├─ Copiar para…
                                                              └─ Desinstalar
```

`copySkillPackageToWorkspace(packageId, targetWorkspaceId)` copia a pasta. Se já existir lá,
informa a versão presente e pergunta — é o mesmo padrão de conflito da F9, e é onde a
divergência de versão fica visível em vez de silenciosa.

**Atualizar age só no Workspace ativo.** Divergir é comportamento previsto, não erro. A tela
de atualizações (F18) passa a mostrar o Workspace de cada pacote, e pode oferecer "atualizar
em todos os workspaces onde está" como ação secundária — sem nunca fazê-lo por conta própria.

### 7.6 O que isso significa para a migração

As skills e ferramentas hoje instaladas em `~/.pleiades/pi-home/agent/{skills,tools}` são
**movidas** para `~/.pleiades/workspaces/default/{skills,tools}`.

Mover, não copiar: é o mesmo sistema de arquivos, a operação é barata, e copiar deixaria uma
árvore órfã que o Pi ainda encontraria por descoberta automática — exatamente o vazamento que
o §7.3 fecha.

Falha ao mover **não pode abortar o startup**: registra na auditoria, mantém a origem, e o
`Default` resolve os dois caminhos até o próximo startup. Diferente do caso das avulsas
(§5.3), aqui a movimentação é necessária — deixar a árvore antiga no lugar reabre a descoberta
automática do Pi, que é justamente o vazamento que o §7.3 fecha.

---

## 8. API do cliente (`PleiadesClient`)

O §31 da arquitetura descartou caminhos REST: não há API HTTP, o bridge IPC é genérico
(`invoke(method, args)`), e o contrato é a interface com ~90 métodos. Reescrever todos para
carregar `workspace_id` seria a mudança mais cara possível para a mesma garantia.

**A superfície existente não muda.** Os métodos passam a retornar filtrado por conta do §6.

Acrescenta-se:

```ts
listWorkspaces(includeArchived?: boolean): Promise<Workspace[]>;
getActiveWorkspace(): Promise<Workspace>;
/** Troca o ativo. Rejeita se houver turno em andamento não confirmado pela UI (§9.3). */
setActiveWorkspace(workspaceId: string): Promise<Workspace>;
createWorkspace(input: CreateWorkspaceInput): Promise<Workspace>;
updateWorkspace(id: string, patch: Partial<Workspace>): Promise<Workspace>;
/** Arquiva/desarquiva. Rejeita no `Default` e no Workspace ativo. */
setWorkspaceArchived(id: string, archived: boolean): Promise<Workspace>;
/** Vistoria — não escreve nada. */
inspectWorkspaceDeletion(id: string): Promise<WorkspaceDeletionCheck>;
/** Rejeita no `Default` (builtin) e no Workspace ativo. */
deleteWorkspace(id: string): Promise<void>;

/* §7.5 — levar uma capacidade a outro ambiente sem reinstalar da origem. */
copySkillPackageToWorkspace(packageId: string, targetWorkspaceId: string): Promise<void>;
copyToolPackageToWorkspace(packageId: string, targetWorkspaceId: string): Promise<void>;
/** Em quais Workspaces esta capacidade existe, e em que versão — para a UI do §7.5. */
listPackagePresence(packageId: string): Promise<{ workspace_id: string; version: string }[]>;
```

`listSkillPackages` e `listToolPackages` **não** mudam de assinatura: passam a listar o
Workspace ativo, pela mesma regra do §6. `installSkillPackage`, `updateSkillPackage` e
`removeSkillPackage` agem no ativo.

`setActiveWorkspace` emite um `HarnessEvent` para o renderer saber que precisa recarregar —
o mesmo canal que já entrega eventos de turno.

## 9. UI

### 9.1 Seletor — topo da Sidebar

```text
┌──────────────────────────────┐
│ 🗂  Cyber Investigation    ▼ │   ← seletor
├──────────────────────────────┤
│ PROJETOS              + ⋮    │   ← Sidebar como é hoje
│ ▸ Operação Alfa              │
│ ▸ Incidente Servidor X       │
```

Acima da lista de projetos, dentro de `Sidebar.tsx`. É onde o usuário já olha para se
localizar, e é coerente com a hierarquia Workspace → Project → Conversation que a Sidebar já
desenha.

**Não vai no `Rail.tsx`.** O Rail é exclusivamente iconográfico, e nome de Workspace não cabe
nele. Um Workspace ativo identificado só por ícone é indistinguível de outro — e a
consequência de errar o Workspace ativo é trabalhar no caso errado.

Comportamento:

- lista os não arquivados, ✓ no ativo;
- campo de busca a partir de 8 Workspaces;
- rodapé: `Novo workspace…` e `Gerenciar workspaces…`;
- com um único Workspace, permanece visível — é o que ensina que o conceito existe;
- atalho de teclado para troca rápida.

### 9.2 A troca limpa o estado do renderer

Este é o ponto de falha mais provável da fase inteira, e é responsabilidade do
`store.tsx`, não do backend.

O renderer mantém em memória, por sessão: `activeSessionId`, `messages`, `toolCalls`,
`artifacts`, `perms`, `diffs`, `generatingSessions`. **Todos precisam ser zerados na troca.**
Sobreviver à troca significa mostrar dados do Workspace anterior dentro do novo — falha de
isolamento visível ao usuário, não detalhe de implementação.

A troca é uma operação só: `setActiveWorkspace` → zerar → recarregar as listas → restaurar
projeto/conversa. Estado parcial no meio disso é o que produz o bug difícil.

### 9.3 Turno em andamento

Se `generatingSessions` não estiver vazio, a troca pede confirmação.

Tecnicamente não há vazamento — o subprocesso do Pi é por sessão, com cwd próprio, e o §19 da
arquitetura já garante que a conversa não muda de Workspace no meio. O problema é de
orientação: o usuário trocaria de ambiente e a resposta apareceria num lugar que ele não está
mais vendo.

### 9.4 Gerenciamento

Aba `Workspaces` no painel de Skills & Ferramentas (`Panels.tsx`), reaproveitando o layout de
abas que já existe ali — é o §27 da arquitetura. O seletor da Sidebar cobre só troca e criação.

Criar espelha o `NewProjectModal.tsx`. Excluir usa a vistoria do §7:

```text
Excluir "Cyber Investigation"?

Serão removidos:
  12 projetos, 87 conversas, 4 rotinas
  registros de auditoria deste workspace

NÃO serão removidos:
  as pastas dos projetos no disco
  as skills e ferramentas instaladas

Esta ação não pode ser desfeita.

              [Arquivar em vez disso]  [Cancelar]  [Excluir]
```

Arquivar como alternativa dentro do próprio diálogo, e não só no menu: quem chegou até aqui
provavelmente quer sumir com o ambiente, não destruí-lo.

### 9.5 Onde o Workspace ativo aparece além do seletor

Em lugar nenhum. Barra de título, composer e cabeçalho de conversa ficam como estão. Um
indicador redundante em três lugares é ruído; o seletor é permanente e sempre visível.

## 10. Governança e segurança

- **Nada de novo em superfície de rede, execução ou permissão.** A Fase 1 é reorganização de
  escopo de dados locais.
- **Perfis de sigilo continuam no projeto.** Um Workspace não afrouxa nem endurece a rota de
  inferência de nada. Isso é deliberado: teto de sigilo é do caso, não do ambiente.
- **Credenciais não se movem.** Chaves de provedor, token do servidor e token de nodo são de
  escopo instalação e continuam em `settings.json`, fora do boundary — é o que garante o
  critério de aceite 9 da migração (§12.1).
- **A auditoria não é cascateada.** Excluir Workspace não apaga a trilha, e `workspace.delete`
  entra nela.

## 11. Plano de implementação

### Fase 1a — modelo e migração (sem UI)

1. `Workspace` + `CreateWorkspaceInput` + `WorkspaceDeletionCheck` em `contracts`.
2. `workspace_id` nas entidades do §3.1.
3. `Persisted.version: 2`, `workspaces[]`, migração do §5.
4. `ensureDefaultWorkspace()` no construtor do `JsonStore`, ao lado de `ensureSystemPersonas`.
5. Testes de migração, no molde de `sandbox-rename.test.ts`.

Verificável sem interface: o app segue funcionando idêntico, com tudo no `Default`.

### Fase 1b — isolamento

6. `activeWorkspaceId` em `settings.ts`, com o fallback do §6.2.
7. Filtro nos `list*` e `get*` do §6.3, em `JsonStore` e `ProjectStore`.
8. Pares internos **não-filtrados** para checagem de identidade (§13.1.1), comentados como
   tal — é o que impede o import de duplicar `project_id` entre Workspaces.
9. Carimbo nas escritas (§6.4).
10. Testes de isolamento do §12.2.

### Fase 1c — skills e ferramentas por Workspace

12. `embeddedPiSkillsDir(ws)` / `embeddedPiToolsDir(ws)` particionados (§7.2).
13. Migração: mover as pastas existentes para `workspaces/default/` (§7.6).
14. `piArgs` sempre explícito — `--no-skills` + `--skill <dir>` também nas sessões de projeto
    sem persona (§7.3). **É a única mudança no runtime, e é a que fecha o vazamento.**
15. Registro de ferramentas da sessão resolvido a partir do Workspace (§7.3).
16. `copySkillPackageToWorkspace` / `copyToolPackageToWorkspace` / `listPackagePresence`.
17. Testes: skill instalada em A não aparece nem é carregada em B.

Esta sub-fase é o objetivo 4 do §2 — o motivo da feature. Vale entregá-la antes da interface
de gestão: com ela pronta e sem UI de Workspace, o `Default` continua funcionando idêntico.

### Fase 1d — operações de Workspace

18. Os métodos do §8, no `PleiadesClient`, `realBackend` e mock.
19. `deleteWorkspace` com a cascata do §6.5 e `inspectWorkspaceDeletion`.
20. `createWorkspace` com `minimal` e `duplicate`.
21. `importProjectBundle` detectando identidade entre Workspaces (§13.1.1) — **obrigatório**,
    não opcional: sem isso a F17 duplica `project_id` em silêncio.

### Fase 1e — interface

22. Seletor na Sidebar (§9.1).
23. Limpeza de estado na troca (§9.2) — o item de maior risco.
24. Aba de gerenciamento, modais de criação e exclusão (§9.4).
25. "Copiar para…" e presença por Workspace na lista de skills/ferramentas (§7.5).

## 12. Critérios de aceite

### 12.1 Migração (o §33 da arquitetura, verificado)

Partindo de uma instalação anterior:

1. Existe exatamente um Workspace, `Default`, `builtin: true`.
2. Todos os projetos, conversas, personas, prompts, rotinas e execuções anteriores estão lá.
3. Toda skill e ferramenta continua instalada e habilitada.
4. Anexos e imagens coladas de conversas avulsas continuam acessíveis.
5. Nenhuma credencial precisa ser redigitada.
6. O comportamento dentro do `Default` é indistinguível do anterior à atualização.

### 12.2 Isolamento (o §34, verificado no store)

Com Workspaces A e B, cada um com projeto, conversa avulsa, persona local e prompt, ativo em A:

1. `listProjects`, `listSessions`, `listPersonas`, `listPromptTemplates`, `listRoutines`,
   `listBatchRuns`, `listAuditEvents` → nenhum registro de B.
2. `getProject`, `getSession`, `getPersona`, `getRoutine` com id de B → `undefined`/`null`.
3. `getMessages` com `session_id` de B → vazio.
4. `listPersonas` inclui as de sistema (`workspace_id: null`).
5. Busca por termo que só existe em B → zero resultados.
6. Um turno montado em A não recebe recurso de B no registro de ferramentas da sessão.
7. Criar projeto em A e ativar B → o projeto some; voltar a A → está lá, intacto.

### 12.3 Skills e ferramentas por Workspace (§7) — o objetivo principal

Skill S instalada só em A; ferramenta T instalada só em B:

1. `listSkillPackages` em A inclui S; em B, não.
2. `listToolPackages` em B inclui T; em A, não.
3. Um turno em A **não recebe** `--skill` apontando para S de B, nem em sessão de projeto
   sem persona — o caminho que hoje dependia de descoberta automática.
4. O `PLEIADES_TOOLS_REGISTRY` de um turno em A não contém `tool_dir` de B.
5. A mesma skill em A e B, em versões diferentes, coexiste; atualizar em A não muda B.
6. `copySkillPackageToWorkspace(S, B)` faz S existir nos dois, independentemente.
7. Desinstalar S em A não afeta a cópia em B.
8. Excluir o Workspace B remove `~/.pleiades/workspaces/<B>/` e não toca em A.
9. `~/.pleiades/pi-home/agent/skills` e `/tools` não existem mais após a migração — se
   existirem, a descoberta automática do Pi pode reintroduzir o vazamento.

### 12.4 Operações

1. `Default` recusa exclusão e arquivamento, com motivo visível na UI.
2. Excluir Workspace não remove pasta de projeto no disco nem skill instalada.
3. `inspectWorkspaceDeletion` não escreve nada — verificável por mtime do `store.json`.
4. Arquivar remove do seletor e preserva tudo; desarquivar devolve intacto.
5. Duplicar copia configuração e recursos locais, e não copia projetos nem conversas.
6. Trocar de Workspace com turno em andamento pede confirmação.
7. Trocar de Workspace não deixa mensagem, tool call ou aprovação do anterior na tela.

### 12.5 Integridade de identidade (§13.1.1)

1. Exportar projeto do Workspace A, ativar B, importar → a UI informa que o projeto já existe
   em A e pede decisão; **em nenhum caminho** o store fica com dois `project_id` iguais.
2. Após qualquer importação, `projects`, `sessions`, `personas`, `promptTemplates` e
   `routines` não têm id repetido — verificável por asserção direta sobre o `store.json`.
3. Toda sessão, rotina, fonte de dados e wiki aponta para um `project_id` que existe.
4. Nenhuma sessão referencia `workspace_id` inexistente.

## 13. Questões em aberto

### 13.1 Mover projeto entre Workspaces — decidido: fora de escopo

**Decisão (2026-08-08): não se implementa "mover projeto" nesta fase nem depois dela**, salvo
demanda concreta. A operação é rara — acontece uma vez, quando o usuário cria um Workspace
novo e quer levar para lá o que já existia — e o export/import de projeto (F17) já cobre o
caso, ainda que por um caminho mais longo.

O que **não** decorre disso, e é obrigatório na Fase 1c: ver §13.1.1.

#### 13.1.1 `project_id` é único globalmente — e o import precisa saber disso

A importação de projeto **preserva identidades por princípio** (`project-bundle.ts:568`), e a
UI de conflito diz isso ao usuário: *"Já existe um projeto com esta identidade nesta máquina:
a importação vai atualizá-lo, não duplicá-lo"* (`project-bundle.ts:748`). A verificação é um
`store.getProject(data.project.project_id)` (`:588`).

Esse `getProject` passa a ser filtrado por Workspace (§6.3). O encontro das duas coisas
produz um bug silencioso:

```text
Projeto P existe no Default.
Usuário exporta P, ativa o Cyber, importa.
  getProject(P) no Cyber  → undefined   (o filtro escondeu o do Default)
  import conclui "é novo" → adota P
Resultado: dois registros com o mesmo project_id, em Workspaces diferentes.
```

`project_id` é referenciado por `Session.project_id`, `Routine.project_id`,
`DataSource.project_id`, `KnowledgeBundle.project_id`, `BatchRun.project_id` e
`AuditEvent.project_id`. Duplicá-lo não dá erro — dá resultado errado, em silêncio, em seis
lugares.

**Decisão: `project_id` é único na instalação inteira, não por Workspace.** O mesmo vale para
`session_id`, `persona_id`, `template_id` e `routine_id`.

Implicações para a Fase 1b/1c:

1. Os `list*`/`get*` filtrados do §6.3 precisam de um par **interno e não-filtrado** —
   `findProjectAnyWorkspace(id)` e equivalentes — usado exclusivamente para checagem de
   identidade e integridade referencial. Ele **não** vai ao `PleiadesClient`: é interno ao
   store, e a distinção precisa estar comentada no código, senão alguém "conserta" o filtro
   usando o não-filtrado por engano.
2. `importProjectBundle` usa o não-filtrado para detectar identidade. Ao achar o projeto em
   **outro** Workspace, a decisão é do usuário, na tela de conflito que já existe:

   ```text
   Este projeto já existe no workspace "Default".

   ○ Atualizá-lo lá  (comportamento atual — o projeto continua no Default)
   ○ Trazer para "Cyber"  (muda o workspace do projeto e das conversas dele)
   ● Cancelar
   ```

   A segunda opção **é** o "mover projeto" desta seção — só que como resolução de conflito de
   uma operação que o usuário já iniciou, e não como comando próprio. Custa uma opção numa
   tela existente, em vez de um fluxo novo.
3. Se essa segunda opção for implementada, a auditoria **não** acompanha o projeto. A trilha é
   append-only, e reescrevê-la para arrumar a apresentação corrói a garantia inteira. O
   movimento entra como evento novo nos dois Workspaces.

### 13.2 Conversas avulsas de Workspace arquivado

Um Workspace arquivado não aparece no seletor. Suas conversas avulsas ficam inalcançáveis até
desarquivar. É aceitável, mas merece verificação com o usuário — pode ser que "arquivar" seja
lido como "esconder projetos", não "esconder tudo".

### 13.3 `slug` é necessário nesta fase?

O §16 da arquitetura prevê `slug`, útil para deep links (`pleiades://workspace/cyber/…`) e
para o caminho do sandbox. Mas deep link de Workspace não existe, e o caminho pode usar o id.

Inclinação: manter no schema, gerado a partir do nome, sem uso nesta fase. O custo é um campo;
o custo de acrescentá-lo depois é uma migração.

### 13.4 Quantos Workspaces é realista? — resolvido

**Resposta do usuário (2026-08-08): três a quatro, um por _tipo de trabalho_.** O conjunto
declarado como exemplo:

```text
1. Default
2. Cyber
3. Dev
4. Perícia de Local e Plantão
```

Isso confirma a hipótese do desenho e tem três consequências concretas:

1. **O seletor está dimensionado certo.** Com 4 itens, a busca a partir de 8 nunca aparece na
   prática — vira defesa contra crescimento, não parte do fluxo. O seletor pode privilegiar
   leitura direta da lista inteira, sem paginação nem agrupamento.
2. **Configuração por Workspace vale o investimento.** Um Workspace de longa duração, que
   agrega muitos projetos ao longo de meses, justifica ter Packs, políticas e assistente
   próprios — que é a premissa da Fase 2. Se a razão fosse um Workspace por caso, esse
   investimento seria desperdiçado e a hierarquia teria um nível a mais que o necessário.
3. **Migrar conteúdo entre Workspaces é raro por construção.** Reforça a decisão do §12.1: a
   necessidade aparece uma vez, na criação de cada ambiente, e não recorrentemente.

### 13.5 Wiki de nível Workspace — decidido: fase seguinte

**Decisão (2026-08-08): a Fase 1 isola as wikis por projeto; a wiki compartilhada pelo
Workspace vem depois, com uso real para orientar o desenho.**

É a lacuna conhecida desta entrega, e vale registrar por que ela não sai barato como skills e
ferramentas saíram.

Uma `KnowledgeBundle` hoje é uma pasta **dentro da pasta do projeto**: o registro guarda
`project_id` e `root_relative_path`, e o caminho absoluto é rederivado de `project.root_path`
(`realBackend.ts:988-1000`). Todo o mecanismo — validação, boundary, catálogo, o gate de
injeção da F8, o "salvar aprendizado" da F3 fase 2 — assume essa ancoragem.

Uma wiki de Workspace não tem projeto ao qual se ancorar. Precisa de:

- uma raiz nova (`~/.pleiades/workspaces/<id>/knowledge/`, ou uma pasta escolhida pelo usuário);
- registro com `workspace_id` em vez de `project_id`, e um boundary que não derive de projeto;
- resolução em dois níveis no turno: wikis do projeto **mais** wikis do Workspace, com
  precedência definida quando as duas trouxerem a mesma página;
- decisão sobre o "salvar aprendizado": escrever numa wiki de Workspace a partir de uma
  conversa de projeto atravessa um boundary que hoje não existe.

Nada disso é difícil isoladamente. Junto, é comparável à Fase 1c inteira — e o desenho da
precedência é o tipo de coisa que fica melhor depois de ver o usuário usar o Cyber por
algumas semanas.

**Enquanto isso:** uma wiki que sirva a todos os projetos de um Workspace pode ser registrada
em cada projeto que precise dela, apontando para a mesma pasta. É repetitivo, mas funciona e
não exige código novo.

---

## 14. Notas de implementação — Fase 1a (2026-08-08)

Entregue: modelo, migração e testes. Sem UI, sem isolamento ainda — o app funciona idêntico,
com tudo no `Default`.

### O que foi feito

| Item do §11 | Onde |
|---|---|
| `Workspace`, `WORKSPACE_DEFAULT_ID`, `CreateWorkspaceInput`, `WorkspaceDeletionCheck`, `workspaceSlug` | `packages/contracts/src/index.ts` |
| `workspace_id` em `Project`, `Session`, `PromptTemplate` (obrigatório) e `Persona`, `AuditEvent` (nullable) | idem |
| `Persisted.version: 2`, `workspaces[]`, migração | `packages/project-store/src/json-store.ts` |
| `ensureDefaultWorkspace()`, `listWorkspaces`, `getWorkspace`, `activeWorkspaceId` | idem |
| Paridade no mock do `preview:web` | `packages/project-store/src/index.ts` |
| 16 testes de migração | `packages/project-store/src/workspace-migration.test.ts` |

### Decisões tomadas na implementação

**`BatchRun` herda via projeto, não ganha campo.** O §3.1 original o listava como campo
direto, o que contradizia o argumento do §3.2 — `BatchRun.project_id` é obrigatório, então um
`workspace_id` próprio seria uma segunda resposta para a mesma pergunta. Spec corrigida.

**`workspace_id` usa `.default(WORKSPACE_DEFAULT_ID)` no schema, mas é obrigatório no tipo.**
Em zod, `.default()` torna o campo opcional na *entrada* e obrigatório na *saída*. O resultado
é o melhor dos dois: `const p: Project = {…}` sem o campo é erro de compilação — foi assim
que os seis pontos de construção apareceram —, e ao mesmo tempo `.parse()` de fixture antiga
ou de dado legado resolve para o `Default`, que é o fallback que o §31 da arquitetura já
previa.

**`activeWorkspaceId()` existe desde já, devolvendo sempre o `Default`.** É costura
deliberada: todo carimbo de escrita passa por ela, então a Fase 1b troca **um método** em vez
de trinta chamadas.

**`ensureDefaultWorkspace` reafirma `builtin` e `archived` a cada startup.** São invariantes
do `Default`, e um `store.json` editado à mão ou restaurado de backup não deve conseguir
violá-las. Coberto por teste.

### Um bug encontrado pelos testes, e o que ele ensina

A primeira versão rodava o rename da Fase 0 (`workspace_id` → `sandbox_id`) em todo
carregamento. Funcionava na migração — e destruía dado a partir do segundo boot: com a Fase 1a,
`workspace_id` existe de novo, com o significado novo, e o rename o devorava para dentro de
`sandbox_id`. Um projeto no Workspace `Cyber` voltaria ao `Default` ao reabrir o app, em
silêncio.

Conserto: o rename é condicionado a `fromVersion < 2`.

Duas lições registradas para as fases seguintes:

1. **Migração de rename precisa de gate de versão, sempre.** Normalização idempotente por
   ausência de campo (`??=`) é segura; renomear chave não é, porque o nome antigo pode voltar
   a ser válido com outro sentido — que é exatamente o que aconteceu aqui.
2. **O teste de idempotência é o que pegou.** "Abrir o store duas vezes produz o mesmo
   arquivo" parece burocrático e foi o único que viu o problema. Vale repetir na Fase 1b, com
   mais de um Workspace existindo.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 579 testes em 44 arquivos, todos passando (eram 563 em 43).
- Checagem por mutação nos dois pontos críticos: desligar o gate de versão derruba 2 dos 16
  testes novos; desligar o rename da Fase 0 derruba 3 dos 5 daquele arquivo.

### Próximo

Fase 1b (§11): `activeWorkspaceId` lendo de `settings.json`, filtro nos `list*`/`get*` do
§6.3, pares internos não-filtrados do §13.1.1, e partição do sandbox das avulsas.

---

## 15. Notas de implementação — Fase 1b (2026-08-08)

Entregue: o isolamento. Ainda sem UI — a troca de Workspace só acontece por chamada de store.

### O que foi feito

| Item do §11 | Onde |
|---|---|
| `activeWorkspaceId` lendo de `settings.json`, com queda para o `Default` | `json-store.ts`, `settings.ts` |
| `setActiveWorkspace`, `createWorkspace` (registro; composição é 1c) | `json-store.ts` |
| Filtro em `listProjects`/`getProject`/`listSessions`/`getSession`/`listPersonas`/`getPersona`/`listPromptTemplates`/`listRoutines`/`getRoutine`/`listBatchRuns`/`getBatchRun`/`listAuditEvents`/`getMessages` | idem |
| Pares não-filtrados `find*AnyWorkspace` (§13.1.1) | idem |
| Paridade completa no mock do `preview:web` | `packages/project-store/src/index.ts` |
| 16 testes de isolamento | `packages/project-store/src/workspace-isolation.test.ts` |

### Uma premissa da spec que estava errada

O §5.3 afirmava que as conversas avulsas compartilham uma árvore global e que isso viola o
critério "não recupera arquivos de B". **Falso.** O cwd de uma avulsa já é isolado por sessão
(`piHarness.ts:700`), esse diretório é o `workspace_root` do registro de ferramentas, e o shim
recusa caminho fora dele (`pleiadesToolsExtension.ts:234`). Como toda conversa pertence a um
só Workspace, o isolamento entre ambientes vem junto.

O que restava justificar a partição era a cascata de exclusão — e isso se resolve enumerando
as sessões do Workspace, que já são conhecidas.

**Decisão: não particionar.** Mover diretórios de sessão tem risco real (arquivo em uso,
permissão, migração parcial) e o ganho seria estético. Item 10 do plano removido; §5.3
reescrito com a leitura correta do código.

Vale o registro porque foi o segundo caso, nesta feature, de uma afirmação plausível que o
código desmentiu — o primeiro foi a extensão de ferramentas "consultando o store", que na
verdade lê um registro por sessão. Em ambos, a conclusão arquitetural sobreviveu; o
argumento é que estava errado.

### Duas escolhas de desenho

**`null` significa "vale em todos".** Personas de sistema e eventos de máquina de auditoria
não pertencem a Workspace nenhum, e `inActiveWorkspace(null) === true` os torna visíveis em
todos os ambientes sem N cópias. É o mesmo sentido que `project_id: null` já tinha no log.

**Rotinas e execuções em lote filtram via projeto**, por `projectInActiveWorkspace`. Projeto
inexistente devolve `false`: registro órfão não deve reaparecer em ambiente nenhum.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 595 testes em 45 arquivos (eram 579 em 44).
- Checagem por mutação, um ponto de cada vez, para provar que os testes mordem:

| Mutação | Testes derrubados |
|---|---|
| `inActiveWorkspace` sempre `true` | 8 |
| `getProject` sem filtro | 2 |
| `getSession` sem filtro | 1 |
| `getMessages` sem filtro | 1 |
| queda para o `Default` removida | 2 |

### Próximo

Fase 1c (§11): skills e ferramentas por Workspace — diretórios particionados, `piArgs` sempre
explícito, `copy*ToWorkspace`. É o objetivo 4 do §2, o motivo da feature.

---

## 16. Notas de implementação — Fase 1c (2026-08-08)

Entregue o objetivo 4 do §2 — **o motivo pelo qual a feature existe**. Skills e ferramentas
são instaladas, listadas, atualizadas e carregadas por Workspace. Ainda sem UI.

### O que foi feito

| Item do §11 | Onde |
|---|---|
| `workspaceResourcesDir`, `embeddedPiSkillsDir(ws)`, `embeddedPiToolsDir(ws)` | `json-store.ts` |
| `legacyPiSkillsDir/ToolsDir` + `migrateLegacyResourceDirs` (§7.6) | idem |
| Overrides aninhados por Workspace, `version: 3` | idem |
| `copySkillPackageToWorkspace`, `copyToolPackageToWorkspace`, `listPackagePresence` (§7.5) | idem |
| `isManagedResourcePath` — o gate de "abrir pasta" segue a partição | idem + `main/index.ts` |
| `piArgs` sempre explícito (§7.3) | `main/piHarness.ts` |
| 13 testes de recursos + 6 de `piArgs` | `workspace-resources.test.ts`, `piHarness.skills.test.ts` |

### Três problemas que o typecheck e os testes encontraram

**1. O getter reavaliava `dataDir()`.** `skillsDir`/`toolsDir` eram campos fixados no
construtor; virei-os getters para acompanhar o Workspace ativo. Só que `dataDir()` deriva de
`$HOME`, e os testes restauram `$HOME` depois de construir o store — **a instância passaria a
escrever no `~/.pleiades` real do usuário**. Conserto: `dataRoot` fixado na construção; o que
varia por Workspace é o segmento, não a raiz.

**2. Overrides eram um mapa plano.** `skillOverrides[package_id]`, com ids derivados do nome
da pasta e portanto iguais entre Workspaces (§7.4). Duas cópias de `impeccable` compartilhariam
habilitação, hash e origem — desabilitar no Cyber desabilitaria no Dev. Conserto: aninhar por
Workspace (`version: 3`), com todo acesso passando por `skillOv()`/`toolOv()`, para não haver
um segundo lugar decidindo a que ambiente um override pertence.

**3. A migração 2 → 3 detecta por número de versão, não por formato.** Um `SkillOverride` e um
mapa de overrides são ambos objetos; adivinhar qual é qual erraria em algum caso de borda.

### Mudança de comportamento a comunicar

**Skills passam a ser opt-in também em conversa de projeto.** Antes, uma conversa de projeto
sem persona não recebia `--no-skills` e o Pi varria o disco sozinho, carregando qualquer skill
instalada. Agora todas as pastas entram explicitamente.

O caminho normal não muda — a conversa nasce semeada com `default_skill_ids` do projeto e as da
persona. O que some é a skill que nunca foi habilitada em lugar nenhum e entrava só por estar
no disco. Com instalação por Workspace, aquela varredura era justamente o caminho capaz de
carregar a capacidade de outro ambiente.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 615 testes em 47 arquivos (eram 596 em 45).
- Checagem por mutação:

| Mutação | Testes derrubados |
|---|---|
| `skillsDir` volta a ser global | 9 |
| overrides voltam a ser planos | 1 |
| migração das raízes legadas desligada | 3 |
| `--no-skills` removido | 4 |

### Próximo

Fase 1d (§11): operações de Workspace no `PleiadesClient` — `deleteWorkspace` com a cascata do
§6.5 (incluindo o diretório de recursos), `createWorkspace` com `minimal`/`duplicate`,
`inspectWorkspaceDeletion`, e a detecção de identidade entre Workspaces no import (§13.1.1).

---

## 17. Notas de implementação — Fase 1d (2026-08-08)

Entregue: as operações de Workspace, do store até o `PleiadesClient`. Ainda sem UI.

### O que foi feito

| Item do §11 | Onde |
|---|---|
| `updateWorkspace`, `setWorkspaceArchived`, `inspectWorkspaceDeletion`, `deleteWorkspace`, `duplicateWorkspace` | `json-store.ts` |
| Os 11 métodos do §8 no contrato, no `realBackend`, no mock e no cliente IPC | `contracts`, `realBackend.ts`, `shared/backend.ts`, `renderer/client.ts` |
| Skills/ferramentas por Workspace também no mock (getter/setter sobre `Map`) | `packages/project-store/src/index.ts` |
| Identidade entre Workspaces na importação de projeto (§13.1.1) | `project-bundle.ts`, `realBackend.ts` |
| 16 testes de operações | `workspace-operations.test.ts` |

### O incidente: testes escreveram no `~/.pleiades` real

**O que aconteceu.** `activeWorkspaceId()` chamava `loadSettings()`, e `setActiveWorkspace()`
chamava `saveSettings()` — as duas resolvendo `dataDir()` **na hora da chamada**. Vários testes
apontam `$HOME` para um diretório temporário só durante a construção do store e o restauram em
seguida (padrão que já existia, e por bom motivo: garante que o resto do teste não dependa de
`$HOME`). Resultado: a instância lia e **gravava** no `settings.json` do usuário.

**Como apareceu.** Não pelo teste que exercitava o caminho, e sim pela suíte completa: quatro
testes passavam isolados e falhavam juntos, de forma não determinística. A causa era estado
compartilhado — todos os arquivos de teste disputando o mesmo `settings.json` real.

**Estrago e reparo.** A chave `activeWorkspaceId` foi gravada no `settings.json` do usuário e
foi removida. O diretório `~/.pleiades/workspaces/` foi criado com quatro skills e uma
ferramenta vindas de *fixtures* (`exemplo`, `kit-skill`, `analise-audio`,
`pleiades-repo-*`, `converter-audio`). Nenhum recurso real do usuário foi movido ou perdido:
as skills verdadeiras seguem na raiz legada e o `store.json` continua na versão 1 — a migração
de verdade ainda não rodou naquela instalação.

**Conserto.** `loadSettings`/`saveSettings` passaram a aceitar a raiz de dados, e o
`JsonStore` repassa o `dataRoot` fixado na construção.

**A lição, que é a mesma da Fase 1c e agora tem nome.** `dataDir()` resolve `$HOME` a cada
chamada. Qualquer objeto de vida longa que a consulte tardiamente pode acabar num diretório
diferente daquele em que nasceu. Na Fase 1c isso apareceu como getter de diretório; aqui, como
acesso a settings. **Toda leitura ou escrita de disco no `JsonStore` deve derivar de
`this.dataRoot`, nunca de `dataDir()`.** É invariante da classe, e vale conferir contra ele em
qualquer código novo que toque disco.

Vale registrar por que passou despercebido duas vezes: nenhum teste falha quando o alvo é o
diretório *errado mas existente* — ele passa, escrevendo no lugar errado. Só a interferência
entre arquivos de teste denunciou.

### Duas decisões de desenho

**`updateWorkspace` ignora `builtin`, `archived`, `workspace_id` e `created_at`.** Os dois
primeiros têm caminhos próprios com invariantes (Default indestrutível, ativo não arquivável);
deixá-los passar por um patch genérico contornaria as duas. Coberto por teste.

**Duplicar dá identidade nova aos recursos copiados.** Reaproveitar `persona_id`/`template_id`
ligaria as duas cópias — editar num ambiente mudaria o outro. As personas de sistema não são
copiadas: têm `workspace_id: null` e já valem em todos.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 631 testes em 48 arquivos (eram 615 em 47).
- Três execuções seguidas da suíte completa, para confirmar que a não-determinação sumiu.
- `~/.pleiades/settings.json` conferido após as rodadas: sem chaves estranhas.

### Próximo

Fase 1e (§11): a interface — seletor na Sidebar, limpeza de estado na troca (o item de maior
risco), aba de gerenciamento e "Copiar para…" na lista de skills/ferramentas.

---

## 18. Notas de implementação — Fase 1e (2026-08-08)

Entregue: a interface. Com ela, a Fase 1 fecha — o conceito existe para o usuário, e não só
no store.

### O que foi feito

| Item do §11 | Onde |
|---|---|
| Seletor na Sidebar (§9.1), com busca a partir de 8, rodapé de criar/gerenciar e atalho | `components/Workspaces.tsx`, `Sidebar.tsx` |
| `switchWorkspace` — a zeragem do §9.2 | `store.tsx` |
| Confirmação com turno em andamento (§9.3) | `ConfirmSwitchDialog` em `Workspaces.tsx` |
| Aba `Workspaces` no painel de Skills & Ferramentas (§9.4) | `WorkspacesTab`, `Panels.tsx` |
| Modal de criação (`minimal`/`duplicate`) e diálogo de exclusão com vistoria | `NewWorkspaceModal`, `DeleteWorkspaceDialog` |
| "Copiar para…" com presença por Workspace (§7.5) | `CopyToWorkspaceButton`, nos cards de skill e ferramenta |
| Estado e ações de Workspace no contexto do renderer | `store.tsx` |

### A zeragem, que é o item de risco — e por que ela ficou fácil

O §9.2 antecipou certo: é o ponto de falha mais provável da fase. O que fez a implementação
ser curta foi a **ordem**, não a quantidade de código. `switchWorkspace` é uma função só, e
dentro dela toda a zeragem acontece **antes do primeiro `await` de recarga**:

```
setActiveWorkspace (backend) → zerar tudo → recarregar as listas → escolher a conversa
```

Zerar depois de recarregar, ou intercalado, produziria exatamente a janela de estado parcial
que o documento descreve. Duas armadilhas concretas:

**O `currentMsg` é um `ref`, não estado.** Ele guarda qual mensagem de cada sessão está
recebendo tokens. Nenhum `setState` o limpa; sem `currentMsg.current = {}` explícito, um
evento atrasado do ambiente anterior anexaria uma tool call a uma mensagem que a UI não mostra
mais. Vale a regra geral: **em toda troca de contexto, os `ref`s precisam entrar na lista de
limpeza junto com o estado** — eles não aparecem quando se lê o componente procurando por
`useState`.

**`generatingSessions` também é zerado.** O turno continua rodando no backend e a resposta é
gravada normalmente; o que se zera é o rastro na UI, que pertence ao ambiente anterior. É por
isso que o §9.3 é uma confirmação, e não um bloqueio: o dado não se perde, a atenção sim.

### Três decisões de desenho

**A aba corrente de "Skills & Ferramentas" migrou para o store.** "Gerenciar workspaces…"
precisa abrir aquela tela *já* na aba certa, o que faz da aba um destino de navegação, não
estado interno do painel. `openSkillsTab(tab)` faz as duas coisas.

**O atalho (⌘⇧E / Ctrl+Shift+E) também vive no store, e leva à conversa.** O seletor mora na
Sidebar, que é desmontada fora da view de conversa — um atalho registrado no componente só
funcionaria onde ele já está visível, que é justamente onde ele é menos necessário. Com o
aberto/fechado no store, o atalho troca a view e abre o seletor de qualquer lugar. `W` está
fora de cogitação (fecha a janela no Electron) e `K` fica reservado para uma eventual paleta
de comandos.

**"Copiar para…" some quando não há para onde copiar.** Com um único Workspace não arquivado
o botão não é renderizado: um controle cuja única resposta possível é "não" é ruído em uma
lista que já tem quatro ações por linha.

### Um bug de CSS que só apareceu no navegador

`.pop-section` — o título de grupo dentro de um popover — nasceu no seletor de modelos, onde
existe um campo de busca fixo no topo, e por isso gruda em `top: 39px`. Reaproveitado no
"Copiar para…", que não tem busca, o deslocamento virou uma faixa vazia no topo **e a seção
cobriu a primeira linha da lista**. Nem o typecheck nem os testes veem isso; a verificação
visual, sim.

A lição é a mesma que a Fase 1d aprendeu sobre `dataDir()`, em outra camada: **estilo
compartilhado carrega premissas do lugar onde nasceu.** Reusar uma classe é herdar o contexto
dela — aqui, "existe um cabeçalho de 39px acima de mim". O conserto foi escopado
(`.ws-copy-popover .pop-section { position: static }`), e não uma mudança na classe base, que
continua correta onde a premissa vale.

### O bug que o `preview:web` não podia pegar — e a trava que ficou

**O sintoma.** No Electron o app congelava na tela "Detectando ambiente local…", com
`method not invokable over IPC: listWorkspaces` no log. No `preview:web`, nada.

**A causa.** `main/index.ts` mantém uma allowlist `INVOKABLE` — a única porta do renderer para
o backend. Os 11 métodos da Fase 1d entraram no contrato, no `realBackend`, no mock e no
cliente IPC, mas **não nela**. Como a Fase 1e passou a chamar `listWorkspaces` e
`getActiveWorkspace` na carga inicial, o `Promise.all` do boot rejeitava e `setReady(true)`
nunca era alcançado — daí o congelamento, e não uma tela quebrada.

**Por que passou pela Fase 1d inteira.** Porque o `preview:web` chama o mock **direto, sem
IPC**: a allowlist não existe naquele caminho. Toda a verificação visual das fases anteriores
rodou ali, onde o método sempre funciona. É um ponto cego estrutural, não descuido: o ambiente
mais barato de verificar é justamente o que não exercita essa camada.

**Não era o único.** A conferência das duas listas revelou mais dois métodos inalcançáveis no
Electron desde que nasceram: `updateSkillPackage` (F18 — o botão "Atualizar skill") e
`estimateProjectBundle` (F17 — a estimativa na exportação). Ambos implementados, testados no
`preview:web`, e quebrados no app empacotado. O bug da F19 foi o que finalmente denunciou os
três, porque foi o primeiro a cair no caminho de boot em vez de num botão.

**A trava.** `apps/desktop/src/main/ipcInvokable.test.ts` compara `INVOKABLE` com as chamadas
`inv('…')` do `renderer/client.ts`, nas duas direções, lendo os dois arquivos como texto
(`main/index.ts` importa `electron`, que não existe no ambiente de teste). Um terceiro caso
verifica que os regexes ainda casam — sem ele, uma mudança de grafia deixaria os dois
primeiros verdes e inúteis, comparando conjuntos vazios.

**A lição.** Uma lista mantida à mão em paralelo a outra lista sempre diverge; a única questão
é quando se descobre. Quando as duas vivem em camadas com ambientes de verificação diferentes,
descobre-se tarde — aqui, três features depois. **Toda vez que existir um par de listas que
precisam concordar, o teste que as compara vale mais do que a disciplina de mantê-las
sincronizadas**, e custa menos.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 634 testes em 49 arquivos (eram 631 em 48; os 3 novos são os da allowlist).
- Teste da allowlist conferido contra a própria regressão: removendo `'listWorkspaces'` de
  `INVOKABLE`, ele falha nomeando o método.
- `electron-vite build` limpo, com os quatro métodos conferidos no bundle `out/main/index.js`.
- Verificação visual no `preview:web`, com o mock (que tem paridade de comportamento com o
  `JsonStore`, F19 §5 do mock): criar workspace com ativação, **troca com a Sidebar e a
  conversa efetivamente vazias no destino** (a prova visual do §9.2), skills isoladas por
  ambiente, "Copiar para…" mudando a presença para `já instalada · 1.4.0`, vistoria de
  exclusão contando a skill copiada, "Arquivar em vez disso", e o atalho vindo da tela de
  Skills. Temas claro e escuro.

### O que a Fase 1 deixa em aberto

Nada do §11. Continuam fora de escopo, por decisão registrada: mover projeto entre Workspaces
(§13.1), wiki de nível Workspace (§13.5) e o destino das conversas avulsas de Workspace
arquivado (§13.2).
