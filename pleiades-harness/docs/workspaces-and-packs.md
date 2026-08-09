# Pleiades-Harness — Especificação de Workspaces e Packs

**Status:** Proposta de arquitetura  
**Versão:** 1.1  
**Objetivo:** introduzir isolamento por Workspace e evoluir o mecanismo atual de Pacotes para um sistema de composição, distribuição e governança de capacidades.

**Revisão 1.1 — o que mudou:** confronto da versão 1.0 com o código atual
(`packages/contracts`, `packages/project-store`, `apps/desktop`). Foram corrigidos: a colisão
do termo `workspace` com dois usos já existentes (§1.1), a contradição entre registry único e
versões divergentes (§5/§11), o conflito entre isolamento de credenciais e o critério de
migração (§2.1/§33), a semântica de `active_assistant` (§16), a definição de workspace vazio
(§29), o arquivamento (§30), o formato da API (§31) e a camada onde o isolamento é aplicado
(§34). Foi acrescentado o faseamento (§36), que separa o que é barato do que é subsistema novo.

---

# 1. Visão geral

O Pleiades-Harness passa a organizar o ambiente de trabalho segundo quatro conceitos principais:

```text
PACK
  ↓
WORKSPACE
  ↓
PROJECT
  ↓
CONVERSATION
```

Cada conceito possui responsabilidade distinta:

| Conceito | Responsabilidade |
|---|---|
| **Pack** | Distribuir capacidades reutilizáveis |
| **Workspace** | Definir o ambiente operacional disponível |
| **Project** | Isolar contexto, dados e artefatos de uma atividade |
| **Conversation** | Representar uma sessão de interação com o agente |

Em termos conceituais:

```text
Pack         = o que o Harness sabe fazer
Workspace    = quais capacidades e dados estão disponíveis aqui
Project      = em qual problema estou trabalhando
Conversation = o que estou fazendo agora
```

---

## 1.1 Nomenclatura — colisão com o termo `workspace` já existente

O código atual já usa `workspace` com **dois** sentidos, nenhum deles o desta especificação.
A colisão precisa ser resolvida **antes** da primeira linha de implementação, porque o §26
propõe adicionar `workspace_id` a `projects` — campo que já existe com outra semântica.

| Sentido atual | Onde aparece |
|---|---|
| **Sandbox de projeto** — `uid('ws')` gerado por projeto, 1:1 com ele | `Project.workspace_id`, `Session.workspace_id` (`packages/contracts/src/index.ts`, `packages/project-store/src/json-store.ts`) |
| **Pasta-raiz de arquivos do projeto** | `fs-workspace.ts`, `WorkspaceFile`, `listWorkspaceFiles`, `searchWorkspaceFiles`, `readWorkspaceFile`, `Project.read_policy: 'workspace'`, `ApprovalScope: 'workspace'`, bridge de applet `workspace.list/read/write` |

Decisões desta especificação:

1. **"Workspace" permanece o nome de produto** do conceito descrito aqui. É o termo correto
   para o usuário e é o que a UI exibe.

2. **O `Project.workspace_id` atual é renomeado para `sandbox_id`** — ou removido. Ele é
   vestigial: é gravado na criação do projeto e copiado para a sessão, e não há um único
   leitor em `apps/desktop`. O custo do rename é de poucas linhas mais uma normalização
   retroativa. `Session.workspace_id` acompanha o rename.

3. **`workspace_id` passa a significar exclusivamente o Workspace desta especificação**, em
   todas as entidades do §26.

4. **`ApprovalScope: 'workspace'` é renomeado para `'project'`.** Hoje esse escopo significa
   "vale para a pasta do projeto"; mantido o nome, passaria a ser lido como "vale para o
   Workspace inteiro", que é um escopo de aprovação estritamente mais amplo — a ambiguidade
   aqui é uma ampliação silenciosa de permissão.

5. **`WorkspaceFile` e as APIs de arquivo podem manter o nome interno**, mas a UI passa a
   dizer "Arquivos do projeto". A renomeação completa dessas APIs é desejável, porém não
   bloqueia nada e fica fora do caminho crítico.

---

# 2. Princípios arquiteturais

## 2.1 Workspace é um boundary real

Workspace não deve ser apenas um filtro visual.

A troca de Workspace altera efetivamente:

- assistentes;
- prompts;
- skills;
- tools;
- packs ativos;
- bases de conhecimento;
- configurações de modelos;
- políticas de execução;
- credenciais **de escopo `workspace`** (ver ressalva abaixo);
- projetos;
- arquivos;
- conversas;
- memórias;
- artefatos;
- contexto recuperável pelo agente.

Um agente executando dentro de um Workspace não deve enxergar recursos ou dados pertencentes a outro Workspace.

### Ressalva sobre credenciais

Nem toda credencial isola por Workspace. Sem esta distinção, o §2.1 contradiz o critério
de aceitação 9 do §33 ("nenhuma credencial precisa ser digitada novamente"): trocar de
Workspace passaria a exigir reconfigurar as chaves de provedor a cada troca.

Vale a taxonomia do §24:

| Escopo | Exemplos atuais | Isola por Workspace? |
|---|---|---|
| `installation` | chave OpenRouter, chaves de provedores OpenAI-compat, token do PLEIADES Server, token de nodo | **Não.** São da máquina/instalação. |
| `user` | credenciais de assinatura autenticada do Pi | **Não.** |
| `workspace` | segredos declarados por Pack (`SHODAN_API_KEY`, `VIRUSTOTAL_API_KEY`) | **Sim.** |

O que muda ao trocar de Workspace é **quais segredos de escopo `workspace` estão vinculados**,
não a configuração de infraestrutura da instalação.

---

## 2.2 Pack distribui capacidades, não estado operacional

Um Pack pode conter:

```text
Assistants
Prompts
Skills
Tools
Knowledge
Policies
Model recommendations
Schemas
UI contributions
Dependencies
Permission requirements
```

