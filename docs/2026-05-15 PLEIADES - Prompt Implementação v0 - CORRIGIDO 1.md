---
up:
  - "[[2026_PLEIADES]]"
---
# Tarefa

Crie um repositório funcional chamado `pleiades-v0`.

Objetivo:
Construir um protótipo funcional da plataforma PLEIADES para governança distribuída de inferência institucional usando LLMs executados em workstations distribuídas.

O sistema deve possuir:

- API central;
- orquestração distribuída;
- fila interna de tarefas;
- registro de nós;
- observabilidade;
- execução remota via Ollama local;
- servidor unificado na v0.1;
- Node headless na v0.1;
- dashboard para demonstração na v0.2;
- aplicativo desktop para o PLEIADES Node na v0.2;
- Prompt Console básico no aplicativo desktop do Node na v0.2;
- Application API Key automática para o Prompt Console local do Node;
- whitelist local de modelos compartilhados no Node;
- whitelist central de modelos autorizados no Orquestrador/API;
- salvaguardas de sigilo;
- validação de segurança do Ollama local;
- execução remota com isolamento lógico por usuário/sistema/aplicação;
- cadastro de aplicações usuárias;
- gestão de API Keys por aplicação;
- auditoria básica por aplicação;
- rate limiting simples por aplicação;
- configuração de limites por modelo;
- transporte de jobs por push HTTP na v0.1;
- abstração de runtime local;
- testes automatizados;
- CLI administrativa mínima;
- arquitetura extensível para futuros harnesses e automações;
- campos estruturais para prompt, resposta e payloads, com conteúdo `REDACTED` por padrão.

Prioridade absoluta:
simplicidade, clareza, sigilo por padrão, governança central de modelos, possibilidade controlada de depuração e demo funcional rápida.

---

# Faseamento da v0

> Nova seção (revisão 2026-05-15)

A v0 deve ser implementada de forma incremental. A IA implementadora deve gerar o repositório respeitando a ordem das fases e marcando claramente o que pertence a cada fase.

## v0.1 — Backbone

Meta:
demo para infraestrutura.

Escopo:

- PLEIADES Server unificado;
- API + Orchestrator + Registry num único processo;
- PLEIADES Node como serviço headless;
- sem GUI desktop ainda;
- Application API Keys com hash, prefixo e revogação;
- Admin API Key e Node Token separados;
- dual whitelist:
  - whitelist local do Node;
  - whitelist central do servidor;
- REDACTED em três dimensões:
  - store;
  - log;
  - display;
- validação de segurança do Ollama:
  - loopback;
  - psutil;
  - `trust_env=False`;
- auditoria por aplicação;
- rate limiting in-memory;
- limites por modelo:
  - `max_input_chars`;
  - `max_output_chars`;
  - `context_window_hint`;
  - `default_timeout_seconds`;
- dispatch push HTTP do servidor para o Node;
- `JobTransport` com `HttpPushTransport` funcional;
- `PullQueueTransport` como stub documentado para v1;
- interface `LocalRuntime`;
- `OllamaRuntime` como implementação inicial;
- banco SQLite em `data/pleiades.db`;
- bootstrap automático do banco;
- testes automatizados pytest cobrindo:
  - sanitizer;
  - hash;
  - auth;
  - whitelist;
  - dispatch;
  - runtime;
  - rate limit;
  - Ollama security;
- CLI mínima para administração:
  - cadastrar aplicação;
  - gerar API Key;
  - aprovar modelo.

## v0.2 — Camada visual

Escopo:

- PLEIADES Observatory em Streamlit com todas as abas;
- PLEIADES Node Desktop App com NiceGUI;
- telas de:
  - status;
  - modelos;
  - segurança;
  - privacidade;
  - jobs;
- Prompt Console no Node Desktop App;
- Application API Key automática do Prompt Console;
- dashboard de aplicações e API Keys;
- dashboard de governança de modelos;
- dashboard de uso por aplicação.

## v0.3 — Endurecimento

Escopo:

- modo piloto/debug controlado;
- scripts de demonstração;
- roteiro `README_DEMO.md` completo;
- política de retenção;
- TTL de payloads;
- documentação `SECURITY.md` final;
- demonstração final consolidada.

## v0.4 — Harness inicial

Escopo ainda a detalhar:

- implementação de harness em nodos clientes para uso similar a Claude Code ou OpenAI Codex;
- provavelmente baseada em pi-mono;
- suporte nativo a skills locais;
- suporte a skills centralizadas disponibilizadas pelo servidor.

Não definir critérios detalhados de v0.4 nesta versão.

---

# Conceito arquitetural

O projeto NÃO é uma engine de inferência.

O projeto é uma plataforma de:

- governança;
- orquestração;
- observabilidade;
- execução distribuída institucional;
- proteção de dados sensíveis;
- controle local de compartilhamento de modelos;
- controle central de modelos autorizados;
- validação mínima de segurança do runtime local;
- autenticação e autorização de aplicações usuárias;
- auditoria operacional por aplicação;
- depuração controlada por variáveis explícitas;
- base para futuros harnesses técnicos locais.

O runtime local, inicialmente Ollama, é apenas um backend de inferência.

---

# Componentes oficiais do sistema

> Revisado em 2026-05-15: unificação de API, Orchestrator e Registry no PLEIADES Server.

## Plano central

Na v0.1, API, Orchestrator e Registry devem rodar em um único processo:

```text
PLEIADES Server
    ├── API
    ├── Orchestrator
    ├── Registry
    ├── Scheduler
    ├── Dispatcher
    └── SQLite Registry DB
```

O nome lógico dos componentes pode permanecer na documentação, mas a implementação v0.1 deve usar um único processo de servidor.

## Nós distribuídos

```text
PLEIADES Node Headless Service        # v0.1
PLEIADES Node Desktop App             # v0.2
    ├── Node Runtime Role
    │   └── usa PLEIADES_NODE_TOKEN
    │       ├── register
    │       ├── heartbeat
    │       ├── report models
    │       └── execute jobs
    │
    ├── Local Prompt Console Role      # v0.2
    │   └── usa Application API Key própria
    │       ├── /models
    │       ├── /chat
    │       ├── /v1/chat/completions
    │       └── /jobs
    │
    └── Ollama local validado em loopback
```

## Aplicações usuárias

```text
Aplicações internas / scripts / sistemas institucionais
    └── Application API Key
        └── PLEIADES API
```

---

# Arquitetura lógica

> Revisado em 2026-05-15: servidor unificado e dispatch push HTTP.

```text
[Aplicações usuárias / Sistemas internos / Dashboard / Node Prompt Console]
                |
                | Authorization: Bearer <Application API Key>
                v
         [PLEIADES Server]
                |
                | API + Orchestrator + Registry
                | filtra por whitelist central de modelos
                | cria job e despacha
                v
       [HttpPushTransport]
                |
                | POST /local/execute
                | Authorization: Bearer <local_api_shared_secret>
                v
        [PLEIADES Node]
                |
                | LocalRuntime
                v
        [Ollama local]
        127.0.0.1 only
```

---

# Objetivos do protótipo

O protótipo deve demonstrar:

- descoberta automática de nós;
- catálogo de modelos detectados;
- whitelist local de modelos por Node;
- whitelist central de modelos no Orquestrador/API;
- exposição via API apenas de modelos aprovados no Orquestrador e suportados por pelo menos um Node ativo;
- cadastro de aplicações usuárias;
- geração de API Keys por aplicação;
- criação automática de Application API Key para o Prompt Console do Node durante registro;
- revogação de API Keys;
- autenticação de requests por Application API Key;
- separação estrita entre Node Token e Application API Key;
- vínculo de jobs a aplicações;
- rate limiting simples por aplicação;
- limites por modelo;
- envio de prompts pelo dashboard;
- envio de prompts pelo Prompt Console do Node;
- upload de arquivos;
- execução remota distribuída;
- fila interna de tarefas;
- dispatch push HTTP;
- observabilidade básica;
- API centralizada;
- proteção contra vazamento de prompts por padrão;
- colunas de prompt/resposta/payload com conteúdo `REDACTED` por padrão;
- logs estruturados com campos redigidos por padrão;
- possibilidade explícita de armazenar/logar/exibir conteúdo em modo piloto/debug;
- validação de segurança local do Ollama;
- bloqueio de Ollama exposto fora do loopback;
- interface desktop simples para o Node na v0.2.

---

# Tecnologias obrigatórias

## Backend

- Python 3.11+
- FastAPI
- httpx
- pydantic
- SQLAlchemy
- structlog
- typer

## Queue interna

- Redis
- RQ

## Banco de dados

- SQLite
- SQLAlchemy

## Dashboard servidor

- Streamlit
- pandas

## Desktop app do Node

- NiceGUI
- FastAPI
- pywebview opcional

## Arquivos

- pypdf
- python-docx

## Runtime local

- Ollama

## Infraestrutura

- Docker Compose

## Segurança local

- psutil

## Segurança de API Keys

Preferir:

```text
HMAC-SHA256(api_key, PLEIADES_SERVER_SECRET)
```

Alternativas aceitáveis:

```text
bcrypt
argon2
```

## Testes

- pytest
- pytest-asyncio
- fakeredis
- httpx

---

# Decisões arquiteturais importantes

> Revisado em 2026-05-15: servidor unificado, Node headless na v0.1 e Desktop App na v0.2.

## NÃO usar

- RabbitMQ;
- PostgreSQL;
- Kubernetes;
- Tensor parallelism;
- Apache Airflow;
- LocalAI como núcleo arquitetural;
- Balanceamento sofisticado;
- PLEIADES Local Gateway obrigatório na v0;
- IAM corporativo complexo na v0;
- múltiplos serviços separados para API, Orchestrator e Registry na v0.1;
- GUI desktop obrigatória na v0.1;
- Alembic na v0.1;
- streaming SSE na v0.

## O objetivo é

- simplicidade;
- poucas dependências;
- execução rápida;
- fácil demonstração;
- arquitetura limpa;
- sigilo por padrão;
- depuração controlada;
- autenticação simples, mas estruturada;
- governança central simples de modelos;
- separação clara entre papéis operacionais e papéis consumidores;
- fronteiras de processo claras;
- validações de segurança simples e compreensíveis.

---

# Regra fundamental de credenciais

O PLEIADES deve separar rigidamente credenciais operacionais de credenciais consumidoras.

```text
PLEIADES_NODE_TOKEN nunca autoriza inferência como cliente consumidor.
```

O Node Token serve para o papel operacional do Node.

Application API Keys servem para consumo da API de inferência.

Mesmo quando o consumidor é o Prompt Console dentro do aplicativo desktop do Node, ele deve usar uma Application API Key própria.

---

# Decisão sobre PLEIADES Local Gateway

Na v0, não implementar PLEIADES Local Gateway obrigatório.

Justificativa:

- reduz complexidade;
- facilita demonstração;
- evita mais um processo local;
- mantém arquitetura compreensível;
- segurança mínima aceitável pode ser obtida com validação local do Ollama;
- deixa clara a separação entre v0 demonstrável e futuras versões corporativas endurecidas.

A arquitetura deve deixar espaço para introduzir um Local Gateway em versões futuras.

Roadmap:

```text
v0: Node fala diretamente com Ollama validado em loopback.
v1: Local Gateway opcional para ambientes mais restritos.
v2: Local Gateway recomendado para modo corporativo/sigiloso.
```

---

# Estrutura esperada

> Revisado em 2026-05-15: `pleiades-api`, `pleiades-orchestrator` e `pleiades-registry` foram fundidos em `pleiades-server`.

```text
pleiades-v0/
├── docker-compose.yml
├── .env.example
├── .env.pilot.example
├── README.md
├── ROADMAP.md
├── README_DEMO.md
├── SECURITY.md
├── pleiades-server/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── schemas.py
│   │   ├── auth.py
│   │   ├── security.py
│   │   ├── applications.py
│   │   ├── api_keys.py
│   │   ├── node_console.py
│   │   ├── permissions.py
│   │   ├── rate_limit.py
│   │   ├── model_governance.py
│   │   ├── sanitizer.py
│   │   ├── logging_config.py
│   │   ├── database.py
│   │   ├── models_orm.py
│   │   ├── orchestrator/
│   │   │   ├── scheduler.py
│   │   │   ├── dispatcher.py
│   │   │   ├── node_selector.py
│   │   │   ├── model_filter.py
│   │   │   ├── jobs.py
│   │   │   └── transport/
│   │   │       ├── base.py
│   │   │       ├── http_push.py
│   │   │       └── pull_queue.py
│   │   ├── api/
│   │   │   ├── public.py
│   │   │   ├── node.py
│   │   │   └── admin.py
│   │   └── cli.py
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── Dockerfile
├── pleiades-node/
│   ├── app/
│   │   ├── main.py
│   │   ├── headless.py
│   │   ├── desktop_ui.py
│   │   ├── local_api.py
│   │   ├── prompt_console.py
│   │   ├── runtime/
│   │   │   ├── base.py
│   │   │   └── ollama.py
│   │   ├── ollama_security.py
│   │   ├── hardware.py
│   │   ├── sharing_policy.py
│   │   ├── server_model_policy.py
│   │   ├── heartbeat.py
│   │   ├── executor.py
│   │   ├── sanitizer.py
│   │   ├── logging_config.py
│   │   └── config.py
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── Dockerfile
├── pleiades-observatory/
│   ├── app.py
│   ├── file_extractors.py
│   ├── requirements.txt
│   └── Dockerfile
├── data/
│   └── .gitkeep
├── tests/
│   ├── server/
│   ├── node/
│   └── integration/
└── scripts/
    ├── start-server.sh
    ├── start-node.sh
    ├── stop.sh
    ├── test.sh
    ├── test-health.sh
    ├── test-models.sh
    ├── test-model-governance.sh
    ├── test-chat.sh
    ├── test-node-console.sh
    ├── test-ollama-security.sh
    ├── test-redaction.sh
    └── test-api-keys.sh
```

Regras:

- `pleiades-queue/` deixa de existir como pasta separada;
- RQ vira dependência do `pleiades-server/`;
- `pleiades-registry/database.db` deixa de existir;
- o banco vive em `data/pleiades.db`;
- `data/pleiades.db` deve ser montado via volume Docker;
- nunca fazer commit do `.db` no git;
- `data/.gitkeep` deve existir apenas para preservar a pasta.

---

# Inicialização do banco

> Nova seção (revisão 2026-05-15)

Na primeira execução do servidor, se `data/pleiades.db` não existir:

1. criar banco SQLite;
2. executar `SQLAlchemy Base.metadata.create_all()`;
3. popular dados iniciais conforme variáveis de ambiente:
   - aplicação demo;
   - API Key demo;
   - whitelist central demo.

Variável:

```text
PLEIADES_DB_PATH=/data/pleiades.db
```

Regras:

- não usar Alembic na v0;
- documentar que migrações ficam para versão futura;
- na v0, mudanças de schema implicam recriação do banco;
- renomear o arquivo `.db` antigo é suficiente para preservar histórico de testes;
- o servidor deve falhar de forma clara se não conseguir criar ou abrir o banco;
- o path default em desenvolvimento local pode ser `./data/pleiades.db`.

---

# ROADMAP.md

> Nova seção (revisão 2026-05-15)

Criar arquivo `ROADMAP.md`.

Conteúdo mínimo:

