# Pleiades-Harness — Especificação de Workspaces e Packs

**Status:** Proposta de arquitetura  
**Versão:** 1.0  
**Objetivo:** introduzir isolamento por Workspace e evoluir o mecanismo atual de Pacotes para um sistema de composição, distribuição e governança de capacidades.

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
- credenciais disponíveis;
- projetos;
- arquivos;
- conversas;
- memórias;
- artefatos;
- contexto recuperável pelo agente.

Um agente executando dentro de um Workspace não deve enxergar recursos ou dados pertencentes a outro Workspace.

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
8. Preservar credenciais existentes, criando bindings para o `Default` quando necessário.
9. Manter compatibilidade temporária com APIs que não forneçam `workspace_id`.
10. Tornar `workspace_id` obrigatório internamente após a migração.

Após a atualização, o usuário deve encontrar no Workspace `Default` exatamente aquilo que possuía antes.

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

Um Pack é instalado uma única vez na máquina.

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

---

# 6. Pack v2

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

Workspaces podem manter versões diferentes quando necessário.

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
  workspace_id
  project_id?
```

Uma conversa não deve ganhar acesso a outro Workspace caso o usuário troque de Workspace durante sua execução.

---

# 20. Runtime Workspace Snapshot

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

---

# 29. Criação de Workspace

Fluxo:

```text
New Workspace

Name:
Cyber Investigation

Start with:
○ Empty
○ Default
● Select Packs
○ Duplicate Workspace

Packs:
☑ Core
☑ Cyber
☑ OSINT

[Create]
```

Duplicar Workspace deve copiar configuração, mas não necessariamente Projects e Conversations.

---

# 30. Exclusão

`Default`:

```text
delete = prohibited
```

Outros Workspaces:

```text
Archive
Delete
```

A exclusão não remove Packs globalmente instalados.

O usuário deve ser informado sobre Projects, Files e Artifacts que serão removidos ou arquivados.

---

# 31. Compatibilidade de API

Endpoints internos devem evoluir para:

```text
/workspaces/{workspace_id}/projects
/workspaces/{workspace_id}/conversations
/workspaces/{workspace_id}/tools
/workspaces/{workspace_id}/skills
```

APIs antigas sem `workspace_id` podem temporariamente resolver:

```text
workspace_id = default
```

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

Ativar um Pack não duplica necessariamente seus arquivos físicos.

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