Um Pack não deve conter, por padrão:

```text
Projects
Conversations
User files
Evidence
Workspace memory
Secrets
API keys
Audit records
Runtime state
```

Esses elementos pertencem ao Workspace ou ao Project.

---

# 3. Workspace Default

Toda instalação do Pleiades-Harness deve possuir obrigatoriamente um Workspace:

```text
Default
```

Propriedades:

```yaml
id: default
name: Default
builtin: true
deletable: false
```

O `Default`:

- é criado automaticamente;
- sempre existe;
- não pode ser excluído;
- é selecionado inicialmente em instalações novas;
- recebe os recursos existentes durante a migração de instalações antigas;
- funciona como fallback para clientes antigos que ainda não informem `workspace_id`.

O objetivo é preservar completa compatibilidade com o comportamento atual.

---

# 4. Migração de instalações existentes

A introdução de Workspaces deve ser uma migração semanticamente neutra.

Antes:

```text
Pleiades
├── Assistants
├── Prompts
├── Skills
├── Tools
├── Projects
├── Conversations
└── ...
```

Depois:

```text
Pleiades
└── Workspace: Default
    ├── Assistants
    ├── Prompts
    ├── Skills
    ├── Tools
    ├── Projects
    ├── Conversations
    └── ...
```

## 4.1 Procedimento de migração

0. Renomear o `Project.workspace_id`/`Session.workspace_id` atuais para `sandbox_id` (§1.1),
   liberando o nome antes de qualquer outra coisa.
1. Criar a entidade `Workspace`.
2. Criar o Workspace reservado `Default`.
3. Adicionar `workspace_id` às entidades cujo estado seja contextual.
4. Associar todos os registros existentes ao Workspace `Default`.
5. Preservar integralmente:
   - IDs;
   - timestamps;
   - conteúdo;
   - relacionamentos;
   - históricos;
   - configurações;
   - arquivos.
6. Associar os recursos atualmente instalados ao `Default`.
7. Preservar Packs já importados.
8. Preservar credenciais existentes: as de escopo `installation`/`user` não se movem (§2.1);
   apenas as de escopo `workspace` ganham binding com o `Default`.
9. Manter compatibilidade temporária com chamadas que não forneçam `workspace_id`.
10. Tornar `workspace_id` obrigatório e **não-nulo** internamente após a migração, em todas as
    entidades do §17 — inclusive nas conversas avulsas (§19).

Após a atualização, o usuário deve encontrar no Workspace `Default` exatamente aquilo que possuía antes.

## 4.2 Onde a migração acontece

O harness persiste seu estado num único `store.json` versionado
(`packages/project-store/src/json-store.ts`), com escrita atômica e um ponto de normalização
retroativa já existente — `normalizePersisted()` — que hoje faz exatamente esse tipo de
conserto de registros antigos (rotas de inferência renomeadas, campo `archived` ausente).

A migração deste documento é uma extensão dessa função, mais o bump de `Persisted.version`.
Não há banco relacional nem schema migration a coordenar. Este é o item mais barato de toda
a especificação e não justifica faseamento próprio.

---

# 5. Registry global e ativação por Workspace

Recursos instalados não precisam ser fisicamente duplicados entre Workspaces.

A arquitetura deve separar:

```text
INSTALAÇÃO
│
├── Global Registry
│   ├── Installed Packs
│   ├── Pack Versions
│   ├── Tool Providers
│   └── Shared immutable assets
│
└── Workspaces
    ├── Default
    ├── Cyber
    ├── Development
    └── ...
```

Um Pack é instalado uma única vez na máquina **por versão**.

O Workspace apenas referencia e ativa determinada versão.

Exemplo:

```text
Installed Packs

pleiades-core 1.4
pleiades-cyber 0.1
pleiades-osint 0.3

                    Default   Cyber   Dev
core                   ✓        ✓      ✓
cyber                           ✓
osint                            ✓
```

## 5.1 Coexistência de versões

A versão 1.0 deste documento dizia "instalado uma única vez na máquina" (§5) e, ao mesmo
tempo, "Workspaces podem manter versões diferentes" (§11). As duas coisas só são
compatíveis se o caminho de instalação for **versionado**.

Estado atual: o diretório de instalação **é** a identidade do recurso. Uma skill instalada em
`~/.pleiades/pi-home/agent/skills/<pasta>` tem id `sk_<pasta>`, e esse id é referenciado por
personas e conversas. Cabe **uma versão só**, e atualizar substitui a pasta por cima
(`updateSkillPackage`).

Decisão:

```text
<pack_id>/<version>/…
```

- O registry global indexa `(pack_id, version)`, não `pack_id`.
- `workspace_packs` referencia a tupla; duas versões do mesmo Pack coexistem em disco quando
  dois Workspaces pedem versões diferentes.
- A desinstalação de uma versão só ocorre quando **nenhum** Workspace a referencia.
- Recursos que hoje têm id derivado da pasta (`sk_<pasta>`) precisam de id estável
  independente da versão — é o que o §12 (namespaces) resolve. Sem namespace, esta seção
  não é implementável.

**Consequência de ordem:** §12 é pré-requisito de §5.1, que é pré-requisito de §11.

---

# 6. Pack v2

> **Fundação implementada (2026-08).** O F9 agora aceita um `pack.json` opcional no
> formato `pleiades-managed-pack`, versão 2. Esse subconjunto cobre dependências por
> plataforma, URL HTTPS, tamanho, SHA-256, ZIP/TAR.GZ/raw, staging atômico, cache por
> conteúdo, ativação por Workspace, preview/licença/consentimento e resolução para tools
> e applets. Bundles sem `pack.json` permanecem v1 e não mudam de comportamento. O exemplo
> [`cyber-investigation-full`](examples/workspaces/cyber-investigation-full/) exercita a
> fundação com CyberChef e YARA-X.
>
> Isso **não conclui** o Pack v2 amplo descrito abaixo: assinaturas de publicador,
> resolução semver transitiva, registry/distribuição, providers e namespaces continuam
> como evolução futura. Portanto, nesta seção, “Pack v2” sem qualificativo ainda significa
> o subsistema completo; `pleiades-managed-pack` é sua primeira fatia executável.