```text
# PLEIADES Roadmap

## v0.1 — Backbone
- Servidor unificado.
- Node headless.
- Credenciais separadas.
- Dual whitelist.
- REDACTED.
- Dispatch push HTTP.
- LocalRuntime.
- OllamaRuntime.
- SQLite bootstrap.
- Testes automatizados.
- CLI administrativa.

## v0.2 — Camada visual
- Observatory.
- Node Desktop App.
- Prompt Console.
- Dashboard de aplicações.
- Dashboard de governança de modelos.

## v0.3 — Endurecimento
- Modo piloto/debug controlado.
- Scripts de demonstração.
- README_DEMO completo.
- TTL e retenção.
- SECURITY.md final.

## v0.4 — Harness inicial
- Harness técnico ainda a detalhar.
- Possível base em pi-mono.
- Skills locais.
- Skills centralizadas.

## Visão de longo prazo (pós-v0)

Itens a desenvolver após a v0, sem ordem fixa:

- chatbot local;
- skills locais e centralizadas;
- workflows periciais;
- integração com arquivos;
- automações;
- suporte a MCP;
- adapters adicionais de runtime (llama.cpp, vLLM, LM Studio Server);
- plugins;
- políticas de governança avançadas;
- observabilidade avançada;
- criptografia ponta a ponta de payloads sensíveis;
- cofre de segredos;
- autenticação institucional;
- autorização por papéis;
- PLEIADES Local Gateway opcional;
- comunicação local via named pipe ou Unix domain socket;
- mTLS entre componentes;
- assinatura de jobs;
- hardening corporativo;
- rotação de API Keys;
- quotas por aplicação;
- billing interno por centro de custo;
- trilhas de auditoria imutáveis;
- perfis de modelos por aplicação;
- autorização de modelos por aplicação;
- versionamento de políticas de modelos;
- evolução do Prompt Console para harness técnico com skills e workflows;
- keychain/Credential Manager/Secret Service para segredos locais;
- `PullQueueTransport` funcional para WAN/NAT;
- migrações de banco via Alembic.
```

Na v0, implementar apenas a base estrutural descrita nas fases v0.1, v0.2 e v0.3.

---

# Governança de modelos

O PLEIADES deve ter dois níveis de whitelist de modelos:

```text
1. Whitelist local do Node
2. Whitelist central do Orquestrador/API
```

## 1. Whitelist local do Node

Controla quais modelos existentes no Ollama local o dono da workstation aceita compartilhar com o PLEIADES.

Exemplo:

```text
Node A possui no Ollama:
- qwen2.5:14b
- llama3.1:8b
- mistral:7b
- modelo-experimental:latest

Node A compartilha apenas:
- qwen2.5:14b
- llama3.1:8b
```

## 2. Whitelist central do Orquestrador/API

Controla quais modelos a plataforma PLEIADES autoriza expor para aplicações usuárias.

Exemplo:

```text
Modelos reportados pelos Nodes:
- qwen2.5:14b
- llama3.1:8b
- mistral:7b
- modelo-experimental:latest

Whitelist central:
- qwen2.5:14b
- llama3.1:8b

Modelos disponíveis pela API:
- qwen2.5:14b
- llama3.1:8b
```

## Regra final de disponibilidade

Um modelo só fica disponível para inferência pela API se cumprir todas as condições:

```text
1. está na whitelist central do Orquestrador/API;
2. está na whitelist local de pelo menos um Node;
3. existe de fato no Ollama local desse Node;
4. o Node está active;
5. o Node está seguro;
6. o Node está com heartbeat recente.
```

Formalmente:

```text
available_models =
    central_model_whitelist
    ∩ node_shared_models
    ∩ models_on_active_safe_nodes
```

---

# Whitelist central de modelos

> Revisado em 2026-05-15: inclusão de limites por modelo.

Criar tabela `central_model_whitelist`.

Campos:

```text
model_id
model_name
display_name
description
provider_hint
family
size_hint
status
is_enabled
max_input_chars
max_output_chars
context_window_hint
default_timeout_seconds
created_at
updated_at
created_by
notes
```

Defaults:

```text
max_input_chars=24000
max_output_chars=4000
context_window_hint=8192
default_timeout_seconds=120
```

Exemplo:

```json
{
  "model_id": "model-001",
  "model_name": "qwen2.5:14b",
  "display_name": "Qwen 2.5 14B",
  "description": "Modelo geral autorizado para testes institucionais.",
  "provider_hint": "ollama",
  "family": "qwen",
  "size_hint": "14b",
  "status": "approved",
  "is_enabled": true,
  "max_input_chars": 24000,
  "max_output_chars": 4000,
  "context_window_hint": 8192,
  "default_timeout_seconds": 120,
  "notes": "Modelo recomendado para piloto."
}
```

## Status possíveis

```text
approved
disabled
deprecated
testing
blocked
```

Regras:

- apenas modelos `approved` ou `testing` e `is_enabled=true` podem ser expostos;
- modelos `disabled`, `deprecated` ou `blocked` não devem ser retornados por `/models`;
- o orquestrador não deve aceitar jobs para modelos não autorizados;
- o dashboard administrativo deve permitir ativar/desativar modelos;
- modelos detectados nos Nodes mas não aprovados devem aparecer como “detectados, mas não autorizados”;
- a API deve rejeitar jobs cujo prompt ultrapasse `max_input_chars` do modelo solicitado com erro `input_too_long`;
- o servidor deve limitar `max_tokens` ou truncar soft conforme `max_output_chars`;
- o timeout efetivo da chamada é `min(default_timeout_seconds, X-Pleiades-Timeout-Seconds)` quando o header for enviado;
- esses campos são editáveis via `PATCH /admin/models/whitelist/{model_id}`;
- `max_payload_size_mb` da aplicação continua existindo e age como limite superior adicional, especialmente para upload de arquivos.

---

# Fluxo de descoberta e aprovação de modelos

1. Node detecta modelos locais no Ollama.
2. Node aplica whitelist local.
3. Node envia apenas modelos localmente compartilhados no heartbeat.
4. Registry registra modelos reportados pelos Nodes.
5. Orquestrador cruza modelos reportados com whitelist central.
6. API expõe apenas modelos autorizados centralmente e suportados por Node active/seguro.
7. Dashboard mostra:
   - modelos detectados;
   - modelos compartilhados pelos Nodes;
   - modelos aprovados centralmente;
   - modelos disponíveis para inferência;
   - modelos bloqueados/desabilitados.

---

# Regras de exposição de modelos pela API

Endpoint:

```text
GET /models
```

Deve retornar apenas modelos disponíveis para inferência.

Ou seja:

```text
central_whitelist.is_enabled=true
central_whitelist.status in ["approved", "testing"]
modelo compartilhado por pelo menos um Node
Node active
Node seguro
heartbeat recente
```

Não retornar por padrão:

- modelos locais não compartilhados pelo Node;
- modelos compartilhados pelo Node mas não aprovados centralmente;
- modelos aprovados centralmente mas sem Node active;
- modelos em Node inseguro;
- modelos em Node stale;
- modelos em Node inactive;
- modelos bloqueados;
- modelos deprecated;
- modelos disabled.

---

# Endpoints administrativos de modelos

Adicionar endpoints administrativos:

```text
GET    /admin/models/detected
GET    /admin/models/whitelist
POST   /admin/models/whitelist
PATCH  /admin/models/whitelist/{model_id}
DELETE /admin/models/whitelist/{model_id}
GET    /admin/models/available
```

## `/admin/models/detected`

Lista modelos reportados pelos Nodes.

Campos:

```text
model_name
nodes_count
active_safe_nodes_count
first_seen_at
last_seen_at
locally_shared
centrally_approved
available_for_inference
```

## `/admin/models/whitelist`

Lista modelos autorizados centralmente.

## `POST /admin/models/whitelist`

Adiciona modelo à whitelist central.

Payload:

```json
{
  "model_name": "qwen2.5:14b",
  "display_name": "Qwen 2.5 14B",
  "description": "Modelo geral para piloto.",
  "status": "approved",
  "is_enabled": true,
  "max_input_chars": 24000,
  "max_output_chars": 4000,
  "context_window_hint": 8192,
  "default_timeout_seconds": 120
}
```

## `PATCH /admin/models/whitelist/{model_id}`

Permite alterar:

```text
display_name
description
status
is_enabled
max_input_chars
max_output_chars
context_window_hint
default_timeout_seconds
notes
```

## `DELETE /admin/models/whitelist/{model_id}`

Remove ou desabilita modelo da whitelist central.

Para v0, pode implementar como soft delete:

```text
is_enabled=false
status=disabled
```

---

# Dashboard de governança de modelos

O PLEIADES Observatory deve ter aba:

```text
Model Governance
```

Funcionalidades:

- listar modelos detectados nos Nodes;
- listar modelos compartilhados localmente pelos Nodes;
- listar whitelist central;
- aprovar modelo detectado;
- bloquear/desabilitar modelo;
- editar display name e descrição;
- editar limites por modelo;
- mostrar quantidade de Nodes que suportam cada modelo;
- mostrar quantidade de Nodes active e seguros para cada modelo;
- mostrar se modelo está disponível para inferência;
- mostrar alerta para modelo compartilhado por Node mas não aprovado centralmente;
- mostrar alerta para modelo aprovado centralmente mas sem Node active.

Estados sugeridos:

```text
Available:
aprovado centralmente + suportado por Node active/seguro

Pending approval:
compartilhado por Node, mas não aprovado centralmente

Unavailable:
aprovado centralmente, mas sem Node active/seguro

Blocked:
bloqueado centralmente

Local only:
detectado no Node, mas não compartilhado localmente
```

---

# Integração do Node com whitelist central

O Node Desktop App deve mostrar a lista de modelos permitidos pelo servidor como referência.

Na tela de modelos locais, mostrar três colunas conceituais:

```text
Modelo local
Compartilhado por este Node
Permitido pelo servidor
```

Exemplo:

```text
qwen2.5:14b              compartilhado=true    permitido_servidor=true
llama3.1:8b              compartilhado=true    permitido_servidor=true
mistral:7b               compartilhado=true    permitido_servidor=false
modelo-experimental      compartilhado=false   permitido_servidor=false
```

Regras:

- Node continua decidindo sua whitelist local;
- servidor continua decidindo whitelist central;
- Node deve conseguir baixar/consultar a whitelist central para referência;
- Node deve informar ao usuário local que modelo compartilhado localmente mas não aprovado centralmente não será usado;
- Node não deve forçar automaticamente compartilhamento local só porque o modelo está aprovado no servidor;
- Node não deve executar jobs de modelo não compartilhado localmente;
- Node não deve executar jobs de modelo não aprovado centralmente.

Mensagem sugerida no Node:

```text
Este modelo está disponível localmente, mas ainda não está aprovado pelo servidor PLEIADES. Ele não será usado para inferência remota.
```

Outra mensagem:

```text
Este modelo é permitido pelo servidor, mas não está compartilhado neste Node.
```

---

# Requisitos de sigilo, depuração e segurança

## Princípios

Implementar desde a v0:

- minimização de dados;
- conteúdo sensível redigido por padrão;
- colunas estruturais sempre existentes para prompt, resposta e payloads;
- armazenamento de conteúdo sensível somente quando explicitamente habilitado;
- logging de conteúdo sensível somente quando explicitamente habilitado;
- exibição de conteúdo sensível no dashboard somente quando explicitamente habilitada;
- logs sem conteúdo sensível por padrão;
- isolamento lógico por aplicação, usuário e sistema;
- retenção curta;
- mascaramento de dados em erros;
- autenticação simples por token/chave;
- separação entre credenciais administrativas, credenciais de nodos e credenciais de aplicações;
- validação do runtime Ollama local antes da execução;
- bloqueio de configurações óbvias inseguras;
- compartilhamento explícito de modelos por whitelist local;
- exposição de modelos por whitelist central.

---

# Tipos de credenciais

Separar três tipos de credenciais:

```text
PLEIADES_ADMIN_API_KEY
PLEIADES_NODE_TOKEN
Application API Keys
```

---

## 1. Admin API Key

Usada para administração do servidor, dashboard administrativo e operações sensíveis.

Variável:

```text
PLEIADES_ADMIN_API_KEY=demo-admin-key
```

Permite:

- cadastrar aplicações;
- editar aplicações;
- desativar aplicações;
- criar API Keys;
- revogar API Keys;
- listar aplicações;
- visualizar metadados globais;
- acessar visão administrativa do dashboard;
- alterar políticas globais;
- gerenciar whitelist central de modelos;
- visualizar nós;
- visualizar jobs globais.

Não deve ser usada por aplicações consumidoras comuns.

---

## 2. Node Token

Usado exclusivamente por PLEIADES Nodes para registro, heartbeat e execução.

Variável:

```text
PLEIADES_NODE_TOKEN=demo-node-token
```

Permite:

- registrar nodo;
- enviar heartbeat;
- atualizar modelos disponíveis;
- consultar whitelist central de modelos para referência;
- reportar status de segurança;
- receber jobs;
- retornar resultado de jobs;
- solicitar ou receber uma Application API Key automática para o Prompt Console local do Node durante o registro.

Não permite:

- chamar `/chat`;
- chamar `/v1/chat/completions`;
- cadastrar aplicações comuns;
- consultar jobs de outros owners;
- acessar dashboard administrativo;
- criar API Keys arbitrárias;
- revogar API Keys;
- alterar whitelist central de modelos.

Regra obrigatória:

```text
Endpoints de inferência não aceitam PLEIADES_NODE_TOKEN.
```

---

## 3. Application API Keys

Chaves usadas por aplicações usuárias para enviar requisições de inferência.

Cada aplicação deve possuir uma ou mais API Keys próprias.

Permite:

- chamar `/chat`;
- chamar `/v1/chat/completions`;
- consultar os próprios jobs;
- consultar os próprios resultados;
- listar modelos disponíveis, conforme política;
- fazer upload de arquivos, conforme escopo.

Não permite:

- cadastrar nodos;
- criar outras aplicações;
- criar outras API Keys;
- visualizar jobs de outras aplicações;
- acessar payloads de outras aplicações;
- alterar configuração global;
- alterar whitelist central de modelos.

---

# Application API Key automática para Prompt Console do Node

O PLEIADES Node Desktop App deve possuir uma aba local chamada:

```text
Prompt Console
```

Essa aba permite prompts básicos para:

- testes iniciais;
- validação de conectividade;
- demonstração ponta a ponta;
- futura evolução para harness local de apoio ao trabalho técnico.

O Prompt Console deve chamar o Orquestrador/API, não o Ollama diretamente.

Fluxo correto:

```text
Node Desktop Prompt Console
        |
        | Authorization: Bearer <Node Console Application API Key>
        v
PLEIADES API / Orchestrator
        |
        v
Scheduler escolhe Node executor
        |
        v
Node executor roda Ollama
```

Esse fluxo testa a plataforma inteira:

```text
UI do Node → API central → autenticação de aplicação → modelo aprovado → scheduler → fila → Node executor → Ollama → resposta
```

## Regra obrigatória

O Prompt Console NÃO deve usar:

```text
PLEIADES_NODE_TOKEN
```

O Prompt Console deve usar uma Application API Key própria.

---

# Criação automática da Application API Key do Prompt Console

Durante o registro do Node:

1. Node autentica usando `PLEIADES_NODE_TOKEN`;
2. API registra ou atualiza o Node;
3. API cria ou recupera uma aplicação interna para o console daquele Node;
4. API cria ou recupera uma API Key específica para esse console;
5. API retorna ao Node a API Key completa somente se ela tiver sido recém-criada;
6. Node armazena a chave localmente em `node-config.json`;
7. Prompt Console usa essa chave nas chamadas `/models`, `/chat`, `/v1/chat/completions` e `/jobs`.

Nome sugerido da aplicação:

```text
pleiades-node-console-{node_name}
```

Exemplo:

```json
{
  "name": "pleiades-node-console-arnaldo-macbook",
  "description": "Application identity for local Prompt Console in PLEIADES Node.",
  "owner_id": "local",
  "system_id": "pleiades-node-console",
  "status": "active",
  "is_active": true
}
```

Scopes da API Key do Prompt Console:

```text
chat:write
jobs:read
models:read
files:upload
```

Não conceder scopes administrativos.

---

# Persistência da Application API Key do Prompt Console no Node

> Revisado em 2026-05-15: substituição de “storage local protegido” por persistência explícita em arquivo local.

Na v0.1/v0.2, a chave do Prompt Console deve ser gravada em arquivo local:

Linux/macOS:

```text
~/.pleiades/node-config.json
```

Windows:

```text
%APPDATA%/Pleiades/node-config.json
```

No POSIX, aplicar permissão:

```text
0600
```

Adicionar ao `node-config.json`:

```json
{
  "node_console_application_id": "app-node-console-001",
  "node_console_api_key": "pld_live_xxx",
  "node_console_api_key_prefix": "pld_live_7F3K"
}
```

Regras:

- documentar explicitamente como limitação da v0 que a chave fica em texto plano protegido por permissões de filesystem;
- não exibir a chave completa na UI depois de armazenada;
- permitir botão “Regenerar chave do console” na v0.2;
- se chave estiver ausente, expirada ou revogada, o Node deve solicitar nova chave ao servidor usando `PLEIADES_NODE_TOKEN`;
- nunca logar a chave;
- roadmap aponta keychain/Credential Manager/Secret Service para v1.

---

# Endpoint de bootstrap do Prompt Console

Adicionar endpoint de Node:

```text
POST /node/console-key
```

Autenticação:

```text
PLEIADES_NODE_TOKEN
```

Função:

- criar ou retornar metadados da aplicação interna do Prompt Console;
- gerar nova Application API Key quando necessário;
- retornar chave completa somente no momento da criação ou regeneração;
- registrar prefixo e hash no banco;
- vincular aplicação ao `node_id`.

Payload sugerido:

```json
{
  "node_id": "node-a",
  "node_name": "arnaldo-macbook",
  "regenerate": false
}
```

Resposta quando chave já existe e não há regeneração:

```json
{
  "application_id": "app-node-console-001",
  "api_key_id": "key-node-console-001",
  "key_prefix": "pld_live_7F3K",
  "api_key": null,
  "created": false
}
```

Resposta quando chave foi criada ou regenerada:

```json
{
  "application_id": "app-node-console-001",
  "api_key_id": "key-node-console-002",
  "key_prefix": "pld_live_A9B2",
  "api_key": "pld_live_A9B2...valor_completo_mostrado_uma_unica_vez",
  "created": true
}
```

---

# Prompt Console do Node

Adicionar aba no desktop app:

```text
Prompt Console
```

Funcionalidades:

- mostrar status da chave do console:
  - existente;
  - ausente;
  - revogada;
  - expirada;
  - regenerada;
- botão “Criar/Regenerar chave do console”;
- listar modelos disponíveis pela API central;
- escolher modelo disponível;
- digitar prompt simples;
- opcionalmente anexar arquivo pequeno;
- enviar prompt ao Orquestrador/API;
- visualizar resposta;
- visualizar `job_id`;
- visualizar Node executor;
- visualizar latência;
- indicar se o próprio Node executou o job ou se outro Node executou;
- respeitar `PLEIADES_DISPLAY_PROMPTS` e `PLEIADES_DISPLAY_RESPONSES`.

Regras:

- a lista de modelos deve vir de `GET /models`;
- o Prompt Console não pode listar modelos locais diretamente como modelos de inferência;
- o Prompt Console não deve chamar Ollama diretamente;
- o Prompt Console não deve usar Node Token em `/chat`;
- se a Application API Key do console falhar, solicitar regeneração;
- respostas e prompts devem seguir política `REDACTED`.

---

# Gestão de aplicações usuárias e API Keys

O PLEIADES deve possuir gestão básica de aplicações usuárias consumidoras da API de inferência.

Aplicação usuária:
qualquer sistema, script, dashboard, serviço interno, ferramenta institucional ou Prompt Console do Node que envie requisições de inferência ao PLEIADES API.

Exemplos:

```text
siscrim
dashboard-demo
ferramenta-laudos
pipeline-extração-entidades
copilot-interno
pleiades-node-console-arnaldo-macbook
```

---

# Modelo de dados para aplicações

Criar tabela `applications`.

Campos:

```text
application_id
name
description
owner_id
system_id
status
created_at
updated_at
created_by
is_active
requests_per_minute
max_concurrent_jobs
max_payload_size_mb
linked_node_id
application_type
```

Defaults:

```text
requests_per_minute=60
max_concurrent_jobs=3
max_payload_size_mb=10
is_active=true
status=active
application_type=external
```

Valores de `application_type`:

```text
external
dashboard_demo
node_console
internal
```

Exemplo:

```json
{
  "application_id": "app-001",
  "name": "siscrim",
  "description": "Sistema Nacional de Gestão de Atividades de Criminalística",
  "owner_id": "pf",
  "system_id": "siscrim",
  "status": "active",
  "is_active": true,
  "requests_per_minute": 60,
  "max_concurrent_jobs": 3,
  "max_payload_size_mb": 10,
  "linked_node_id": null,
  "application_type": "external"
}
```

Exemplo de aplicação do Prompt Console:

```json
{
  "application_id": "app-node-console-001",
  "name": "pleiades-node-console-arnaldo-macbook",
  "description": "Prompt Console local do Node arnaldo-macbook.",
  "owner_id": "local",
  "system_id": "pleiades-node-console",
  "status": "active",
  "is_active": true,
  "linked_node_id": "node-a",
  "application_type": "node_console"
}
```

---

# Modelo de dados para API Keys

Criar tabela `api_keys`.

Campos:

```text
key_id
application_id
key_name
key_prefix
key_hash
scopes
status
created_at
expires_at
last_used_at
revoked_at
created_by
revoked_by
is_auto_generated
```

Regras:

- nunca armazenar API Key em claro;
- armazenar apenas hash seguro;
- exibir a chave completa somente uma vez, no momento da criação;
- armazenar prefixo curto para identificação operacional;
- permitir revogação;
- permitir expiração opcional;
- registrar último uso;
- registrar se a chave foi gerada automaticamente para Prompt Console;
- não registrar a chave em logs;
- erro de autenticação deve ser genérico.

Exemplo de prefixo:

```text
pld_live_7F3K...
```

Exemplo de chave completa:

```text
pld_live_7F3K9a8sdf...valor_completo_mostrado_uma_unica_vez
```

---

# Hash de API Keys

Implementação simples recomendada para v0:

```text
HMAC-SHA256(api_key, PLEIADES_SERVER_SECRET)
```

Variável:

```text
PLEIADES_SERVER_SECRET=change-me
```

Regras:

- comparar hashes em tempo constante;
- nunca logar chave recebida;
- nunca persistir chave em claro;
- trocar `PLEIADES_SERVER_SECRET` invalida hashes anteriores;
- documentar essa limitação da v0.

Alternativas aceitáveis:

```text
bcrypt
argon2
```

---

# Scopes de aplicações

Implementar escopos simples.

Scopes iniciais:

```text
chat:write
jobs:read
models:read
files:upload
```

Scopes administrativos opcionais:

```text
admin:applications
admin:keys
admin:nodes
admin:jobs
admin:models
```

Aplicações usuárias comuns e Prompt Console do Node devem receber apenas:

```text
chat:write
jobs:read
models:read
files:upload
```

---

# Autenticação da API

Toda requisição externa ao PLEIADES API deve usar:

```text
Authorization: Bearer <api_key>
```

O servidor deve identificar se a chave é:

```text
admin key
node token
application api key
```

E aplicar permissões conforme o tipo.

Endpoints de inferência:

```text
POST /chat
POST /v1/chat/completions
```

Devem aceitar somente:

```text
Application API Key
Admin API Key em modo administrativo/demo, se implementado
```

Não devem aceitar:

```text
PLEIADES_NODE_TOKEN
```

---

# Resolução de identidade da aplicação

Quando uma aplicação chama a API usando sua API Key, o servidor deve inferir automaticamente:

```text
application_id
owner_id
system_id
scopes
api_key_id
application_type
linked_node_id
```

O cliente pode enviar:

```text
session_id
```

O cliente não deve poder falsificar `owner_id` ou `system_id` se esses valores já estiverem vinculados à API Key.

Regras:

```text
owner_id vem da aplicação cadastrada
system_id vem da aplicação cadastrada
application_id vem da API Key
api_key_id vem da API Key
application_type vem da aplicação cadastrada
linked_node_id vem da aplicação cadastrada, quando houver
session_id pode vir da requisição
```

---

# Jobs vinculados à aplicação

Todo job deve conter:

```text
application_id
owner_id
system_id
session_id
api_key_id
application_type
linked_node_id
```

A tabela de jobs deve incluir:

```text
application_id
api_key_id
application_type
linked_node_id
```

Regras:

- aplicação só pode consultar seus próprios jobs;
- dashboard administrativo pode consultar todos os jobs;
- dashboard de aplicação só vê jobs da aplicação;
- Prompt Console do Node só vê jobs da sua Application API Key;
- conteúdo sensível respeita política de display;
- conteúdo sensível só aparece se aplicação tiver escopo e configuração permitir.

---

# Endpoints de administração de aplicações

Adicionar endpoints administrativos:

```text
GET    /admin/applications
POST   /admin/applications
GET    /admin/applications/{application_id}
PATCH  /admin/applications/{application_id}
DELETE /admin/applications/{application_id}

GET    /admin/applications/{application_id}/keys
POST   /admin/applications/{application_id}/keys
DELETE /admin/applications/{application_id}/keys/{key_id}
```

Todos exigem:

```text
PLEIADES_ADMIN_API_KEY
```

ou chave com escopo:

```text
admin:applications
admin:keys
```

---

# Endpoints públicos autenticados

Aplicações usuárias podem usar:

```text
GET  /models
GET  /jobs
GET  /jobs/{job_id}
POST /chat
POST /v1/chat/completions
```

Regras:

- `/models` exige `models:read`;
- `/jobs` exige `jobs:read`;
- `/jobs/{job_id}` exige `jobs:read` e ownership;
- `/chat` exige `chat:write`;
- `/v1/chat/completions` exige `chat:write`;
- upload exige `files:upload`;
- modelo solicitado deve estar disponível pela regra central de disponibilidade;
- `PLEIADES_NODE_TOKEN` deve ser rejeitado nesses endpoints.

Erro sugerido quando Node Token for usado indevidamente:

```json
{
  "error": "invalid_credential_type",
  "message": "Node Token não autoriza chamadas de inferência. Use uma Application API Key."
}
```

---

# Rate limiting simples por aplicação

Implementar rate limiting básico por aplicação.

Campos em `applications`:

```text
requests_per_minute
max_concurrent_jobs
max_payload_size_mb
```

Defaults:

```text
requests_per_minute=60
max_concurrent_jobs=3
max_payload_size_mb=10
```

Para aplicações do tipo `node_console`, defaults menores:

```text
requests_per_minute=30
max_concurrent_jobs=1
max_payload_size_mb=5
```

Se exceder:

```text
HTTP 429 Too Many Requests
```

Erro sanitizado:

```json
{
  "error": "rate_limit_exceeded"
}
```

Implementação simples aceitável na v0.1:

- contador em memória por aplicação;
- janela de 60 segundos;
- controle simples de jobs concorrentes por status.

Rate limiting in-memory é aceitável porque a v0.1 usa servidor unificado em um único processo.

---

# Auditoria de uso por aplicação

Registrar metadados de uso:

```text
application_id
api_key_id
application_type
linked_node_id
job_id
model
status
created_at
duration_ms
input_size_chars
output_size_chars
node_id
error_type
```

Não registrar API Key em claro.

Não registrar conteúdo sensível salvo configuração explícita.

---

# Política de dados sensíveis

Por padrão:

```text
PLEIADES_STORE_PROMPTS=false
PLEIADES_STORE_RESPONSES=false
PLEIADES_STORE_FILE_TEXT=false
PLEIADES_STORE_RAW_PAYLOADS=false

PLEIADES_LOG_PROMPTS=false
PLEIADES_LOG_RESPONSES=false
PLEIADES_LOG_FILE_TEXT=false
PLEIADES_LOG_RAW_PAYLOADS=false

PLEIADES_DISPLAY_PROMPTS=false
PLEIADES_DISPLAY_RESPONSES=false
PLEIADES_DISPLAY_FILE_TEXT=false
PLEIADES_DISPLAY_RAW_PAYLOADS=false

PLEIADES_PAYLOAD_TTL_SECONDS=3600
PLEIADES_DEBUG_STORE_PAYLOADS=false
```

Regras:

- tabelas e logs devem possuir campos para prompt, resposta, texto de arquivos e payloads;
- quando armazenamento estiver desabilitado, gravar o valor literal `REDACTED`;
- quando logging estiver desabilitado, registrar o campo com valor literal `REDACTED`;
- quando exibição estiver desabilitada, dashboard deve mostrar `REDACTED`;
- prompts não devem ser gravados em claro no SQLite por padrão;
- respostas não devem ser gravadas em claro no SQLite por padrão;
- logs não devem conter prompt, resposta ou texto extraído de arquivos por padrão;
- histórico do dashboard deve ser local à sessão do usuário;
- jobs persistidos devem conter metadados e campos sensíveis redigidos;
- erros devem ser sanitizados antes de serem exibidos;
- payloads temporários devem expirar;
- Node não deve exibir prompts nem respostas de jobs de terceiros;
- Prompt Console do Node deve respeitar as mesmas políticas de redação;
- modo debug/piloto deve ser explícito e desligado por padrão.

---

# Estratégia de redação de conteúdo sensível

Implementar uma constante única:

```text
REDACTED
```

Usar exatamente esse valor para campos não persistidos, não logados ou não exibidos.

Exemplo de job em modo padrão:

```json
{
  "job_id": "job-123",
  "application_id": "app-001",
  "api_key_id": "key-001",
  "application_type": "external",
  "linked_node_id": null,
  "owner_id": "pf",
  "system_id": "siscrim",
  "session_id": "session-001",
  "model": "qwen2.5:14b",
  "status": "success",
  "prompt": "REDACTED",
  "response": "REDACTED",
  "file_text": "REDACTED",
  "raw_payload": "REDACTED",
  "input_size_chars": 1840,
  "output_size_chars": 530,
  "duration_ms": 9120
}
```

Exemplo de job criado pelo Prompt Console:

```json
{
  "job_id": "job-456",
  "application_id": "app-node-console-001",
  "api_key_id": "key-node-console-001",
  "application_type": "node_console",
  "linked_node_id": "node-a",
  "owner_id": "local",
  "system_id": "pleiades-node-console",
  "session_id": "node-console-session",
  "model": "qwen2.5:14b",
  "status": "success",
  "prompt": "REDACTED",
  "response": "REDACTED"
}
```

---

# Separação entre armazenar, logar e exibir

Implementar três camadas independentes.

## 1. Armazenamento

Controla o que entra no SQLite.

```text
PLEIADES_STORE_PROMPTS
PLEIADES_STORE_RESPONSES
PLEIADES_STORE_FILE_TEXT
PLEIADES_STORE_RAW_PAYLOADS
```

Se `false`, armazenar `REDACTED`.

## 2. Logging

Controla o que aparece nos logs de aplicação.

```text
PLEIADES_LOG_PROMPTS
PLEIADES_LOG_RESPONSES
PLEIADES_LOG_FILE_TEXT
PLEIADES_LOG_RAW_PAYLOADS
```

Se `false`, logar `REDACTED`.

## 3. Exibição

Controla o que aparece no dashboard e na interface do Node.

```text
PLEIADES_DISPLAY_PROMPTS
PLEIADES_DISPLAY_RESPONSES
PLEIADES_DISPLAY_FILE_TEXT
PLEIADES_DISPLAY_RAW_PAYLOADS
```

Se `false`, exibir `REDACTED`.

Mesmo que o conteúdo esteja armazenado, o dashboard e o Prompt Console não devem exibir se a variável de display correspondente estiver `false`.

---

# Modo piloto/debug

Permitir operação piloto com gravação e exibição ampliadas.

Exemplo de configuração para piloto local controlado:

```text
PLEIADES_STORE_PROMPTS=true
PLEIADES_STORE_RESPONSES=true
PLEIADES_STORE_FILE_TEXT=true
PLEIADES_STORE_RAW_PAYLOADS=false

PLEIADES_LOG_PROMPTS=false
PLEIADES_LOG_RESPONSES=false
PLEIADES_LOG_FILE_TEXT=false
PLEIADES_LOG_RAW_PAYLOADS=false

PLEIADES_DISPLAY_PROMPTS=true
PLEIADES_DISPLAY_RESPONSES=true
PLEIADES_DISPLAY_FILE_TEXT=false
PLEIADES_DISPLAY_RAW_PAYLOADS=false
```

Interpretação:

- grava prompt e resposta no banco;
- não joga prompt e resposta nos logs;
- permite dashboard e Prompt Console mostrarem prompt e resposta;
- mantém payload bruto e texto de arquivo protegidos.

---

# Metadados e campos dos jobs

A tabela de jobs deve conter campos de metadados e campos sensíveis.

## Metadados

```text
job_id
application_id
api_key_id
application_type
linked_node_id
owner_id
system_id
session_id
model
status
created_at
started_at
finished_at
node_id
duration_ms
input_size_chars
output_size_chars
error_type
error_message_sanitized
ollama_security_status
```

## Campos sensíveis

Esses campos devem existir sempre:

```text
prompt
response
file_text
raw_payload
raw_request
raw_response
```

Conteúdo padrão:

```text
REDACTED
```

Regras:

- `prompt` só recebe conteúdo real se `PLEIADES_STORE_PROMPTS=true`;
- `response` só recebe conteúdo real se `PLEIADES_STORE_RESPONSES=true`;
- `file_text` só recebe conteúdo real se `PLEIADES_STORE_FILE_TEXT=true`;
- `raw_payload`, `raw_request` e `raw_response` só recebem conteúdo real se `PLEIADES_STORE_RAW_PAYLOADS=true`;
- caso contrário, gravar `REDACTED`.

---

# Logging estruturado

> Revisado em 2026-05-15: structlog passa a ser biblioteca padrão.

Usar `structlog` como biblioteca padrão.

Configurar em `logging_config.py` com processors:

```text
structlog.processors.TimeStamper(fmt="iso", utc=True)
structlog.processors.add_log_level
structlog.processors.StackInfoRenderer()
structlog.processors.JSONRenderer()
```

Adicionar wrapper que aplica a política `REDACTED` antes de logar campos sensíveis.

Adicionar `structlog` ao `requirements.txt`.

Todo evento relevante deve poder conter as mesmas chaves, mas com valores redigidos conforme configuração.

Exemplo padrão:

```json
{
  "event": "job_completed",
  "job_id": "job-123",
  "application_id": "app-001",
  "api_key_id": "key-001",
  "application_type": "external",
  "linked_node_id": null,
  "owner_id": "pf",
  "system_id": "siscrim",
  "session_id": "session-001",
  "model": "qwen2.5:14b",
  "node_id": "node-a",
  "status": "success",
  "duration_ms": 9120,
  "prompt": "REDACTED",
  "response": "REDACTED",
  "file_text": "REDACTED",
  "raw_payload": "REDACTED"
}
```

Nunca logar:

```text
API Keys
Node Token
Admin API Key
PLEIADES_SERVER_SECRET
Authorization header
secrets
```

Mesmo em modo debug.

---

# Sanitização centralizada

Criar módulo:

```text
sanitizer.py
```

Funções mínimas:

```python
REDACTED = "REDACTED"

def redact_if_disabled(value: str | None, enabled: bool) -> str:
    if enabled and value is not None:
        return value
    return REDACTED

def sanitize_error(error: Exception) -> str:
    ...
```

Aplicar a mesma lógica em:

- persistência;
- logs;
- respostas da API;
- dashboard;
- interface do Node;
- Prompt Console;
- erros;
- auditoria.

---

# Autenticação v0

Implementar autenticação simples baseada em:

```text
PLEIADES_ADMIN_API_KEY
PLEIADES_NODE_TOKEN
Application API Keys
```

Variáveis:

```text
PLEIADES_ADMIN_API_KEY=
PLEIADES_NODE_TOKEN=
PLEIADES_SERVER_SECRET=
PLEIADES_AUTH_ENABLED=true
```

Regras:

- chamadas administrativas devem exigir Admin API Key ou escopo administrativo;
- Node deve registrar-se usando Node Token;
- Prompt Console deve usar Application API Key própria;
- aplicações externas devem usar Application API Key;
- em modo demo, permitir desativar autenticação por variável;
- nunca registrar credenciais em logs;
- mensagens de erro não devem revelar secrets;
- autenticação deve retornar contexto de segurança da requisição.

---

# Isolamento por aplicação/usuário/sistema

Toda requisição autenticada por Application API Key deve resolver:

```text
application_id
owner_id
system_id
api_key_id
scopes
application_type
linked_node_id
```

A requisição pode aceitar:

```text
session_id
```

Regras:

- dashboard deve mostrar apenas jobs da sessão atual, usuário atual, aplicação atual ou visão administrativa;
- visão administrativa pode mostrar metadados agregados;
- conteúdo de prompts/respostas só deve ser exibido quando:
  - o usuário tem escopo lógico;
  - o conteúdo foi armazenado;
  - a variável de display correspondente está `true`;
- respostas de jobs devem ser recuperáveis apenas pela aplicação que criou o job ou pelo admin;
- Prompt Console do Node só deve consultar jobs da sua própria Application API Key;
- endpoints de jobs devem validar escopo lógico do solicitante;
- quando não autorizado ou não habilitado, retornar `REDACTED`.

---

# Transporte de payloads

Para v0, o payload pode trafegar pela API/Queue, mas com cuidados:

- não logar payload por padrão;
- não persistir payload em claro por padrão;
- limpar payload da memória após execução sempre que possível;
- enviar ao Node executor apenas o necessário para executar a inferência;
- Node deve apagar prompt e resposta do histórico local após o TTL, salvo se modo debug estiver ativo;
- Prompt Console deve respeitar TTL e política de display;
- erros não devem conter trechos de prompt, arquivo ou resposta;
- campos de payload devem existir no banco/log, mas com `REDACTED` quando desabilitados.

Variável:

```text
PLEIADES_DEBUG_STORE_PAYLOADS=false
```

---

# Transporte de jobs (dispatch)

> Nova seção (revisão 2026-05-15)

A v0.1 usa push HTTP do servidor para o Node.

Premissa da v0.1:
o público-alvo inicial é institucional, com servidor e workstations alcançáveis em rede interna, sem NAT entre servidor e workstations.

O Node expõe:

```text
POST /local/execute
```

Autenticação:

```text
Authorization: Bearer <local_api_shared_secret>
```

O segredo `local_api_shared_secret` é:

- gerado no servidor durante `POST /register`;
- devolvido ao Node uma única vez;
- armazenado no `node-config.json`;
- usado pelo servidor para autenticar chamadas `POST /local/execute`;
- nunca logado.

O endpoint local do Node pode fazer bind em:

```text
127.0.0.1
```

ou em endereço da LAN institucional configurado explicitamente.

Adicionar ao `node-config.json`:

```json
{
  "local_api_bind": "127.0.0.1",
  "local_api_port": 7842,
  "local_api_shared_secret": null
}
```

O Node deve reportar no heartbeat:

```text
local_api_url
```

Exemplo:

```json
{
  "local_api_url": "http://10.10.20.55:7842"
}
```

## Interface JobTransport

A escolha entre push HTTP e pull/long-poll deve ser abstraída por uma interface em:

```text
pleiades-server/app/orchestrator/transport/base.py
```

Interface:

```python
from typing import Protocol

class JobTransport(Protocol):
    async def dispatch(self, node: Node, job: Job) -> DispatchResult: ...
    async def health(self, node: Node) -> bool: ...
```

## Implementação v0.1

Criar:

```text
pleiades-server/app/orchestrator/transport/http_push.py
```

Classe:

```text
HttpPushTransport
```

Responsabilidades:

- chamar `POST /local/execute` no Node;
- enviar `Authorization: Bearer <local_api_shared_secret>`;
- respeitar timeout efetivo do modelo/job;
- tratar:
  - 5xx;
  - connection refused;
  - timeout;
  - erro transitório explícito;
- retornar `DispatchResult`.

## Stub para v1

Criar:

```text
pleiades-server/app/orchestrator/transport/pull_queue.py
```

Classe:

```text
PullQueueTransport
```

Implementação:

- não funcional;
- métodos levantam `NotImplementedError`;
- docstring explica que essa estratégia inverterá o fluxo para suportar WAN/NAT em versão futura.

## Uso de RQ

RQ é usado internamente no servidor para:

- manter estado;
- retry;
- timeout;
- backoff.

Fluxo:

1. API cria job;
2. job entra na fila Redis;
3. dispatcher seleciona Node;
4. dispatcher envia job via `JobTransport`;
5. Node executa job;
6. Node devolve resposta.

O worker RQ pode viver:

- no mesmo processo do servidor como executor em thread/asyncio; ou
- como processo adicional opcional.

Não criar pasta separada `pleiades-queue/`.

## Resultado redundante

Ao receber um job em `POST /local/execute`, o Node deve:

1. executar via `LocalRuntime`;
2. devolver o resultado na resposta HTTP síncrona;
3. também chamar `POST /jobs/{job_id}/result` no servidor.

Essa redundância cobre o caso de a conexão original cair.

Se o servidor já tiver marcado o job como `timed_out`, o resultado tardio deve ser descartado como resposta operacional, mas registrado em auditoria.

---

# Modelo síncrono vs assíncrono

> Nova seção (revisão 2026-05-15)

## Modo padrão síncrono

Endpoints:

```text
POST /chat
POST /v1/chat/completions
```

devem ser síncronos por padrão, com long-poll interno.

Fluxo:

1. handler FastAPI recebe request;
2. autentica Application API Key;
3. valida escopos;
4. valida modelo;
5. valida tamanho do input;
6. cria job;
7. despacha via `JobTransport`;
8. aguarda resposta do Node;
9. devolve resultado em uma única resposta HTTP.

Sem streaming SSE na v0.

## Timeout

Timeout efetivo:

```text
min(default_timeout_seconds do modelo, X-Pleiades-Timeout-Seconds)
```

quando o header for enviado.

Header opcional:

```text
X-Pleiades-Timeout-Seconds: 60
```

Regras:

- se o header não for enviado, usar `default_timeout_seconds` do modelo;
- se o header exceder o default do modelo, usar o default do modelo;
- se timeout estourar, responder:

```text
HTTP 504 Gateway Timeout
```

Erro sanitizado:

```json
{
  "error": "job_timed_out"
}
```

- marcar job como `timed_out`;
- se o Node terminar tarde e chamar `POST /jobs/{job_id}/result`, descartar resultado como resposta operacional e registrar em auditoria.

## Modo assíncrono opcional

Se o cliente enviar:

```text
X-Pleiades-Async: true
```

O servidor deve responder imediatamente:

```text
HTTP 202 Accepted
```

Resposta:

```json
{
  "job_id": "job-abc123",
  "status": "queued"
}
```

O cliente pode buscar resultado depois:

```text
GET /jobs/{job_id}
```

## Streaming

Se o cliente enviar:

```json
{
  "stream": true
}
```

A v0 deve recusar explicitamente:

```text
HTTP 400
```

Erro:

```json
{
  "error": "streaming_not_supported"
}
```

## Exemplo OpenAI-compatível

Request:

```json
POST /v1/chat/completions
Authorization: Bearer pld_live_xxx
Content-Type: application/json

{
  "model": "qwen2.5:14b",
  "messages": [
    {"role": "system", "content": "Você é um perito criminal."},
    {"role": "user", "content": "Explique cadeia de custódia."}
  ],
  "temperature": 0.2,
  "max_tokens": 512,
  "session_id": "ses-001"
}
```

Response em modo síncrono padrão com REDACTED ativo:

```json
{
  "id": "job-abc123",
  "object": "chat.completion",
  "created": 1731628800,
  "model": "qwen2.5:14b",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "REDACTED"},
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "total_tokens": 0
  },
  "pleiades": {
    "job_id": "job-abc123",
    "node_id": "node-a",
    "duration_ms": 9120,
    "application_id": "app-001",
    "redacted": true
  }
}
```

Regras:

- `choices[0].message.content` é `REDACTED` quando `PLEIADES_DISPLAY_RESPONSES=false`;
- `prompt_tokens`, `completion_tokens` e `total_tokens` podem ficar zerados quando os tamanhos não puderem ser computados sem o conteúdo;
- em v0, contagem por caracteres é aceitável;
- registrar:
  - `input_size_chars`;
  - `output_size_chars`.

---

# Abstração de runtime local

> Nova seção (revisão 2026-05-15)

Criar interface `LocalRuntime` em:

```text
pleiades-node/app/runtime/base.py
```

Interface:

```python
from typing import Protocol

class LocalRuntime(Protocol):
    name: str

    def health_check(self) -> RuntimeHealth:
        ...

    def list_models(self) -> list[str]:
        ...

    def generate(self, model: str, messages: list[Message], params: GenParams) -> GenResult:
        ...
```

Criar implementação inicial:

```text
pleiades-node/app/runtime/ollama.py
```

Classe:

```text
OllamaRuntime
```

Regras:

- `OllamaRuntime` é a única implementação na v0;
- toda a lógica de `ollama_security.py` permanece;
- a validação de segurança fica vinculada à implementação Ollama;
- `executor.py` do Node opera apenas contra a interface `LocalRuntime`;
- testes devem usar mock de `LocalRuntime`, sem exigir Ollama real.

---

# Retry e RF07

> Nova seção (revisão 2026-05-15)

Implementar retry simples usando RQ:

```python
Retry(max=3, interval=[10, 30, 90])
```

Causas que disparam retry:

- timeout de dispatch;
- `HttpPushTransport.dispatch` recebe 5xx;
- connection refused;
- timeout;
- Node responde com erro transitório explícito:

```text
runtime_unavailable
```

Causas que NÃO disparam retry:

```text
model_not_authorized
input_too_long
rate_limit_exceeded
invalid_credential_type
streaming_not_supported
qualquer erro de validação de entrada
```

Em cada retry:

- scheduler deve reselecionar Node;
- pode escolher outro Node;
- deve respeitar whitelist central;
- deve respeitar whitelist local;
- deve respeitar status active/seguro do Node.

Após esgotar retries:

```text
status=failed
error_type=max_retries_exceeded
```

---

# Heartbeat e detecção de Node morto

> Revisado em 2026-05-15: estados active/stale/inactive formalizados.

Variáveis:

```text
PLEIADES_HEARTBEAT_INTERVAL_SECONDS=15
PLEIADES_NODE_TIMEOUT_SECONDS=60
PLEIADES_NODE_HARD_TIMEOUT_SECONDS=300
```

Estados do Node:

```text
active:
heartbeat há menos de PLEIADES_NODE_TIMEOUT_SECONDS

stale:
entre PLEIADES_NODE_TIMEOUT_SECONDS e PLEIADES_NODE_HARD_TIMEOUT_SECONDS

inactive:
além de PLEIADES_NODE_HARD_TIMEOUT_SECONDS
```

Regras:

- Node `active` pode receber jobs;
- Node `stale` não recebe novos jobs, mas ainda aparece no Observatory;
- Node `inactive` não recebe jobs e é removido da seleção de scheduling;
- Node `inactive` ainda pode aparecer em histórico administrativo.

Heartbeat deve incluir:

```text
local_api_url
```

Exemplo:

```json
{
  "node_id": "node-a",
  "status": "active",
  "local_api_url": "http://10.10.20.55:7842",
  "local_models": ["qwen2.5:14b", "llama3.1:8b", "mistral:7b"],
  "locally_shared_models": ["qwen2.5:14b", "mistral:7b"],
  "server_allowed_models": ["qwen2.5:14b", "llama3.1:8b"],
  "effective_models": ["qwen2.5:14b"],
  "node_console": {
    "application_id": "app-node-console-001",
    "api_key_prefix": "pld_live_7F3K",
    "status": "active"
  },
  "privacy_mode": {
    "store_prompts": false,
    "store_responses": false,
    "store_file_text": false,
    "store_raw_payloads": false,
    "log_prompts": false,
    "log_responses": false,
    "display_prompts": false,
    "display_responses": false
  },
  "ollama_security": {
    "safe_to_use": true,
    "host_allowed": true,
    "loopback_only": true,
    "process_valid": true,
    "warnings": []
  }
}
```