> **Escopo.** Esta seção e as §§7–12 descrevem um **subsistema novo**, não uma evolução
> incremental do mecanismo atual. O que existe hoje é o Pacote de Recursos (bundle com
> manifesto, preview de conflitos e resoluções de importação) e o Pacote de Projeto — bons
> mecanismos de **transporte**, e é deles que o §9 herda o fluxo de instalação já pronto.
> Falta tudo o que faz um Pack ser unidade de extensão: registry de instalados, versões
> coexistindo, resolução de dependências com faixas semver, checksums e assinatura,
> identidade de publicador, e a maior parte dos providers do §8.
>
> Pack v2 é **independente de Workspaces** e não deve bloquear nem ser bloqueado por eles.
> Ver o faseamento no §36.

O mecanismo atual de Pacotes deve ser evoluído de um mecanismo de transporte para uma verdadeira unidade de extensão do Harness.

Um Pack deve possuir um manifesto versionado.

Exemplo:

```yaml
schema_version: 2

id: org.pleiades.cyber
name: Pleiades Cyber
version: 0.1.0

description: Capacidades para investigação avançada de crimes cibernéticos.

compatibility:
  pleiades: ">=0.5"
  os:
    - linux
    - macos
    - windows
  architectures:
    - amd64
    - arm64

dependencies:
  packs:
    - id: org.pleiades.core
      version: ">=1.0"

assistants:
  - cyber-investigator

prompts:
  - cyber-analysis
  - forensic-report

skills:
  - investigate-ip
  - triage-pcap
  - triage-malware

tools:
  - cyberchef
  - shodan
  - tshark

knowledge:
  - mitre-attack

permissions:
  - local_execution
  - passive_network

secrets:
  - SHODAN_API_KEY
```

---

# 7. Conteúdo de um Pack

## 7.1 Assistants

Assistentes especializados.

Exemplo:

```text
Cyber Investigator
Software Engineer
Data Analyst
Document Analyst
```

Um Pack pode disponibilizar assistentes, mas não deve substituir automaticamente o assistente ativo de um Workspace existente.

---

## 7.2 Prompts

Prompts reutilizáveis, templates e fragmentos de contexto.

---

## 7.3 Skills

Procedimentos agênticos compostos.

Uma Skill define:

```yaml
id: triage-pcap

inputs:
  - pcap

tools:
  - tshark
  - zeek
  - shodan

max_permission: passive_network

outputs:
  - findings
  - iocs
  - timeline
```

---

## 7.4 Tools

Ferramentas determinísticas disponibilizadas ao agente.

Cada Tool deve declarar:

```text
ID
Provider
Version
Input schema
Output schema
Permissions
Risk class
Timeout
Resource limits
Network requirements
```

---

## 7.5 Knowledge

Um Pack pode carregar bases de conhecimento:

```text
OKF
Markdown
JSON
STIX
Schemas
Datasets
Embeddings pré-gerados
```

O conteúdo deve possuir versão e proveniência.

---

## 7.6 Policies

Packs podem fornecer políticas recomendadas ou requisitos mínimos.

Exemplo:

```yaml
policy:
  external_submission: confirmation
  active_network: confirmation
```

A política efetiva nunca poderá ultrapassar os limites estabelecidos pela política global da instalação.

---

## 7.7 Secrets

O Pack declara somente quais segredos necessita.

Exemplo:

```yaml
secrets:
  - name: SHODAN_API_KEY
    required: true

  - name: VIRUSTOTAL_API_KEY
    required: false
```

Valores nunca entram no Pack exportado.

---

# 8. Providers de Tools

> **Estado atual.** Existe **um** modo de instalação de ferramenta: pasta local com um
> manifesto `tool.json`. Dos providers listados abaixo, nenhum dos que exigem runtime externo
> — `container`, `mcp`, `remote_api`, `local_service`, `python_package`, `node_package` —
> está implementado. Cada um é um projeto próprio, com seu ciclo de vida, isolamento e
> política de rede. A lista abaixo é o alvo, não um incremento.

Pack v2 deve suportar diferentes tipos de implementação.

```text
embedded_library
local_binary
python_package
node_package
container
local_service
remote_api
mcp
```

Exemplos:

```text
CyberChef       → embedded_library
Volatility      → python/local_binary
Ghidra          → local_binary
Timesketch      → local_service
CAPE            → remote/local service
Shodan          → remote_api
```

---

# 9. Instalação de Packs

Fluxo:

```text
Import
  ↓
Validate
  ↓
Inspect manifest
  ↓
Verify integrity/signature
  ↓
Resolve dependencies
  ↓
Show permissions
  ↓
Show dependency installation plan
  ↓
Resolve conflicts
  ↓
Install
  ↓
Enable in Workspace(s)
```

Nenhuma alteração deve ocorrer antes da confirmação final.

Isso preserva o comportamento já apresentado pela interface atual de importação.

---

# 10. Integridade e segurança do Pack

O formato deve prever:

```text
manifest checksum
file checksums
pack checksum
optional digital signature
publisher identity
origin metadata
```

Um Pack importado deve mostrar:

```text
Publisher
Version
Source
Requested permissions
External services
Executables
Containers
Secrets required
Files to be installed
Conflicts
```

---

# 11. Atualização de Packs

Atualizações devem ser explícitas.

```text
pleiades-cyber
0.1.0 → 0.2.0
```

O sistema deve mostrar:

- recursos adicionados;
- recursos removidos;
- novas permissões;
- mudanças de dependência;
- breaking changes.

Não deve ocorrer atualização silenciosa de capabilities.

Workspaces podem manter versões diferentes quando necessário — o que exige o caminho de
instalação versionado do §5.1 e os namespaces do §12. Enquanto esses dois não existirem,
a atualização de um Pack é necessariamente global e afeta todos os Workspaces que o
habilitam; nesse regime intermediário, a tela de atualização deve **listar quais Workspaces
serão afetados** antes de confirmar.

---

# 12. Namespaces

Recursos distribuídos devem possuir identificadores globalmente estáveis.

Exemplo:

```text
org.pleiades.cyber/tool/cyberchef
org.pleiades.cyber/skill/triage-pcap
org.pleiades.cyber/assistant/cyber-investigator
```

Isso evita colisões entre Packs.

A UI pode apresentar apenas nomes amigáveis.

---

# 13. Recursos locais

Usuários continuarão podendo criar:

```text
Prompts
Skills
Tools
Assistants
```

sem precisar construir formalmente um Pack.

Esses recursos pertencem ao próprio Workspace e formam sua camada:

```text
Workspace Local Resources
```

A ordem conceitual é:

```text
Core
  ↓
Enabled Packs
  ↓
Workspace Local Resources
```

Recursos locais podem posteriormente ser selecionados e exportados como um novo Pack.

Na migração inicial, recursos atuais que não possuam proveniência de Pack passam a ser `Local Resources` do Workspace `Default`.

---

# 14. Composição de Packs

Um Workspace pode habilitar vários Packs simultaneamente.

Exemplo:

```yaml
workspace: Cyber Investigation

packs:
  - pleiades-core
  - pleiades-cyber
  - pleiades-osint
  - pleiades-document-analysis
```

Skills e Tools são combinadas.

Não deve existir estratégia genérica "last writer wins".

---

# 15. Resolução de conflitos

## Skills e Tools

IDs diferentes coexistem.

IDs iguais com versões incompatíveis geram conflito explícito.

---

## Assistants

O Workspace escolhe explicitamente seu assistente ativo.

Um Pack pode sugerir um default somente durante a criação do Workspace.

---

## Policies

Aplica-se sempre a política mais restritiva.

```text
SYSTEM POLICY
    ∩
WORKSPACE POLICY
    ∩
PACK REQUIREMENTS
    ∩
TOOL PERMISSION
```

---

## Models

Packs podem recomendar modelos.

O Workspace mantém decisão final dentro dos modelos autorizados pela instalação.

---

# 16. Entidade Workspace

Estrutura mínima:

```yaml
id: uuid
slug: cyber
name: Cyber Investigation
description: Investigação de crimes cibernéticos

builtin: false

active_assistant:
  id: org.pleiades.cyber/cyber-investigator

packs:
  - id: org.pleiades.cyber
    version: 0.1.0
    enabled: true

settings:
  model: auto
  capability_resolution: true

created_at: ...
updated_at: ...
```

## 16.1 Semântica de `active_assistant`

`active_assistant` é **sugestão inicial, não restrição**.

Hoje a persona é escolhida por conversa e travada após a primeira mensagem
(`Session.persona_id`); projetos não têm persona padrão. `active_assistant` do Workspace
preenche o seletor ao criar uma conversa nova e nada mais — o usuário continua podendo
escolher outra persona entre as disponíveis no Workspace.

O que **é** restrição já existe e continua valendo: `Persona.secrecy_ceiling` (a persona nunca
roda em rota mais permissiva que o teto declarado) e a política efetiva do §15.

Um Pack pode sugerir um assistente default **apenas durante a criação do Workspace** (§15).
Habilitar um Pack num Workspace existente nunca troca o `active_assistant` (§7.1).

## 16.2 Estado de `builtin`

```yaml
builtin: true     # somente o Default
deletable: false  # derivado de builtin; não é campo independente
archived: false   # §30
```

`deletable` não é persistido: é derivado de `builtin`. Persistir os dois abre a porta para um
`Default` com `deletable: true` gravado em disco.

---

# 17. Estado pertencente ao Workspace

Devem ser associados a `workspace_id`:

```text
Projects
Conversations
Files
Workspace knowledge
Workspace memory
Artifacts
Secret bindings
Jobs
Tool executions
Approvals
Runtime snapshots
```

Audit events também carregam `workspace_id`, embora o Audit Log possa permanecer fisicamente global e append-only.

## 17.1 Mapeamento sobre as entidades atuais

| Entidade atual | Como recebe o Workspace |
|---|---|
| `projects` | campo `workspace_id` direto |
| `sessions` | campo `workspace_id` direto — inclusive as avulsas (§19) |
| `personas` | campo `workspace_id`; as de `origin: 'system'` são semeadas em **todos** os Workspaces |
| `promptTemplates` | campo `workspace_id` direto |
| `routines` | herda via `Routine.project_id` (rotina sempre pertence a um projeto) |
| `batchRuns` / `batchRunItems` | campo `workspace_id` direto — hoje são listas globais |
| `knowledgeBundles` | herda via projeto; conhecimento **de Workspace** é entidade nova |
| `dataSources` | herda via projeto |
| `audit` | campo `workspace_id`; log continua global e append-only |
| skills / tools instaladas | **não** ganham `workspace_id` — são globais em disco (WF-06); o que é por Workspace é a **habilitação** (§17.2) |

## 17.2 Skills e tools são instaladas por Workspace

> **Revisado em 2026-08-08.** A versão anterior desta seção propunha manter a instalação
> global e tornar apenas a *habilitação* contextual. A F19 §7.1 escolheu o oposto, e a
> especificação de implementação é lá.

Estado atual: skills e tools vivem em `~/.pleiades/pi-home/agent/{skills,tools}`, e `enabled`
é um booleano **global**.

Estado alvo: cada Workspace tem seu próprio par de diretórios sob
`~/.pleiades/workspaces/<id>/`, e o Workspace ao qual uma skill pertence **é o diretório onde
ela mora**. Não há mapa de habilitação por Workspace, porque não há o que habilitar: o que
não está no diretório não existe naquele ambiente.