---

# PLEIADES Server

> Revisado em 2026-05-15: substitui PLEIADES API, Orchestrator e Registry separados.

Implementar FastAPI no `pleiades-server`.

O servidor deve conter:

- API pública autenticada;
- endpoints de Node;
- endpoints administrativos;
- scheduler;
- dispatcher;
- registry;
- acesso ao SQLite;
- rate limiter in-memory;
- aplicação de whitelist central;
- aplicação de autorização;
- logging estruturado;
- sanitização;
- CLI administrativa.

Endpoints públicos/autenticados:

```text
GET  /health
GET  /models
GET  /jobs
GET  /jobs/{job_id}
POST /chat
POST /v1/chat/completions
```

Endpoints de Node:

```text
POST /register
POST /heartbeat
POST /jobs/{job_id}/result
GET  /node/server-model-policy
POST /node/console-key
```

Endpoints administrativos:

```text
GET    /admin/applications
POST   /admin/applications
GET    /admin/applications/{application_id}
PATCH  /admin/applications/{application_id}
DELETE /admin/applications/{application_id}

GET    /admin/applications/{application_id}/keys
POST   /admin/applications/{application_id}/keys
DELETE /admin/applications/{application_id}/keys/{key_id}

GET    /admin/models/detected
GET    /admin/models/whitelist
POST   /admin/models/whitelist
PATCH  /admin/models/whitelist/{model_id}
DELETE /admin/models/whitelist/{model_id}
GET    /admin/models/available

GET    /admin/nodes
GET    /admin/jobs
```

## Requisitos

- compatibilidade básica OpenAI em `/v1/chat/completions`;
- CORS liberado para demo;
- timeout configurável;
- respostas JSON claras;
- logs estruturados;
- campos sensíveis redigidos por padrão;
- autenticação por Admin API Key, Node Token e Application API Key;
- autorização por escopos simples;
- sanitização de erros;
- persistência de prompt/resposta somente quando variáveis de armazenamento estiverem `true`;
- logging de prompt/resposta somente quando variáveis de logging estiverem `true`;
- retorno/exibição de prompt/resposta somente quando variáveis de display estiverem `true`;
- registrar status de segurança do Node no heartbeat;
- registrar auditoria básica por aplicação;
- expor por `/models` apenas modelos aprovados centralmente e suportados por Node active/seguro;
- rejeitar jobs para modelos não aprovados centralmente;
- rejeitar `PLEIADES_NODE_TOKEN` em endpoints de inferência;
- criar Application API Key automática para Prompt Console do Node;
- criar `local_api_shared_secret` no registro do Node;
- usar `HttpPushTransport` para dispatch v0.1;
- recusar `stream:true` com `streaming_not_supported`.

---

# Registry interno

> Revisado em 2026-05-15: registry vive dentro do PLEIADES Server.

Implementar usando SQLite + SQLAlchemy.

Armazenar:

- aplicações;
- API Keys com hash;
- aplicações do tipo `node_console`;
- vínculos entre Node e aplicação do console;
- whitelist central de modelos;
- modelos detectados;
- modelos compartilhados por Node;
- nós registrados;
- heartbeats;
- `local_api_url`;
- hash/registro do `local_api_shared_secret`, se necessário;
- modelos disponíveis;
- jobs;
- status;
- métricas simples;
- timestamps;
- metadados de segurança;
- status de validação do Ollama por Node;
- campos sensíveis sempre presentes, com conteúdo `REDACTED` por padrão.

Tabelas mínimas:

```text
applications
api_keys
central_model_whitelist
detected_models
node_models
nodes
node_heartbeats
jobs
```

## `detected_models`

Campos sugeridos:

```text
model_name
first_seen_at
last_seen_at
nodes_count
active_safe_nodes_count
centrally_approved
available_for_inference
```

## `node_models`

Campos sugeridos:

```text
node_id
model_name
locally_available
locally_shared
centrally_allowed
available_for_inference
last_seen_at
```

## Aplicações `node_console`

A tabela `applications` deve permitir vincular aplicação de console a um Node:

```text
application_type=node_console
linked_node_id=<node_id>
```

A tabela de jobs deve possuir:

```text
prompt
response
file_text
raw_payload
raw_request
raw_response
```

Esses campos devem conter `REDACTED` salvo configuração explícita em contrário.

---

# PLEIADES Orchestrator

> Revisado em 2026-05-15: Orchestrator é módulo interno do PLEIADES Server.

Responsabilidades:

- escolher nó executor;
- consultar registry;
- criar jobs;
- vincular jobs a `application_id` e `api_key_id`;
- aplicar rate limiting por aplicação;
- validar se modelo solicitado está autorizado na whitelist central;
- validar se modelo solicitado possui Node active/seguro;
- validar limites por modelo;
- enviar tarefas via `JobTransport`;
- monitorar execução;
- coletar resultados;
- sanitizar erros;
- aplicar política de armazenamento/log/display;
- considerar status de segurança do Node;
- não enviar jobs para Node cujo Ollama esteja inseguro;
- não enviar jobs para modelos não compartilhados localmente pelo Node;
- não enviar jobs para modelos não aprovados centralmente;
- retentar nas causas previstas;
- não retentar erros de validação.

## Scheduler simples

Regras:

- escolher nó com modelo solicitado;
- considerar apenas modelos aprovados na whitelist central;
- considerar apenas modelos explicitamente compartilhados pelo Node;
- considerar apenas nós active;
- considerar apenas nós com `ollama_security.safe_to_use=true`;
- preferir menor carga;
- fallback simples;
- timeout configurável por modelo.

Não implementar:

- GPU scheduling avançado;
- tensor parallelism;
- affinity sofisticada.

## Rejeição de modelo não autorizado

Se aplicação solicitar modelo não aprovado centralmente:

```json
{
  "error": "model_not_authorized",
  "message": "Modelo não autorizado pelo Orquestrador PLEIADES."
}
```

Se modelo aprovado centralmente, mas sem Node active/seguro:

```json
{
  "error": "model_unavailable",
  "message": "Modelo aprovado, mas sem nodo ativo e seguro disponível."
}
```

Se input exceder limite do modelo:

```json
{
  "error": "input_too_long",
  "message": "Entrada excede o limite configurado para o modelo solicitado."
}
```

---

# PLEIADES Node

> Revisado em 2026-05-15: v0.1 é headless; Desktop App fica para v0.2.

O PLEIADES Node roda nas workstations.

Na v0.1, ele deve ser um serviço headless:

```text
pleiades-node/app/headless.py
```

Na v0.2, ele ganha UI NiceGUI:

```text
pleiades-node/app/desktop_ui.py
```

O Node NÃO deve ser apenas um script solto. Deve ter estrutura clara de serviço, configuração, local API e runtime.

## Estrutura de processo do Node

> Nova subseção (revisão 2026-05-15)

O Node é um único processo Python. Nesse processo:

- `headless.py` (v0.1) ou `desktop_ui.py` (v0.2) é o entrypoint;
- o entrypoint instancia uma única aplicação FastAPI;
- `local_api.py` define o `APIRouter` que expõe `POST /local/execute`, `GET /health` e demais rotas locais; esse router é registrado na mesma instância FastAPI do entrypoint;
- a aplicação FastAPI faz bind em `local_api_bind:local_api_port` (default `127.0.0.1:7842`);
- na v0.2, `desktop_ui.py` adiciona componentes NiceGUI à mesma instância FastAPI, na mesma porta;
- `heartbeat.py` roda como task assíncrona dentro do mesmo loop do FastAPI (via `lifespan` ou `BackgroundTasks`);
- não há processos separados para receber jobs, enviar heartbeat e servir UI.

Diagrama lógico:

```text
Processo Node
├── FastAPI (porta local_api_port)
│   ├── rotas de local_api.py (POST /local/execute, GET /health)
│   └── rotas NiceGUI (somente v0.2)
├── Heartbeat task (loop async, intervalo PLEIADES_HEARTBEAT_INTERVAL_SECONDS)
├── Executor (chama LocalRuntime → OllamaRuntime)
└── Config persistente em node-config.json
```

## Responsabilidades do PLEIADES Node

- detectar hardware;
- listar modelos Ollama;
- registrar-se automaticamente usando `PLEIADES_NODE_TOKEN`;
- receber `local_api_shared_secret`;
- expor `POST /local/execute`;
- solicitar ou recuperar Application API Key automática para Prompt Console;
- enviar heartbeat;
- executar prompts recebidos do Orquestrador;
- retornar resultados;
- controlar compartilhamento local de modelos;
- consultar whitelist central de modelos para referência;
- mostrar ao usuário quais modelos locais também são permitidos pelo servidor na v0.2;
- fornecer interface desktop local na v0.2;
- fornecer Prompt Console básico na v0.2;
- proteger payloads sensíveis;
- redigir conteúdo sensível por padrão;
- não exibir prompts de terceiros no histórico local;
- validar que o Ollama local está restrito ao loopback;
- rejeitar Ollama exposto em rede;
- verificar, quando possível, o processo dono da porta do Ollama;
- ignorar proxies de ambiente ao chamar Ollama;
- executar health check antes de prompts reais;
- bloquear jobs quando o runtime local estiver inseguro;
- reportar status de segurança do runtime no heartbeat;
- rejeitar execução de modelo não compartilhado localmente;
- rejeitar execução de modelo não permitido pelo servidor, se essa informação estiver disponível.

---

# Node Desktop App

> Revisado em 2026-05-15: NiceGUI entra na v0.2 e coexiste com a mesma instância FastAPI.

Na v0.2, usar NiceGUI como UI rodando no mesmo processo do Node.

NiceGUI roda em cima de FastAPI, portanto:

- `local_api.py` recebe pushes do servidor;
- `desktop_ui.py` oferece UI NiceGUI;
- ambos coexistem na mesma instância FastAPI;
- ambos usam a mesma porta local;
- `pywebview` é opcional para empacotar como janela nativa.

Na v0.1:

- não há GUI;
- existe apenas `headless.py`;
- o Node funciona como serviço/daemon sem interface.

A migração para Desktop App é feita adicionando `desktop_ui.py`, sem alterar a fronteira principal de processo.

---

# Comunicação com Ollama

Na v0, o PLEIADES Node deve conversar diretamente com o Ollama local, sem PLEIADES Local Gateway obrigatório.

Decisão de segurança da v0:

```text
PLEIADES Node
    └── valida runtime Ollama local
    └── comunica apenas com http://127.0.0.1:11434
```

O Node deve tratar o Ollama como runtime local não autenticado. Portanto, antes de usar o Ollama, deve validar que ele está restrito ao loopback e que não está exposto à rede.

## Endpoint permitido

Por padrão, usar:

```text
http://127.0.0.1:11434
```

Evitar `localhost` como valor default para reduzir ambiguidade de resolução.

Variável:

```text
OLLAMA_URL=http://127.0.0.1:11434
```

## Hosts permitidos

O Node só deve aceitar Ollama em:

```text
127.0.0.1
::1
```

O Node deve rejeitar:

```text
0.0.0.0
localhost remoto
IP de LAN
IP público
hostname externo
URL HTTPS remota
qualquer host diferente de 127.0.0.1 ou ::1
```

Exemplos rejeitados:

```text
http://0.0.0.0:11434
http://192.168.0.10:11434
http://10.0.0.5:11434
http://172.16.0.20:11434
http://servidor-local:11434
https://algum-host-remoto:11434
```

## Endpoints Ollama usados

Implementar chamadas apenas aos endpoints necessários:

```text
GET  /api/tags
POST /api/generate
POST /api/chat
```

Não implementar nem expor endpoints administrativos desnecessários do Ollama.

## Cliente HTTP

O cliente HTTP usado pelo Node para falar com o Ollama deve:

- usar timeout configurável;
- ignorar proxies de ambiente;
- não respeitar `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` para chamadas ao Ollama;
- não registrar payloads em logs, salvo se explicitamente habilitado;
- sanitizar erros.

Exemplo lógico:

```python
httpx.Client(
    timeout=timeout,
    trust_env=False
)
```

---

# Validação de segurança do Ollama local

Antes de registrar modelos ou executar qualquer prompt, o PLEIADES Node deve executar uma validação local do runtime Ollama.

Objetivo:
reduzir riscos óbvios de interceptação local, proxy indevido, Ollama exposto à rede ou endpoint falso escutando na porta esperada.

A validação não precisa ser perfeita contra adversário com controle total da máquina. A v0 deve demonstrar atenção aos riscos mais relevantes, mantendo simplicidade de implementação.

## Regras obrigatórias da v0

O Node deve validar:

1. `OLLAMA_URL` usa host `127.0.0.1` ou `::1`;
2. a porta configurada está escutando apenas em loopback;
3. a porta não está exposta em `0.0.0.0` ou IP de rede;
4. o processo dono da porta parece ser o Ollama, quando possível;
5. `/api/tags` responde de forma compatível com Ollama;
6. os modelos compartilhados pertencem à whitelist local;
7. prompts, respostas, textos de arquivo e payloads são redigidos conforme configuração.

## Comportamento em caso de falha

Se a validação falhar, o Node deve:

- bloquear execução de jobs;
- não registrar modelos no Registry;
- exibir status inseguro na interface desktop;
- enviar heartbeat indicando runtime indisponível ou inseguro;
- registrar apenas erro sanitizado.

Mensagem sugerida:

```text
Ollama local não passou na validação de segurança. O PLEIADES Node só usa Ollama em loopback e não aceita runtimes expostos à rede.
```

## Modos de severidade

Para v0, implementar dois modos:

```text
PLEIADES_STRICT_LOCAL_OLLAMA=true
PLEIADES_WARN_ONLY_OLLAMA_SECURITY=false
```

Comportamento:

```text
se PLEIADES_STRICT_LOCAL_OLLAMA=true:
    bloquear execução quando validação falhar

se PLEIADES_WARN_ONLY_OLLAMA_SECURITY=true:
    exibir aviso, mas permitir execução em modo demo
```

Default seguro:

```text
PLEIADES_STRICT_LOCAL_OLLAMA=true
PLEIADES_WARN_ONLY_OLLAMA_SECURITY=false
```

## Verificação do processo dono da porta

O Node deve tentar identificar o processo escutando na porta do Ollama.

Aceitar nomes:

```text
ollama
ollama.exe
```

Se possível, registrar metadado sanitizado:

```text
process_name
pid
binary_path
```

Não confiar cegamente nessa validação. Ela é controle auxiliar.

Se a verificação de processo não for suportada na plataforma, o Node deve:

- registrar `process_check_supported=false`;
- continuar validação pelos demais critérios;
- exibir aviso discreto na interface.

## Health check

Antes de enviar qualquer prompt real, executar:

```text
GET /api/tags
```

Validar:

- status HTTP 200;
- resposta JSON válida;
- presença de lista de modelos;
- ausência de erro grosseiro;
- latência dentro do timeout configurado.

## Resultado da validação

Criar estrutura interna como:

```json
{
  "ollama_url": "http://127.0.0.1:11434",
  "host_allowed": true,
  "loopback_only": true,
  "process_check_supported": true,
  "process_name": "ollama",
  "process_valid": true,
  "tags_endpoint_valid": true,
  "safe_to_use": true,
  "warnings": []
}
```

Persistir apenas metadados de segurança. Nunca persistir prompts, respostas ou payloads em claro salvo configuração explícita.

---

# Política de compartilhamento local de modelos no Node

O Node NÃO deve compartilhar automaticamente todos os modelos locais.

Implementar whitelist local.

Variáveis:

```text
PLEIADES_SHARE_ALL_MODELS=false
PLEIADES_ALLOWED_MODELS=
```

## Regras

```text
se PLEIADES_SHARE_ALL_MODELS=false:
    registrar apenas modelos listados em PLEIADES_ALLOWED_MODELS

se PLEIADES_SHARE_ALL_MODELS=true:
    registrar todos os modelos disponíveis no Ollama
```

A configuração deve poder ser alterada pela interface desktop local na v0.2.

Na v0.1, a configuração deve ser via arquivo e/ou variável de ambiente.

Salvar inicialmente em:

```text
~/.pleiades/node-config.json
```

Se o orquestrador solicitar modelo não autorizado localmente:

```text
Modelo não autorizado neste nodo.
```

## Relação com whitelist central

A whitelist local do Node não substitui a whitelist central.

Um modelo compartilhado localmente pode continuar indisponível pela API caso não esteja aprovado centralmente.

Um modelo aprovado centralmente pode continuar indisponível se nenhum Node active e seguro o compartilhar.

---

# Interface desktop do Node

> Revisado em 2026-05-15: toda esta seção pertence à v0.2.

Criar interface local com seções:

## Status

Mostrar:

- Node name;
- status da conexão com PLEIADES API;
- status do Ollama;
- última sincronização;
- compartilhamento ativo/inativo;
- status da Application API Key do Prompt Console.

## Prompt Console

Tela para prompts básicos.

Objetivos:

- testar funcionamento da plataforma;
- testar modelos disponíveis pela API central;
- validar autenticação por Application API Key;
- preparar evolução futura para harness local de apoio técnico.

Mostrar:

- status da chave do console;
- application_id do console;
- key_prefix da chave;
- botão “Criar/Regenerar chave do console”;
- modelos disponíveis pela API central;
- campo de prompt;
- upload opcional de arquivo pequeno;
- botão enviar;
- resposta;
- job_id;
- Node executor;
- latência;
- indicação se execução ocorreu no próprio Node ou em outro Node.

Regras:

- usar Application API Key do Prompt Console;
- nunca usar `PLEIADES_NODE_TOKEN` para inferência;
- listar modelos via `GET /models`;
- enviar prompts via `/chat` ou `/v1/chat/completions`;
- consultar jobs via `/jobs`;
- respeitar `REDACTED`;
- não chamar Ollama diretamente.

## Modelos locais

Mostrar:

- modelos detectados;
- checkbox para compartilhar modelos;
- botão salvar configuração;
- botão atualizar lista;
- coluna indicando se o modelo é permitido pelo servidor;
- coluna indicando se o modelo ficará efetivamente disponível para inferência.

Tabela sugerida:

```text
Modelo local | Compartilhar neste Node | Permitido pelo servidor | Usável pelo PLEIADES
```

Regras:

```text
Usável pelo PLEIADES = compartilhado neste Node AND permitido pelo servidor AND Node seguro
```

Mensagens sugeridas:

```text
Este modelo está disponível localmente, mas ainda não está aprovado pelo servidor PLEIADES. Ele não será usado para inferência remota.
```

```text
Este modelo é permitido pelo servidor, mas não está compartilhado neste Node.
```

```text
Este modelo está compartilhado localmente e permitido pelo servidor. Ele pode ser usado pelo PLEIADES se o Node estiver ativo e seguro.
```

## Segurança do Ollama local

Mostrar:

- URL configurada do Ollama;
- se host é permitido;
- se está em loopback;
- se há exposição em rede;
- nome do processo dono da porta, quando disponível;
- resultado do health check;
- status final: seguro / inseguro / aviso;
- botão “Revalidar Ollama”.

Estados visuais:

```text
Seguro:
Ollama validado em 127.0.0.1. Execução habilitada.

Aviso:
Não foi possível validar completamente o processo local. Execução permitida apenas em modo demo ou conforme configuração.

Inseguro:
Ollama exposto fora do loopback ou endpoint inválido. Execução bloqueada.
```

## Privacidade e depuração

Mostrar:

- se prompts são armazenados;
- se respostas são armazenadas;
- se texto extraído de arquivos é armazenado;
- se payload bruto é armazenado;
- se prompts aparecem em logs;
- se respostas aparecem em logs;
- se prompts podem ser exibidos na UI;
- se respostas podem ser exibidas na UI;
- TTL dos payloads;
- modo debug ativo/inativo.

## Jobs

Mostrar metadados sempre:

- job_id;
- application_id;
- application_type;
- modelo usado;
- duração;
- status;
- erro sanitizado.

Mostrar colunas sensíveis sempre, mas com conteúdo conforme configuração:

```text
prompt
response
file_text
raw_payload
```

Se display estiver desabilitado, mostrar:

```text
REDACTED
```

---

# Configuração do Node

Exemplo de `~/.pleiades/node-config.json`:

```json
{
  "node_name": "pleiades-node-a",
  "pleiades_api_url": "http://localhost:8000",
  "ollama_url": "http://127.0.0.1:11434",
  "local_api_bind": "127.0.0.1",
  "local_api_port": 7842,
  "local_api_shared_secret": null,
  "share_all_models": false,
  "allowed_models": [],
  "node_console_application_id": null,
  "node_console_api_key": null,
  "node_console_api_key_prefix": null,
  "store_prompts": false,
  "store_responses": false,
  "store_file_text": false,
  "store_raw_payloads": false,
  "log_prompts": false,
  "log_responses": false,
  "log_file_text": false,
  "log_raw_payloads": false,
  "display_prompts": false,
  "display_responses": false,
  "display_file_text": false,
  "display_raw_payloads": false,
  "payload_ttl_seconds": 3600,
  "strict_local_ollama": true,
  "warn_only_ollama_security": false,
  "disable_env_proxy_for_ollama": true
}
```

Variáveis:

```text
PLEIADES_API_URL=http://localhost:8000
OLLAMA_URL=http://127.0.0.1:11434
NODE_NAME=
PLEIADES_NODE_TOKEN=

PLEIADES_SHARE_ALL_MODELS=false
PLEIADES_ALLOWED_MODELS=

PLEIADES_STORE_PROMPTS=false
PLEIADES_STORE_RESPONSES=false
PLEIADES_STORE_FILE_TEXT=false
PLEIADES_STORE_RAW_PAYLOADS=false

PLEIADES_LOG_PROMPTS=false
PLEIADES_LOG_RESPONSES=false
PLEIADES_LOG_FILE_TEXT=false
PLEIADES_LOG_RAW_PAYLOADS=false

PLEIADES_DISPLAY_PROMPTS=false
PLEIADES_DISPLAY_RESPONSES=false
PLEIADES_DISPLAY_FILE_TEXT=false
PLEIADES_DISPLAY_RAW_PAYLOADS=false

PLEIADES_PAYLOAD_TTL_SECONDS=3600
PLEIADES_DEBUG_STORE_PAYLOADS=false

PLEIADES_STRICT_LOCAL_OLLAMA=true
PLEIADES_WARN_ONLY_OLLAMA_SECURITY=false
PLEIADES_OLLAMA_TIMEOUT_SECONDS=120
PLEIADES_DISABLE_ENV_PROXY_FOR_OLLAMA=true
```

---

# `ollama_security.py`

Responsável por:

- validar URL do Ollama;
- rejeitar hosts não permitidos;
- verificar listeners da porta;
- verificar processo dono da porta, quando possível;
- executar health check;
- retornar relatório estruturado de segurança;
- impedir execução quando `safe_to_use=false` em modo estrito.

Usar `psutil` quando possível.

Se `psutil` não conseguir identificar o processo ou listeners em determinada plataforma, retornar warning sanitizado e continuar validações restantes.

---

# `server_model_policy.py`

No Node, criar módulo responsável por:

- consultar `/node/server-model-policy`;
- obter lista de modelos aprovados centralmente;
- cruzar modelos locais com modelos permitidos pelo servidor;
- informar a UI local;
- gerar lista de modelos efetivamente usáveis;
- não alterar automaticamente a whitelist local.

Regras:

- falha ao consultar política central não deve fazer Node aprovar modelos por conta própria;
- em caso de falha, marcar `server_policy_available=false`;
- se política central estiver indisponível, Node pode continuar registrado, mas não deve executar jobs até receber modelo específico validado pelo Orquestrador;
- Orquestrador continua sendo fonte de verdade sobre modelos disponíveis pela API.

---

# `prompt_console.py`

No Node, criar módulo responsável por:

- carregar Application API Key do console;
- solicitar criação/regeneração via `/node/console-key`;
- chamar `/models`;
- chamar `/chat` ou `/v1/chat/completions`;
- chamar `/jobs/{job_id}`;
- nunca usar Node Token em endpoints de inferência;
- aplicar política `REDACTED`;
- expor funções para a UI do desktop app.

Na v0.1, o módulo pode existir sem UI, mas a tela do Prompt Console só entra na v0.2.

---

# PLEIADES Observatory

> Revisado em 2026-05-15: todo Observatory pertence à v0.2.

Implementar em Streamlit.

## Autenticação do dashboard

Para a v0, o dashboard administrativo deve usar:

```text
PLEIADES_ADMIN_API_KEY
```

O dashboard deve chamar os endpoints administrativos usando essa chave.

Não exibir a Admin API Key na interface.

---

## Abas

### 1. Overview

Mostrar:

- status geral;
- nós ativos;
- jobs recentes;
- modelos disponíveis;
- modelos pendentes de aprovação;
- modelos aprovados sem Node ativo;
- latência média simples;
- modo de privacidade ativo;
- modo de depuração ativo;
- quantidade de nós seguros/inseguros;
- quantidade de aplicações ativas;
- quantidade de aplicações `node_console`;
- requisições por aplicação.

### 2. Applications & API Keys

Funcionalidades:

- listar aplicações cadastradas;
- cadastrar nova aplicação;
- ativar/desativar aplicação;
- editar descrição;
- editar limites simples:
  - `requests_per_minute`;
  - `max_concurrent_jobs`;
  - `max_payload_size_mb`;
- criar API Key para aplicação;
- revogar API Key;
- listar prefixos de chaves;
- mostrar último uso;
- mostrar data de criação;
- mostrar expiração;
- mostrar scopes;
- mostrar tipo da aplicação;
- mostrar Node vinculado, se `application_type=node_console`;
- copiar chave completa apenas no momento da criação.

Nunca mostrar novamente a chave completa depois da criação.

### 3. Model Governance

Funcionalidades:

- listar modelos detectados nos Nodes;
- listar modelos compartilhados localmente pelos Nodes;
- listar whitelist central;
- aprovar modelo detectado;
- adicionar modelo manualmente à whitelist central;
- bloquear/desabilitar modelo;
- editar display name;
- editar descrição;
- editar status;
- editar notas;
- editar limites por modelo;
- mostrar quantidade de Nodes que suportam cada modelo;
- mostrar quantidade de Nodes active e seguros para cada modelo;
- mostrar se modelo está disponível para inferência;
- mostrar alerta para modelo compartilhado por Node mas não aprovado centralmente;
- mostrar alerta para modelo aprovado centralmente mas sem Node active.

Estados:

```text
Available:
aprovado centralmente + suportado por Node active/seguro

Pending approval:
compartilhado por Node, mas não aprovado centralmente

Unavailable:
aprovado centralmente, mas sem Node active/seguro

Blocked:
bloqueado centralmente

Local only:
detectado no Node, mas não compartilhado localmente
```

### 4. Nodes

Tabela:

- hostname;
- CPU;
- RAM;
- GPU;
- VRAM;
- modelos locais detectados;
- modelos compartilhados localmente;
- modelos permitidos pelo servidor;
- modelos efetivamente usáveis;
- status do Prompt Console;
- application_id do Prompt Console;
- key_prefix do Prompt Console;
- local_api_url;
- estado active/stale/inactive;
- última atividade;
- status de segurança do Ollama;
- warnings sanitizados;
- política de storage/log/display.

### 5. Models

Mostrar apenas modelos disponíveis para inferência pela API.

Campos:

- modelo;
- display name;
- status central;
- limites por modelo;
- quantidade de nós active/seguros;
- quantidade total de nós que compartilham;
- disponibilidade.

Esta aba deve refletir exatamente o retorno de:

```text
GET /models
```

### 6. Prompt

Permitir:

- escolher aplicação demo ou usar chave configurada;
- escolher modelo;
- listar apenas modelos disponíveis pela API;
- escrever prompt;
- anexar arquivo;
- enviar requisição;
- visualizar resposta apenas para a sessão atual;
- visualizar nó executor;
- visualizar tempo de execução.

Regras:

- se `PLEIADES_DISPLAY_RESPONSES=false`, mostrar resposta como `REDACTED`;
- se `PLEIADES_DISPLAY_PROMPTS=false`, histórico mostra prompt como `REDACTED`;
- se display estiver habilitado, mostrar conteúdo real apenas para o owner/session autorizado;
- não enviar job para Node inseguro;
- não permitir seleção de modelo não disponível pela whitelist central.

### 7. Jobs

Mostrar:

- jobs recentes;
- application_id;
- api_key_id;
- application_type;
- linked_node_id;
- owner_id;
- system_id;
- session_id;
- status;
- duração;
- nó executor;
- erros sanitizados;
- prompt;
- response;
- file_text;
- raw_payload.

As colunas sensíveis devem aparecer sempre.

Conteúdo:

```text
se display correspondente=true e usuário autorizado:
    mostrar conteúdo real, se armazenado

caso contrário:
    mostrar REDACTED
```

Adicionar indicação visual no topo:

```text
Modo de exibição sensível:
Prompts: ON/OFF
Responses: ON/OFF
File text: ON/OFF
Raw payloads: ON/OFF
```

### 8. Usage by Application

Mostrar:

- jobs por aplicação;
- jobs por tipo de aplicação;
- jobs originados por Prompt Console;
- tokens ou caracteres estimados por aplicação;
- erros por aplicação;
- latência média;
- modelos usados;
- últimos usos por API Key;
- rate limits configurados;
- aplicações bloqueadas ou inativas.

---

# Upload de arquivos

Implementar suporte:

```text
.txt
.md
.csv
.pdf
.docx
```

Usar:

- pypdf;
- python-docx.

Sem OCR.

Regras:

- texto extraído não deve ser persistido em claro por padrão;
- texto extraído não deve aparecer em logs por padrão;
- campo `file_text` deve existir sempre;
- se `PLEIADES_STORE_FILE_TEXT=false`, gravar `REDACTED`;
- se `PLEIADES_LOG_FILE_TEXT=false`, logar `REDACTED`;
- se `PLEIADES_DISPLAY_FILE_TEXT=false`, exibir `REDACTED`;
- texto extraído só deve compor o prompt final da execução atual;
- erros de extração devem ser sanitizados;
- tamanho máximo de upload deve respeitar `max_payload_size_mb` da aplicação.

---

# Execução distribuída

> Revisado em 2026-05-15: v0.1 usa dispatch push HTTP.

PLEIADES Nodes devem subir separadamente.

O Node deve poder executar:

```bash
python -m pleiades_node.app.headless
```

ou script equivalente:

```bash
scripts/start-node.sh
```

Variáveis mínimas:

```text
PLEIADES_API_URL
OLLAMA_URL
NODE_NAME
PLEIADES_NODE_TOKEN
```

Ao iniciar, o Node deve:

1. carregar configuração;
2. validar Ollama local;
3. listar modelos locais;
4. aplicar whitelist local;
5. consultar whitelist central do servidor;
6. calcular modelos efetivamente usáveis;
7. subir local API com `POST /local/execute`;
8. registrar-se na API usando `PLEIADES_NODE_TOKEN`;
9. receber ou recuperar `local_api_shared_secret`;
10. obter ou criar Application API Key do Prompt Console;
11. iniciar heartbeat;
12. aceitar jobs apenas se `ollama_security.safe_to_use=true`;
13. aceitar jobs apenas para modelos compartilhados localmente;
14. aplicar política de storage/log/display;
15. redigir conteúdo sensível conforme configuração;
16. habilitar Prompt Console usando Application API Key própria na v0.2.