Isso é viável sem brigar com o runtime porque os dois caminhos de carga do Pi já são
explícitos por caminho absoluto — `--no-skills` + `--skill <dir>` para skills, e o registro
por sessão apontado por `PLEIADES_TOOLS_REGISTRY` para ferramentas. O runtime carrega o que
recebe; não precisa saber que Workspaces existem.

Consequências que este documento precisa absorver:

- **WF-06 revogado** (§32).
- **§5.1 e §12 deixam de ser pré-requisito de versões divergentes.** Namespaces continuam
  desejáveis para Pack v2 (evitar colisão entre publicadores), mas não para permitir que o
  Cyber tenha a versão 1.2 e o Dev a 1.5.
- **§11 simplifica.** "Workspaces podem manter versões diferentes" passa a ser o
  comportamento natural, não uma capacidade a construir.
- **Atualização é por Workspace**, e divergir é previsto — não é estado a corrigir.

---

# 18. Project

Project é a unidade de isolamento de uma atividade dentro do Workspace.

Exemplo:

```text
Workspace: Cyber

Projects
├── Operação Alfa
├── Incidente Servidor X
└── Pesquisa Ransomware
```

Project possui:

```text
Files
Conversations
Project knowledge
Project memory
Artifacts
Metadata
Tool runs
```

---

# 19. Conversation

Toda Conversation pertence obrigatoriamente a um Workspace.

Opcionalmente pertence também a um Project.

```text
Conversation
  workspace_id        obrigatório, não-nulo
  project_id?         null = conversa avulsa
```

Uma conversa não deve ganhar acesso a outro Workspace caso o usuário troque de Workspace durante sua execução.

## 19.1 Conversas avulsas

Conversas sem projeto (`project_id: null`) rodam hoje num diretório isolado por sessão sob
`~/.pleiades/pi-standalone/<sessão>/`, que é o sandbox de arquivos da avulsa (anexos, imagens
coladas, saídas de ferramenta).

Esse caminho é **global**. Mantido como está, arquivos de conversas avulsas de Workspaces
diferentes convivem na mesma árvore e violam o critério "não recupera arquivos de B" do §34.

Decisão: o diretório da avulsa passa a ser particionado por Workspace.

```text
~/.pleiades/standalone/<workspace_id>/<session_id>/
```

A migração move as sessões avulsas existentes para a partição do `Default`, preservando os
`session_id` e os caminhos relativos dos anexos já referenciados nas mensagens.

---

# 20. Runtime Workspace Snapshot

> **Estado atual.** Não existe nada equivalente. Uma execução hoje resolve modelo, rota,
> persona e skills/tools habilitadas no momento do disparo, e não guarda essa resolução.
> Snapshot exige: revisão versionada do Workspace, revisão de política, um store de
> snapshots e a referência ao snapshot em cada tool call e evento de auditoria. Fase 4 (§36).

Ao iniciar uma execução agêntica, o Harness cria um snapshot imutável:

```yaml
workspace_id: cyber
workspace_revision: 42

packs:
  pleiades-cyber: 0.1.0
  pleiades-osint: 0.3.2

assistant: cyber-investigator

tools:
  - tshark@4.x
  - cyberchef@...
  - shodan@...

policy_revision: 11
```

Toda execução e Tool Call referencia esse snapshot.

Isso garante reprodutibilidade e evita que uma mudança de Workspace ou atualização de Pack altere uma execução já iniciada.

---

# 21. Capability Resolver

> **Estado atual.** O conjunto habilitado inteiro vai para o agente a cada turno. Não há
> seleção por relevância. O Resolver é uma feature autônoma — vale por si mesma, com ou sem
> Workspaces — e é a de maior incerteza de projeto do documento: a qualidade da seleção é
> empírica, e uma seleção ruim é pior que nenhuma (a ferramenta certa simplesmente some).
> Deve entrar com métrica de acerto e um modo "sem resolver" para comparação. Fase 4 (§36).

O LLM não deve receber necessariamente todas as Tools disponíveis no Workspace.

Fluxo:

```text
USER REQUEST
      ↓
WORKSPACE
      ↓
ACTIVE PACKS
      ↓
CAPABILITY RESOLVER
      ↓
Relevant Skills
Relevant Tools
Relevant Knowledge
      ↓
LLM
```

Exemplo:

```text
"Analise este PCAP e identifique infraestrutura suspeita."
```

Workspace Cyber possui 60 Tools.

O Resolver fornece somente:

```text
triage-pcap
tshark
zeek
suricata
shodan
virustotal
rdap
```

Benefícios:

- menor contexto;
- menor ambiguidade;
- menor risco de Tool misuse;
- melhor seleção de ferramentas;
- melhor desempenho.

---

# 22. Workspace switching

O seletor de Workspace deve fazer parte do shell principal da aplicação.

Exemplo:

```text
WORKSPACE
[ Cyber Investigation ▼ ]

PROJECT
[ Operação Alfa ▼ ]
```

Ao trocar Workspace:

```text
Skills          mudam
Tools           mudam
Assistant       pode mudar
Knowledge       muda
Projects        mudam
Conversations   mudam
Files           mudam
Memory          muda
Policies        mudam
```

O estado do Workspace anterior permanece preservado.

Ao retornar, a aplicação pode restaurar seu último Project e Conversation ativos.

## 22.1 Onde o seletor mora

O seletor fica no **topo da Sidebar**, acima da lista de projetos.

É onde o usuário já olha para se localizar, e é coerente com a hierarquia
Workspace → Project → Conversation que a própria Sidebar já desenha.

O seletor **não** vai no Rail (barra de ícones à esquerda): o Rail é exclusivamente
iconográfico e nome de Workspace não cabe nele. Um Workspace ativo que só se identifica por
ícone é indistinguível de outro — e a consequência de errar o Workspace ativo é trabalhar no
caso errado.

Comportamento do seletor:

```text
┌────────────────────────────┐
│ WORKSPACE                  │
│ Cyber Investigation      ▼ │
└────────────────────────────┘
```

- lista os Workspaces com ✓ no ativo;
- campo de busca quando houver mais de 7;
- rodapé com `Novo workspace…` e `Gerenciar workspaces…`;
- atalho de teclado para troca rápida.

## 22.2 Requisitos da troca

**A troca deve limpar o estado de sessão do renderer de forma atômica.** Conversa ativa,
mensagens, tool calls, artefatos, aprovações pendentes e propostas de diff são todos estado
em memória por sessão; sobreviver à troca significa mostrar dados do Workspace anterior
dentro do novo. Isso é falha de isolamento visível ao usuário, não detalhe de implementação.

**Restauração.** O último Project e Conversation por Workspace são preferência de UI e
persistem localmente, no mesmo mecanismo já usado para ordenação e grupos abertos da Sidebar.

**Turno em andamento.** Se houver geração em curso, a troca não pode acontecer em silêncio.
O subprocesso do Pi é por sessão e tem cwd próprio, então tecnicamente não há vazamento — mas
o usuário ficaria sem saber onde a resposta vai aparecer. A troca avisa e pede confirmação.

**Primeira execução.** Com um único Workspace (`Default`), o seletor permanece visível mas
discreto. Ele não deve ser escondido: é o que ensina que o conceito existe.

---

# 23. Busca e recuperação

Busca deve ser limitada ao Workspace por padrão.

```text
search(...)
    WHERE workspace_id = current_workspace
```

Recuperação cross-workspace não deve ocorrer implicitamente.

Caso futuramente seja implementada, deve ser uma operação explícita e autorizada.

---

# 24. Secrets

Secrets podem possuir escopo:

```text
installation
user
workspace
```

Para execução, o Harness resolve:

```text
Tool
 ↓
Secret requirement
 ↓
Workspace binding
 ↓
Secure secret store
```

O valor nunca deve entrar no contexto do LLM quando não for necessário.

---

# 25. Audit

Todo evento relevante deve registrar:

```text
user_id
workspace_id
project_id
conversation_id
runtime_snapshot_id
pack_id
pack_version
skill_id
tool_id
tool_version
timestamp
action
result
```

O Audit Log pode ser global para fins administrativos, mas sua visualização normal é filtrada pelo Workspace.

---

# 26. Modelo de dados sugerido

Novas entidades principais:

```text
workspaces
installed_packs
pack_versions
workspace_packs
workspace_settings
workspace_local_resources
workspace_secret_bindings
workspace_runtime_snapshots
```

Entidades existentes passam a incluir `workspace_id`:

```text
projects
conversations
files
memories
artifacts
jobs
tool_runs
audit_events
```

**Atenção ao §1.1:** `projects` e `conversations` **já possuem** um campo `workspace_id` com
outra semântica (o sandbox 1:1 do projeto). O rename da Fase 0 precisa vir antes, ou a
migração sobrescreve dado existente com significado diferente.

O mapeamento concreto sobre as entidades que o harness persiste hoje está no §17.1. Nem tudo
da lista acima existe como entidade separada: `files` é derivado da pasta do projeto,
`memories` ainda não existe, e `jobs`/`tool_runs` correspondem a `batchRuns`/`batchRunItems`.

Das entidades novas do §26, apenas `workspaces` e `workspace_settings` são necessárias na
Fase 1. `installed_packs`, `pack_versions` e `workspace_packs` chegam com a Fase 3;
`workspace_runtime_snapshots` e `workspace_secret_bindings`, com a Fase 4.

---

# 27. Interface de Packs

A tela atual:

```text
Skills | Ferramentas | Pacotes
```

pode evoluir para:

```text
Skills | Ferramentas | Pacotes | Workspaces
```

Dentro de Pacotes:

```text
INSTALADOS

Pleiades Cyber
v0.1.0

Usado por:
✓ Cyber Investigation

[Detalhes] [Atualizar] [Desinstalar]
```

A aba `Workspaces` reaproveita o layout de abas já existente nesse painel, e é onde vive o
gerenciamento completo (criar, renomear, duplicar, arquivar, excluir) — o seletor da Sidebar
(§22.1) cobre apenas a troca e o atalho de criação.

---

# 28. Interface de Workspace

Tela de administração:

```text
Workspace: Cyber Investigation

Overview
Packs
Capabilities
Assistant
Knowledge
Projects
Policies
Secrets
Settings
Audit
```

Nem toda aba existe desde o início. `Overview`, `Projects` e `Settings` são da Fase 1;
`Packs` e `Capabilities` chegam com a Fase 2; `Policies`, `Secrets` e `Audit` com as
Fases 3–4 (§36). Uma aba sem conteúdo real é pior que uma aba ausente.

---

# 29. Criação de Workspace

Fluxo:

```text
New Workspace

Name:
Cyber Investigation

Start with:
○ Mínimo
○ Copiar do Default
● Selecionar Packs
○ Duplicar Workspace

Packs:
☑ Core
☑ Cyber
☑ OSINT

[Create]
```

Duplicar Workspace deve copiar configuração, mas não necessariamente Projects e Conversations.

## 29.1 O que é um Workspace "mínimo"

A versão 1.0 oferecia a opção `Empty`. Um Workspace literalmente vazio é inutilizável no
harness atual: sem persona, sem modelo padrão e sem perfil de sigilo, não é possível abrir
uma conversa — o usuário criaria o Workspace e cairia numa tela morta.

`Mínimo` é o piso funcional, não o vazio:

```text
Personas de sistema           sempre presentes (origin: 'system')
Perfil de sigilo padrão       herdado da instalação
Rota/modelo padrão            herdados da instalação
Packs                         nenhum
Recursos locais               nenhum
Projetos / Conversas          nenhum
```

Ou seja: um Workspace onde já dá para conversar, e nada além disso.

## 29.2 Escopo de "Duplicar"

Duplicar copia:

```text
Packs habilitados e suas versões
Assistente ativo
Settings e políticas do Workspace
Recursos locais (prompts, personas, skills e tools locais)
Vínculos de secret (as referências, nunca os valores — §7.7)
```

Duplicar **não** copia:

```text
Projects
Conversations
Files
Memória e artefatos
Histórico de auditoria
```

---

# 30. Exclusão e arquivamento

`Default`:

```text
delete  = proibido
archive = proibido
```

Outros Workspaces:

```text
Archive
Delete
```

## 30.1 Arquivar

**Arquivar é reversível e não destrói nada.** Um Workspace arquivado sai do seletor da
Sidebar, seus projetos e conversas saem da busca, e suas rotinas agendadas não disparam. Todo
o conteúdo permanece em disco e volta intacto ao desarquivar.

É o mesmo verbo que os projetos já têm (`Project.archived`), com o mesmo contrato: sumir da
vista sem sumir do disco. Um Workspace arquivado continua listado na aba de gerenciamento
(§27), sob um filtro "Mostrar arquivados".

Não se pode arquivar o Workspace ativo — a troca vem antes.

## 30.2 Excluir

Exclusão é destrutiva e irreversível.

A exclusão **não** remove Packs globalmente instalados, nem toca nos arquivos que vivem fora
do harness: a pasta-raiz de cada projeto é do usuário, não do Workspace. O que a exclusão
remove são os **registros** do harness e os arquivos que o próprio harness criou.

O diálogo de confirmação deve declarar, com números concretos, antes de qualquer escrita:

```text
Excluir "Cyber Investigation"?

Serão removidos:
  12 projetos
  87 conversas
  4 rotinas e seus históricos de execução
  registros de auditoria deste workspace

NÃO serão removidos:
  as pastas dos projetos no disco
  os Packs instalados na máquina

Esta ação não pode ser desfeita.
```

Arquivar deve ser oferecido como alternativa no próprio diálogo.

---

# 31. Compatibilidade de API

A versão 1.0 propunha caminhos no estilo REST:

```text
/workspaces/{workspace_id}/projects
/workspaces/{workspace_id}/conversations
```

**Isso não se aplica ao harness.** Não há API HTTP interna: o renderer fala com o main por um
bridge IPC genérico (`invoke(method, args)`), e o contrato é a interface `PleiadesClient` —
hoje com cerca de noventa métodos. Reescrever essa superfície para carregar `workspace_id` em
cada assinatura seria a mudança mais cara do documento inteiro, e entregaria exatamente a
mesma garantia que a alternativa abaixo.

**Decisão: o Workspace ativo é estado ambiente do processo main.**

```text
setActiveWorkspace(workspace_id)   ← única operação nova no contrato
listProjects()                     ← já retorna filtrado
listSessions()                     ← já retorna filtrado
listPersonas()                     ← já retorna filtrado
…
```

Consequências:

- a superfície do `PleiadesClient` não muda, exceto pelas operações de Workspace (§32);
- o bridge IPC não muda — ele já é genérico por método;
- nenhum chamador existente quebra;
- o filtro fica num lugar só, que é exatamente onde o §34 exige que ele esteja.

Chamadas feitas antes de qualquer `setActiveWorkspace` resolvem para o `Default`.

**Operações novas no contrato:**

```text
listWorkspaces()
getActiveWorkspace()
setActiveWorkspace(id)
createWorkspace(input)
updateWorkspace(id, patch)
archiveWorkspace(id, archived)
deleteWorkspace(id)
inspectWorkspaceDeletion(id)   → contagens para o diálogo do §30.2
```

`inspectWorkspaceDeletion` segue a disciplina já adotada em mover projeto e importar pacote:
nada é gravado antes de o usuário ver o que vai acontecer.

---

# 32. Requisitos funcionais principais

## WF-01

Toda instalação possui `Default`.

## WF-02

`Default` não pode ser excluído.

## WF-03

Instalações antigas são migradas integralmente para `Default`.

## WF-04

Workspaces possuem Projects e Conversations independentes.

## WF-05

Packs podem ser ativados em múltiplos Workspaces.

## WF-06

~~Ativar um Pack não duplica necessariamente seus arquivos físicos.~~

> **Revogado em 2026-08-08.** A F19 §7.1 escolheu o desenho oposto: skills e ferramentas são
> instaladas **fisicamente por Workspace**. O motivo é que o usuário declarou aceitar
> divergência de versão entre ambientes, e era justamente a exigência contrária que obrigava
> ao registry versionado com namespaces (§5.1 + §12) — a parte mais cara deste documento.
> Com a separação física, duas versões são duas pastas.
>
> O que WF-06 protegia continua valendo em outra forma: um Pack **baixado** uma vez pode ser
> copiado entre Workspaces sem novo download (F19 §7.5).

## WF-07

Desativar um Pack remove suas capabilities do contexto agêntico.

## WF-08

Tool não autorizada pelo Workspace não pode ser executada diretamente pela API.

## WF-09

Packs declaram permissões e dependências.

## WF-10

Secrets não são exportados em Packs.

## WF-11

Execuções registram Workspace e versões das capabilities utilizadas.

## WF-12

Busca, RAG e memória respeitam Workspace isolation.

---

# 33. Critérios de aceitação da migração

Após atualizar uma instalação anterior:

1. Existe exatamente um Workspace inicial chamado `Default`.
2. Todos os Projects anteriores permanecem disponíveis.
3. Todas as Conversations anteriores permanecem disponíveis.
4. Todos os Assistants permanecem disponíveis.
5. Todos os Prompts permanecem disponíveis.
6. Todas as Skills permanecem disponíveis.
7. Todas as Tools permanecem disponíveis.
8. Todos os arquivos permanecem disponíveis.
9. Nenhuma credencial precisa ser digitada novamente, salvo incompatibilidade técnica inevitável.
10. O comportamento dentro de `Default` é equivalente ao comportamento anterior à atualização.