---

# Docker Compose

> Revisado em 2026-05-15: compose sobe servidor unificado e Redis; Node fica fora do compose.

O compose deve subir:

```text
Redis
PLEIADES Server
PLEIADES Observatory   # v0.2, atrás de profile
```

SQLite deve ser persistido via volume simples:

```text
./data:/data
```

O Ollama é pré-requisito local do Node, não necessariamente containerizado na v0.

O Node é instalado e executado fora do compose nas workstations.

## Profiles do compose

> Nova subseção (revisão 2026-05-15)

Para evitar que `docker compose up` na v0.1 tente buildar serviços ainda inexistentes, usar `profiles`:

```yaml
services:
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"

  pleiades-server:
    build: ./pleiades-server
    depends_on:
      - redis
    env_file: .env
    volumes:
      - ./data:/data
    ports:
      - "8000:8000"

  pleiades-observatory:
    build: ./pleiades-observatory
    depends_on:
      - pleiades-server
    env_file: .env
    ports:
      - "8501:8501"
    profiles: ["v0.2"]
```

Regras:

- v0.1: `docker compose up` sobe apenas `redis` e `pleiades-server`;
- v0.2: `docker compose --profile v0.2 up` adiciona `pleiades-observatory`;
- `pleiades-observatory/Dockerfile` pode ser criado vazio/stub na v0.1 (com `FROM python:3.11-slim` e um `CMD` placeholder) ou só ser introduzido na v0.2 — a IA implementadora deve preferir introduzir o serviço só quando houver código real, mantendo o `profiles` desde já para não quebrar quem rodar o compose v0.1.

---

# `.env.example`

Incluir:

```text
PLEIADES_ADMIN_API_KEY=demo-admin-key
PLEIADES_NODE_TOKEN=demo-node-token
PLEIADES_SERVER_SECRET=change-me
PLEIADES_AUTH_ENABLED=true

PLEIADES_DB_PATH=/data/pleiades.db

PLEIADES_CREATE_DEMO_APPLICATION=true
PLEIADES_DEMO_APPLICATION_NAME=dashboard-demo
PLEIADES_DEMO_APPLICATION_KEY=demo-application-key

PLEIADES_CREATE_DEMO_MODEL_WHITELIST=true
PLEIADES_DEMO_ALLOWED_MODELS=qwen2.5:14b,llama3.1:8b

PLEIADES_AUTO_CREATE_NODE_CONSOLE_APP=true
PLEIADES_NODE_CONSOLE_APP_PREFIX=pleiades-node-console

PLEIADES_API_URL=http://localhost:8000
OLLAMA_URL=http://127.0.0.1:11434
NODE_NAME=pleiades-node-local

PLEIADES_LOCAL_API_BIND=127.0.0.1
PLEIADES_LOCAL_API_PORT=7842

PLEIADES_HEARTBEAT_INTERVAL_SECONDS=15
PLEIADES_NODE_TIMEOUT_SECONDS=60
PLEIADES_NODE_HARD_TIMEOUT_SECONDS=300

PLEIADES_STORE_PROMPTS=false
PLEIADES_STORE_RESPONSES=false
PLEIADES_STORE_FILE_TEXT=false
PLEIADES_STORE_RAW_PAYLOADS=false

PLEIADES_LOG_PROMPTS=false
PLEIADES_LOG_RESPONSES=false
PLEIADES_LOG_FILE_TEXT=false
PLEIADES_LOG_RAW_PAYLOADS=false

PLEIADES_DISPLAY_PROMPTS=false
PLEIADES_DISPLAY_RESPONSES=false
PLEIADES_DISPLAY_FILE_TEXT=false
PLEIADES_DISPLAY_RAW_PAYLOADS=false

PLEIADES_PAYLOAD_TTL_SECONDS=3600
PLEIADES_DEBUG_STORE_PAYLOADS=false

PLEIADES_SHARE_ALL_MODELS=false
PLEIADES_ALLOWED_MODELS=

PLEIADES_STRICT_LOCAL_OLLAMA=true
PLEIADES_WARN_ONLY_OLLAMA_SECURITY=false
PLEIADES_OLLAMA_TIMEOUT_SECONDS=120
PLEIADES_DISABLE_ENV_PROXY_FOR_OLLAMA=true
```

---

# `.env.pilot.example`

Adicionar exemplo de piloto controlado:

```text
PLEIADES_ADMIN_API_KEY=demo-admin-key
PLEIADES_NODE_TOKEN=demo-node-token
PLEIADES_SERVER_SECRET=change-me
PLEIADES_AUTH_ENABLED=true

PLEIADES_DB_PATH=/data/pleiades.db

PLEIADES_CREATE_DEMO_APPLICATION=true
PLEIADES_DEMO_APPLICATION_NAME=dashboard-pilot
PLEIADES_DEMO_APPLICATION_KEY=demo-pilot-application-key

PLEIADES_CREATE_DEMO_MODEL_WHITELIST=true
PLEIADES_DEMO_ALLOWED_MODELS=qwen2.5:14b,llama3.1:8b,mistral:7b

PLEIADES_AUTO_CREATE_NODE_CONSOLE_APP=true
PLEIADES_NODE_CONSOLE_APP_PREFIX=pleiades-node-console

PLEIADES_API_URL=http://localhost:8000
OLLAMA_URL=http://127.0.0.1:11434
NODE_NAME=pleiades-node-pilot

PLEIADES_LOCAL_API_BIND=127.0.0.1
PLEIADES_LOCAL_API_PORT=7842

PLEIADES_HEARTBEAT_INTERVAL_SECONDS=15
PLEIADES_NODE_TIMEOUT_SECONDS=60
PLEIADES_NODE_HARD_TIMEOUT_SECONDS=300

PLEIADES_STORE_PROMPTS=true
PLEIADES_STORE_RESPONSES=true
PLEIADES_STORE_FILE_TEXT=true
PLEIADES_STORE_RAW_PAYLOADS=false

PLEIADES_LOG_PROMPTS=false
PLEIADES_LOG_RESPONSES=false
PLEIADES_LOG_FILE_TEXT=false
PLEIADES_LOG_RAW_PAYLOADS=false

PLEIADES_DISPLAY_PROMPTS=true
PLEIADES_DISPLAY_RESPONSES=true
PLEIADES_DISPLAY_FILE_TEXT=false
PLEIADES_DISPLAY_RAW_PAYLOADS=false

PLEIADES_PAYLOAD_TTL_SECONDS=3600
PLEIADES_DEBUG_STORE_PAYLOADS=true

PLEIADES_SHARE_ALL_MODELS=false
PLEIADES_ALLOWED_MODELS=

PLEIADES_STRICT_LOCAL_OLLAMA=true
PLEIADES_WARN_ONLY_OLLAMA_SECURITY=false
PLEIADES_OLLAMA_TIMEOUT_SECONDS=120
PLEIADES_DISABLE_ENV_PROXY_FOR_OLLAMA=true
```

---

# Criação automática de aplicação demo

Se:

```text
PLEIADES_CREATE_DEMO_APPLICATION=true
```

Então, no primeiro boot:

- criar aplicação demo se não existir;
- criar API Key demo se não existir;
- permitir uso imediato do dashboard.

Variáveis:

```text
PLEIADES_DEMO_APPLICATION_NAME=dashboard-demo
PLEIADES_DEMO_APPLICATION_KEY=demo-application-key
```

A chave demo pode ser gravada em hash como qualquer outra chave.

Não criar chave demo em produção.

---

# Criação automática de whitelist central demo

Se:

```text
PLEIADES_CREATE_DEMO_MODEL_WHITELIST=true
```

Então, no primeiro boot:

- ler `PLEIADES_DEMO_ALLOWED_MODELS`;
- criar entradas na whitelist central para esses modelos;
- marcar status como `approved`;
- marcar `is_enabled=true`;
- aplicar defaults de limites por modelo.

Variável:

```text
PLEIADES_DEMO_ALLOWED_MODELS=qwen2.5:14b,llama3.1:8b
```

Não aprovar automaticamente todos os modelos detectados pelos Nodes.

---

# CLI administrativa

> Nova seção (revisão 2026-05-15)

Para permitir administração na v0.1 sem dashboard, criar:

```text
pleiades-server/app/cli.py
```

Usar:

```text
typer
```

Adicionar `typer` ao `requirements.txt`.

Todos os comandos exigem:

```text
PLEIADES_ADMIN_API_KEY
```

no ambiente.

Comandos mínimos:

```text
pleiades app create --name siscrim --owner pf --system-id siscrim
pleiades app list
pleiades app revoke <application_id>
pleiades key create <application_id> --scopes chat:write,jobs:read,models:read,files:upload
pleiades key revoke <key_id>
pleiades model approve qwen2.5:14b --display "Qwen 2.5 14B"
pleiades model disable qwen2.5:14b
pleiades model list
pleiades node list
```

Regras:

- CLI deve usar os mesmos serviços internos do servidor ou chamar endpoints administrativos;
- nunca imprimir API Key em claro exceto no momento de criação;
- nunca imprimir `PLEIADES_ADMIN_API_KEY`;
- comandos devem retornar saída legível em texto;
- opção futura de JSON pode ficar documentada, mas não é obrigatória na v0.1.

---

# Testes

> Nova seção (revisão 2026-05-15)

Usar:

```text
pytest
```

Adicionar ao `requirements-dev.txt`:

```text
pytest
pytest-asyncio
httpx
fakeredis
```

Adicionar script:

```text
scripts/test.sh
```

Conteúdo:

```bash
pytest -v
```

Cobertura mínima em v0.1:

```text
tests/server/test_sanitizer.py
```

Deve testar:

- REDACTED em store;
- REDACTED em log;
- REDACTED em display;
- sanitização de erros.

```text
tests/server/test_api_keys.py
```

Deve testar:

- criação de API Key;
- hash HMAC-SHA256;
- prefixo;
- comparação em tempo constante;
- revogação.

```text
tests/server/test_auth.py
```

Deve testar:

- rejeição de Node Token em `/chat`;
- escopo correto por tipo de credencial;
- Application API Key aceita em `/chat`;
- Admin API Key aceita em endpoints administrativos.

```text
tests/server/test_model_governance.py
```

Deve testar:

- regra de disponibilidade;
- dual whitelist;
- modelo compartilhado localmente mas não aprovado centralmente;
- modelo aprovado centralmente mas sem Node active.

```text
tests/server/test_rate_limit.py
```

Deve testar:

- contador em janela de 60 segundos;
- bloqueio com `rate_limit_exceeded`.

```text
tests/node/test_ollama_security.py
```

Deve testar:

- rejeição de hosts não-loopback;
- rejeição de `0.0.0.0`;
- `trust_env=False`.

```text
tests/node/test_runtime_interface.py
```

Deve testar:

- mock de `LocalRuntime`;
- `executor.py` usando interface, não implementação concreta.

```text
tests/integration/test_dispatch.py
```

Deve testar:

- ciclo completo job → push → result;
- Node fake usando `httpx ASGITransport`;
- sem Redis real;
- sem Ollama real.

Regras:

- testes devem rodar sem precisar de Redis real;
- usar `fakeredis`;
- testes devem rodar sem Ollama real;
- mockar runtime;
- nenhuma API Key real deve aparecer nos logs de teste.

---

# README

Documentar:

- arquitetura;
- faseamento v0.1/v0.2/v0.3/v0.4;
- componentes;
- servidor unificado;
- execução;
- instalação do Ollama;
- configuração do Ollama em `127.0.0.1`;
- criação de modelos;
- subida do servidor;
- conexão de novos nós;
- Node headless v0.1;
- Node Desktop App v0.2;
- Prompt Console do Node v0.2;
- criação automática de Application API Key do Prompt Console;
- separação entre Node Token e Application API Key;
- dispatch push HTTP;
- `LocalRuntime`;
- `OllamaRuntime`;
- whitelist local de modelos no Node;
- whitelist central de modelos no Orquestrador/API;
- regra de disponibilidade de modelos;
- limites por modelo;
- política de sigilo;
- política de redação `REDACTED`;
- diferença entre armazenar, logar e exibir;
- configuração de modo piloto/debug;
- diferença entre Admin API Key, Node Token e Application API Key;
- como cadastrar uma aplicação usuária;
- como criar API Key;
- como revogar API Key;
- como usar uma API Key em requisições;
- como funciona o escopo;
- como jobs ficam vinculados a aplicações;
- como ativar aplicação demo;
- autenticação;
- validação de segurança do Ollama;
- testes;
- limitações da v0.

Exemplo de chamada:

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer demo-application-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen2.5:14b",
    "messages": [
      {"role": "user", "content": "Explique o PLEIADES em uma frase."}
    ],
    "session_id": "demo-session"
  }'
```

Exemplo incorreto:

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer demo-node-token" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen2.5:14b",
    "messages": [
      {"role": "user", "content": "Teste indevido com Node Token."}
    ]
  }'
```

Resultado esperado:

```json
{
  "error": "invalid_credential_type",
  "message": "Node Token não autoriza chamadas de inferência. Use uma Application API Key."
}
```

---

# SECURITY.md

Criar documento específico descrevendo:

- ameaças principais;
- decisões de sigilo;
- dados persistidos;
- dados redigidos;
- política de logs;
- política de display;
- autenticação v0;
- gestão de API Keys;
- separação entre Node Token e Application API Key;
- Application API Key automática do Prompt Console;
- governança central de modelos;
- segurança do canal Node ↔ Ollama;
- dispatch push HTTP;
- limites da v0.1;
- limitações conhecidas;
- recomendações para produção.

## Política REDACTED

Na configuração padrão, o PLEIADES mantém colunas e chaves para prompt, resposta, texto extraído e payload bruto, mas grava, loga e exibe o valor literal `REDACTED`.

Isso permite:

- schema estável;
- dashboard previsível;
- inspeção operacional segura;
- habilitação controlada de depuração em piloto;
- menor risco de vazamento acidental por logs ou banco.

A habilitação de conteúdo real deve ser feita por variáveis explícitas e separadas para armazenamento, logging e exibição.

## Gestão de API Keys

O PLEIADES separa credenciais administrativas, credenciais de nodos e credenciais de aplicações usuárias.

- `PLEIADES_ADMIN_API_KEY`: administração do servidor;
- `PLEIADES_NODE_TOKEN`: autenticação dos nodos de execução;
- Application API Keys: uso por aplicações consumidoras da API de inferência.

API Keys de aplicações não são armazenadas em claro. O banco guarda apenas hash e prefixo operacional. A chave completa é exibida apenas uma vez, no momento da criação.

Jobs são vinculados a:

```text
application_id
owner_id
system_id
session_id
api_key_id
application_type
linked_node_id
```

Isso permite isolamento lógico, auditoria e controle de uso por aplicação.

## Separação entre Node Token e Application API Key

O Node Token identifica capacidade operacional de execução.

A Application API Key identifica consumo de inferência.

Mesmo no app desktop do Node, o Prompt Console deve usar uma Application API Key própria.

Essa separação evita que uma credencial operacional de nodo seja usada como credencial consumidora, preservando:

- auditoria;
- escopos;
- revogação;
- rate limiting;
- investigação de abuso;
- evolução futura para autenticação institucional.

## Prompt Console do Node

O Prompt Console do Node é uma aplicação consumidora interna do tipo:

```text
application_type=node_console
```

Ele possui API Key própria criada automaticamente durante o registro do Node.

Essa chave deve ter apenas scopes:

```text
chat:write
jobs:read
models:read
files:upload
```

Ela não deve possuir escopos administrativos.

Na v0.1/v0.2, a chave fica em texto plano em `node-config.json`, protegida por permissões de filesystem. Isso é limitação conhecida da v0. Roadmap: keychain/Credential Manager/Secret Service.

## Governança de modelos

O PLEIADES utiliza dois níveis de autorização de modelos:

1. whitelist local do Node;
2. whitelist central do Orquestrador/API.

A whitelist local define o que cada workstation aceita compartilhar.

A whitelist central define o que a instituição autoriza expor pela API.

Um modelo só fica disponível para inferência se estiver aprovado centralmente e for suportado por pelo menos um Node active, seguro e que o compartilhe localmente.

Essa separação evita que modelos experimentais, privados, inseguros ou inadequados sejam expostos automaticamente a aplicações usuárias.

## Segurança do canal Server ↔ Node

Na v0.1, o servidor usa push HTTP para `POST /local/execute`.

Cada Node possui `local_api_shared_secret` gerado no registro.

Toda chamada de dispatch deve usar:

```text
Authorization: Bearer <local_api_shared_secret>
```

Limitação:
push HTTP pressupõe rede institucional em que o servidor alcança a workstation. Para WAN/NAT, usar futuro `PullQueueTransport`.

## Segurança do canal Node ↔ Ollama

Na v0, o PLEIADES Node usa Ollama como runtime local não autenticado. Por isso, o sistema não deve expor Ollama à rede.

Medidas da v0:

- uso obrigatório de `127.0.0.1` ou `::1`;
- rejeição de `0.0.0.0`, IPs de LAN, IPs públicos e hosts remotos;
- verificação de que a porta do Ollama escuta apenas em loopback;
- verificação auxiliar do processo dono da porta;
- health check em `/api/tags`;
- cliente HTTP sem proxy de ambiente;
- whitelist local de modelos;
- whitelist central de modelos;
- logs com conteúdo sensível redigido por padrão.

Limitação conhecida:

Essas medidas não protegem contra comprometimento total da estação ou adversário com privilégios administrativos completos. O objetivo da v0 é reduzir riscos óbvios, evitar exposição acidental do Ollama e criar uma base simples de segurança operacional.

Evolução futura:

- PLEIADES Local Gateway opcional;
- mTLS local;
- named pipe ou Unix domain socket;
- assinatura de jobs;
- cofre de segredos;
- hardening corporativo;
- criptografia ponta a ponta de payloads sensíveis;
- autenticação institucional;
- autorização por papéis.

---

# README_DEMO

> Revisado em 2026-05-15: demonstração final pertence à v0.3.

Criar roteiro demonstrável:

1. subir plano central;
2. subir múltiplos nós;
3. registrar modelos;
4. criar automaticamente Application API Key do Prompt Console;
5. visualizar dashboard;
6. demonstrar whitelist local de modelos;
7. demonstrar whitelist central de modelos;
8. demonstrar que `/models` só expõe modelos aprovados centralmente e suportados por Node active/seguro;
9. cadastrar aplicação demo;
10. gerar API Key para aplicação;
11. enviar prompt pelo dashboard;
12. enviar prompt pelo Prompt Console do Node;
13. enviar arquivo;
14. demonstrar colunas `prompt`, `response`, `file_text` e `raw_payload`;
15. demonstrar que essas colunas aparecem como `REDACTED` no modo padrão;
16. habilitar modo piloto;
17. demonstrar armazenamento/exibição de prompt e resposta;
18. demonstrar que logs continuam redigidos se `PLEIADES_LOG_PROMPTS=false`;
19. demonstrar observabilidade;
20. demonstrar arquitetura distribuída;
21. demonstrar segurança local do Ollama.

## Demonstração do Prompt Console do Node

1. iniciar PLEIADES Node;
2. confirmar registro usando Node Token;
3. confirmar criação automática da aplicação `pleiades-node-console-{node_name}`;
4. confirmar criação da Application API Key do console;
5. abrir aba Prompt Console;
6. listar modelos disponíveis via `/models`;
7. enviar prompt simples;
8. verificar job criado com `application_type=node_console`;
9. verificar `linked_node_id`;
10. verificar Node executor;
11. demonstrar que a execução pode ocorrer no próprio Node ou em outro Node;
12. tentar usar Node Token diretamente em `/chat`;
13. demonstrar erro `invalid_credential_type`.

## Demonstração de governança de modelos

1. iniciar Node com modelos locais;
2. configurar whitelist local no Node;
3. abrir dashboard `Model Governance`;
4. verificar modelos detectados;
5. aprovar centralmente apenas um subconjunto;
6. abrir `/models`;
7. confirmar que apenas modelos aprovados e suportados aparecem;
8. tentar chamar modelo compartilhado localmente, mas não aprovado centralmente;
9. demonstrar erro `model_not_authorized`;
10. desabilitar modelo aprovado;
11. demonstrar que ele desaparece de `/models`;
12. reabilitar modelo;
13. demonstrar disponibilidade novamente.

## Demonstração de aplicações e API Keys

1. abrir aba Applications & API Keys;
2. cadastrar aplicação `siscrim-demo`;
3. gerar API Key;
4. copiar a chave exibida uma única vez;
5. fazer request para `/v1/chat/completions` usando a chave;
6. verificar job vinculado à aplicação;
7. revogar chave;
8. repetir request;
9. demonstrar bloqueio;
10. criar nova chave;
11. demonstrar funcionamento novamente;
12. demonstrar rate limit básico.

## Demonstração de segurança local do Ollama

1. iniciar Ollama normalmente em `127.0.0.1:11434`;
2. abrir PLEIADES Node;
3. mostrar tela “Segurança do Ollama local”;
4. confirmar status seguro;
5. executar prompt com modelo autorizado;
6. alterar configuração para URL inválida ou host de rede;
7. demonstrar bloqueio;
8. restaurar `http://127.0.0.1:11434`;
9. demonstrar whitelist local de modelos.

## Demonstração REDACTED

1. iniciar com `.env.example`;
2. enviar prompt;
3. abrir aba Jobs;
4. confirmar que colunas sensíveis existem;
5. confirmar que valores são `REDACTED`;
6. consultar logs;
7. confirmar que campos existem, mas valores são `REDACTED`;
8. reiniciar com `.env.pilot.example`;
9. enviar novo prompt;
10. confirmar que prompt/resposta aparecem no dashboard;
11. confirmar que logs permanecem `REDACTED` se logging sensível estiver desabilitado.

---

# Scripts

Implementar scripts simples:

```text
scripts/start-server.sh
scripts/start-node.sh
scripts/stop.sh
scripts/test.sh
scripts/test-health.sh
scripts/test-models.sh
scripts/test-model-governance.sh
scripts/test-chat.sh
scripts/test-node-console.sh
scripts/test-ollama-security.sh
scripts/test-redaction.sh
scripts/test-api-keys.sh
```

## `test-ollama-security.sh`

Deve demonstrar, quando possível:

- Ollama em `127.0.0.1` aceito;
- URL `0.0.0.0` rejeitada;
- IP de LAN rejeitado;
- host remoto rejeitado;
- proxy de ambiente ignorado;
- resultado de `/api/tags`;
- relatório de segurança sanitizado.

## `test-redaction.sh`

Deve demonstrar:

- campos sensíveis existentes no JSON de job;
- `prompt=REDACTED` por padrão;
- `response=REDACTED` por padrão;
- `file_text=REDACTED` por padrão;
- `raw_payload=REDACTED` por padrão;
- logs com campos sensíveis redigidos;
- armazenamento real quando `PLEIADES_STORE_PROMPTS=true`;
- exibição real quando `PLEIADES_DISPLAY_PROMPTS=true`;
- logging real somente quando `PLEIADES_LOG_PROMPTS=true`.

## `test-api-keys.sh`

Deve demonstrar:

- criação de aplicação;
- criação de API Key;
- exibição da chave completa uma única vez;
- autenticação com Application API Key;
- criação de job vinculado a aplicação;
- listagem de jobs da aplicação;
- revogação da API Key;
- bloqueio após revogação;
- tentativa de consultar job de outra aplicação;
- bloqueio por escopo ou ownership;
- rate limiting simples.

## `test-model-governance.sh`

Deve demonstrar:

- Node reportando modelos locais;
- Node compartilhando apenas modelos da whitelist local;
- modelo compartilhado localmente, mas não aprovado centralmente;
- ausência desse modelo em `/models`;
- erro `model_not_authorized` ao tentar usá-lo;
- aprovação central do modelo;
- presença do modelo em `/models`, desde que haja Node active/seguro;
- desabilitação central do modelo;
- remoção do modelo de `/models`;
- dashboard exibindo modelos detectados, aprovados, pendentes e disponíveis.

## `test-node-console.sh`

Deve demonstrar:

- registro do Node com `PLEIADES_NODE_TOKEN`;
- criação automática de aplicação `node_console`;
- criação automática de Application API Key do Prompt Console;
- armazenamento local da chave no `node-config.json`;
- chamada `/models` usando a chave do console;
- chamada `/chat` usando a chave do console;
- criação de job com `application_type=node_console`;
- rejeição de `/chat` usando `PLEIADES_NODE_TOKEN`;
- regeneração da chave do console;
- revogação ou expiração simulada da chave anterior;
- funcionamento com a nova chave.

---

# Critérios de aceite

> Revisado em 2026-05-15: critérios redistribuídos entre v0.1, v0.2 e v0.3.

## v0.1 — Backbone

1. [v0.1] Servidor unificado roda como processo único expondo API, scheduler e dispatcher.
2. [v0.1] subir o plano central.
3. [v0.1] subir múltiplos PLEIADES Nodes headless.
4. [v0.1] detectar automaticamente modelos Ollama.
5. [v0.1] aplicar whitelist local de modelos no Node.
6. [v0.1] aplicar whitelist central de modelos no Orquestrador/API.
7. [v0.1] demonstrar que `/models` só retorna modelos aprovados centralmente e suportados por Node active/seguro.
8. [v0.1] demonstrar modelo compartilhado localmente, mas bloqueado centralmente.
9. [v0.1] demonstrar modelo aprovado centralmente, mas indisponível por ausência de Node active/seguro.
10. [v0.1] Dispatch push HTTP funciona com header `Authorization: Bearer <local_api_shared_secret>`.
11. [v0.1] Interface `JobTransport` está definida e `HttpPushTransport` é a implementação ativa.
12. [v0.1] `PullQueueTransport` existe como stub documentado.
13. [v0.1] `/v1/chat/completions` devolve resposta síncrona com long-poll interno.
14. [v0.1] `stream:true` é rejeitado com `streaming_not_supported`.
15. [v0.1] Cabeçalho `X-Pleiades-Async:true` devolve 202 com `job_id`.
16. [v0.1] `LocalRuntime` é interface; `OllamaRuntime` é a implementação ativa.
17. [v0.1] Banco SQLite é criado no startup se ausente, em `data/pleiades.db`.
18. [v0.1] Configuração por modelo (`max_input_chars`, `max_output_chars`, `default_timeout_seconds`) é respeitada.
19. [v0.1] Input maior que `max_input_chars` é rejeitado com `input_too_long`.
20. [v0.1] Estados de Node `active`/`stale`/`inactive` funcionam segundo timeouts configurados.
21. [v0.1] RQ executa retry com backoff 10/30/90s nas causas previstas; não retenta erros de validação.
22. [v0.1] Logs JSON estruturados via structlog.
23. [v0.1] Persistência da chave do Prompt Console em `~/.pleiades/node-config.json` com 0600 no POSIX.
24. [v0.1] CLI typer permite cadastrar aplicação, gerar API Key e aprovar modelo sem dashboard.
25. [v0.1] pytest cobre sanitizer, api_keys, auth, model_governance, rate_limit, ollama_security, runtime e um teste de integração de dispatch.
26. [v0.1] fakeredis e mocks de Ollama permitem rodar pytest sem dependências externas.
27. [v0.1] executar inferência remota.
28. [v0.1] visualizar jobs via API.
29. [v0.1] visualizar nós ativos via API.
30. [v0.1] demonstrar que campos sensíveis existem no schema.
31. [v0.1] demonstrar que prompt, resposta, texto de arquivo e payload aparecem como `REDACTED` por padrão.
32. [v0.1] demonstrar que logging sensível é independente do armazenamento e da exibição.
33. [v0.1] demonstrar que logs não exibem conteúdo sensível por padrão.
34. [v0.1] demonstrar arquitetura distribuída funcional.
35. [v0.1] demonstrar que o Node rejeita Ollama configurado em host diferente de `127.0.0.1` ou `::1`.
36. [v0.1] demonstrar que o Node bloqueia execução se detectar Ollama exposto em `0.0.0.0`.
37. [v0.1] demonstrar que o cliente HTTP do Node ignora proxies de ambiente ao chamar Ollama.
38. [v0.1] demonstrar que a falha de validação do Ollama aparece como erro sanitizado.
39. [v0.1] demonstrar que apenas modelos autorizados na whitelist local são registrados pelo Node.
40. [v0.1] demonstrar que apenas modelos autorizados na whitelist central são expostos pela API.
41. [v0.1] demonstrar que o orquestrador não envia jobs para Nodes inseguros.
42. [v0.1] demonstrar cadastro de aplicação usuária.
43. [v0.1] demonstrar geração de API Key para aplicação.
44. [v0.1] demonstrar que a API Key completa aparece apenas uma vez.
45. [v0.1] demonstrar que o banco armazena apenas hash e prefixo.
46. [v0.1] demonstrar request autenticado usando Application API Key.
47. [v0.1] demonstrar job vinculado a `application_id` e `api_key_id`.
48. [v0.1] demonstrar que aplicação só vê seus próprios jobs.
49. [v0.1] demonstrar revogação de API Key.
50. [v0.1] demonstrar bloqueio após revogação.
51. [v0.1] demonstrar separação entre Admin API Key, Node Token e Application API Key.
52. [v0.1] demonstrar rate limiting simples por aplicação.
53. [v0.1] demonstrar que o Node Token não é aceito em `/chat` nem `/v1/chat/completions`.
54. [v0.1] demonstrar criação automática de aplicação `node_console`.
55. [v0.1] demonstrar criação automática de API Key para o Prompt Console.
56. [v0.1] `POST /node/console-key` retorna Application API Key e cria aplicação `node_console`, comprovado por teste de integração
57. [v0.1] demonstrar `test-redaction.sh`.
58. [v0.1] demonstrar `test-api-keys.sh`.
59. [v0.1] demonstrar `test-model-governance.sh`.
60. [v0.1] demonstrar `test-node-console.sh`.

## v0.2 — Camada visual

61. [v0.2] demonstrar aba `Model Governance`.
62. [v0.2] enviar prompts via dashboard.
63. [v0.2] enviar prompts via Prompt Console do Node.
64. [v0.2] demonstrar tela de segurança do Ollama local no app desktop.
65. [v0.2] demonstrar Node Desktop App com telas de status, modelos e segurança.
66. [v0.2] demonstrar PLEIADES Observatory em Streamlit com abas principais.
67. [v0.2] demonstrar dashboard de Applications & API Keys.
68. [v0.2] demonstrar dashboard de Usage by Application.
69. [v0.2] demonstrar que o Prompt Console lista apenas modelos disponíveis pela API.
70. [v0.2] demonstrar que a execução do Prompt Console pode ocorrer no próprio Node ou em outro Node.
71. [v0.2] demonstrar que o Prompt Console usa Application API Key própria.

## v0.3 — Endurecimento e demonstração

72. [v0.3] demonstrar que prompts e respostas podem ser armazenados em modo piloto.
73. [v0.3] demonstrar que prompts e respostas podem ser exibidos no dashboard quando display estiver habilitado.
74. [v0.3] demonstrar `.env.example` seguro e `.env.pilot.example` para depuração controlada.
75. [v0.3] demonstrar scripts de demonstração.
76. [v0.3] demonstrar roteiro `README_DEMO.md` completo.
77. [v0.3] demonstrar política de retenção e TTL de payloads.
78. [v0.3] demonstrar `SECURITY.md` final.
79. [v0.3] demonstrar demonstração final ponta a ponta.

Prioridade máxima:
simplicidade, clareza, sigilo por padrão, governança central de modelos, separação correta de credenciais, mecânica distribuída implementável, depuração controlada e demo funcional rápida.