---

# 34. Critérios de aceitação de isolamento

Criados:

```text
Workspace A
Workspace B
```

um agente executando em A:

- não recupera conversas de B;
- não recupera arquivos de B;
- não recupera memória de B;
- não enxerga Tools exclusivas de B;
- não enxerga Skills exclusivas de B;
- não acessa Secrets exclusivos de B;
- não escreve artefatos em B.

## 34.1 Onde o isolamento é aplicado

**O filtro por Workspace é aplicado no store, não na UI.**

Hoje o renderer carrega listas completas em memória (`projects`, `sessions`, `personas`,
`templates`, `skills`, `tools`) e filtra na exibição. Se o isolamento fosse implementado
nessa camada, ele seria puramente cosmético.

O renderer **não é o único consumidor do store**. O caminho que alimenta o agente não passa
por ele: ao montar um turno, o backend do main consulta o store diretamente para resolver
skills e ferramentas habilitadas, materializa esse conjunto num registro por sessão e só
então spawna o Pi. A extensão que o Pi carrega lê aquele registro já pronto — ela nunca vê o
store, e por isso não tem como reintroduzir o filtro que faltou antes.

A consequência é que **a resolução do que o agente enxerga acontece no main, antes de
qualquer coisa que a UI faça**. Um filtro só no renderer deixaria a tela correta e o agente
com acesso ao Workspace inteiro — invisível em teste manual e contrário à garantia que o
usuário leu na tela.

Regra: **`JsonStore`/`ProjectStore` nunca retornam registro de outro Workspace que não o
ativo.** O renderer recebe dados já isolados e não tem como pedir o contrário.

## 34.2 Testes que fecham o critério

O §34 só é verificável com testes que exercitem a camada do store, não a UI:

```text
1. Criar A e B, com projeto e conversa em cada.
2. Ativar A.
3. listProjects / listSessions / listPersonas / listPromptTemplates
   / listRoutines / listBatchRuns / listAuditEvents
   → nenhum registro de B.
4. Chamar a extensão de ferramentas do agente em A
   → nenhum recurso de B alcançável.
5. Buscar por termo que só existe em B
   → zero resultados.
6. Tentar executar, pela API, uma Tool habilitada apenas em B
   → recusa (WF-08).
```

---

# 35. Resultado arquitetural

Com essa evolução:

```text
Pleiades-Harness
       │
       ├── Pack ecosystem
       │
       ├── Workspace isolation
       │
       ├── Project context
       │
       └── Agent runtime
```

O Harness deixa de ser apenas um ambiente com uma coleção global de Skills e Tools e passa a suportar **ambientes agênticos especializados, composáveis e isolados**.

---

# 36. Faseamento

Este documento reúne trabalhos com uma ordem de grandeza de diferença entre si. Implementá-lo
como um bloco único significaria adiar o isolamento por Workspace — que é barato e resolve uma
necessidade concreta — até que o ecossistema de Packs esteja pronto.

> **Refaseado em 2026-08-08.** A versão anterior deixava skills e ferramentas por Workspace
> para a Fase 2. Com a decisão do §17.2 (separação física), aquilo ficou mais barato que a
> alternativa e foi absorvido pela Fase 1 — que é onde o interesse principal do usuário sempre
> esteve. A especificação de implementação é [`feature-f19-workspaces.md`](feature-f19-workspaces.md).

| Fase | Escopo | Depende de |
|---|---|---|
| **0 — Nomenclatura** ✅ | §1.1: renomear `Project.workspace_id` → `sandbox_id`, `ApprovalScope: 'workspace'` → `'project'` | — |
| **1 — Workspace** | §3, §4, §16, §17.1, **§17.2**, §19.1, §22, §26 (entidades), §29, §30, §31, §34 | Fase 0 |
| **2 — Conhecimento de Workspace** | wiki de nível Workspace (F19 §13.5), §13, §28 (abas) | Fase 1 |
| **3 — Pack v2** | §6, §7, §8, §9, §10, §11, §12, §14, §15 | Fase 1 |
| **4 — Governança e runtime** | §20, §21, §24, §25 | Fase 3 |

A Fase 0 foi concluída em 2026-08-08. `§5.1` saiu da Fase 3: com a separação física, versões
divergentes não dependem de caminho de instalação versionado.

## 36.1 Fase 1 — o que ela entrega sozinha

A Fase 1 entrega o isolamento sobre **tudo que já existe**: projetos, conversas, personas,
prompts, rotinas, execuções em lote, auditoria **e o conjunto de skills e ferramentas** —
cada Workspace com as suas, em versões que podem divergir. Mais criação, troca, arquivamento
e exclusão pela interface.

Ela **não** inclui Pack v2 (o formato de distribuição) nem a wiki de nível Workspace. A
segunda é a limitação sentida: bases de conhecimento continuam por projeto, e uma base que
sirva a todo o Workspace precisa ser registrada projeto a projeto. Está declarada na
F19 §13.5.

Os critérios do §33 (migração) e do §34 (isolamento) são ambos atingíveis já na Fase 1.

## 36.2 Por que Pack v2 não bloqueia Workspace

Um Workspace é útil sem Packs — ele isola projetos, conversas e recursos locais, que é o
grosso do estado do harness. Um Pack, por outro lado, precisa de um Workspace para ser
habilitado em algo.

A dependência é de mão única. Inverter a ordem custaria toda a Fase 3 antes de qualquer
entrega ao usuário.

## 36.3 Documento separado

As §§5.1, 6–12, 14 e 15 devem migrar para um documento próprio — *Pleiades-Harness —
Especificação de Packs v2* — deixando aqui apenas a interface entre os dois conceitos
(habilitação por Workspace, resolução de conflito e composição). São ciclos de vida
diferentes, com decisões e riscos que não se conversam.

Enquanto a separação não acontece, o §36 é a leitura de ordem correta deste documento.
