# PLEIADES v0

Protótipo funcional para governança distribuída de inferência institucional usando LLMs executados em workstations distribuídas.

## v0.1 Backbone

O backbone implementado inclui PLEIADES Server unificado, Registry, Scheduler e Dispatcher no mesmo processo FastAPI, Node headless, SQLite em `data/pleiades.db`, autenticação separada por Admin API Key, Node Token e Application API Keys, dual whitelist de modelos e dispatch push HTTP para `POST /local/execute`.

## Executar

```bash
cp .env.example .env
docker compose up --build
```

Em outra workstation ou terminal com Ollama local:

```bash
cd pleiades-node
PLEIADES_API_URL=http://localhost:8000 \
PLEIADES_NODE_TOKEN=demo-node-token \
PLEIADES_ALLOWED_MODELS=qwen3.5:4b,llama3.2:3b,qwen3.5:9b,gpt-oss:20b,translategemma:12b,gemma4:e4b,gemma4:26b,granite3.3:8b,qwen3.6:35b \
python -m app.headless

PLEIADES_API_URL=http://192.0.2.10:8000 \
PLEIADES_NODE_TOKEN=1F32F9DD-4360-4E9E-B514-EF5EF7CADBD5 \
PLEIADES_ALLOWED_MODELS=qwen3.5:4b,llama3.2:3b,qwen3.5:9b,translategemma:4b,gemma3:latest,granite3.3:8b \
python -m app.headless

--VERSÃO 2026-06-16 workstation Dell
$env:PLEIADES_API_URL="http://192.0.2.10:8000"; $env:PLEIADES_NODE_TOKEN="1F32F9DD-4360-4E9E-B514-EF5EF7CADBD5"; $env:PLEIADES_LOCAL_API_BIND="0.0.0.0"; $env:PLEIADES_LOCAL_API_PORT="7842"; $env:PLEIADES_ALLOWED_MODELS="gemma4:26b,gpt-oss:120b,nemotron-3-super:120b,qwen3.6:35b,gpt-oss:20b,qwen3.5:9b,gemma4:12b,lfm2.5:8b;ornith:9b;ornith:35b"; $env:PLEIADES_LOCAL_API_URL="http://192.0.2.10:7842"; python -m app.headless
```

## API Key de aplicação

A aplicação demo é criada no primeiro boot quando `PLEIADES_CREATE_DEMO_APPLICATION=true`. A chave demo é armazenada apenas como HMAC-SHA256 no banco.

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer demo-application-key" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen2.5:14b","messages":[{"role":"user","content":"Explique o PLEIADES em uma frase."}],"session_id":"demo-session"}'
```

Usar `PLEIADES_NODE_TOKEN` em inferência retorna `invalid_credential_type`.

## Sigilo por padrão

As colunas `prompt`, `response`, `file_text`, `raw_payload`, `raw_request` e `raw_response` existem no schema. Por padrão, recebem o literal `REDACTED`. Armazenamento, logging e display são independentes por variáveis `PLEIADES_STORE_*`, `PLEIADES_LOG_*` e `PLEIADES_DISPLAY_*`.

## Governança de modelos

Um modelo só aparece em `GET /models` quando:

1. está aprovado na whitelist central;
2. é compartilhado pela whitelist local de pelo menos um Node;
3. o Node está active;
4. o Node é seguro;
5. o heartbeat é recente.

## CLI

```bash
cd pleiades-server
PLEIADES_ADMIN_API_KEY=demo-admin-key python -m app.cli app create --owner pf --system-id siscrim siscrim
PLEIADES_ADMIN_API_KEY=demo-admin-key python -m app.cli key create app-id
PLEIADES_ADMIN_API_KEY=demo-admin-key python -m app.cli model approve qwen2.5:14b --display "Qwen 2.5 14B"
```

## Testes

```bash
scripts/test.sh
```

Os testes usam mocks/ASGITransport e não exigem Redis ou Ollama reais.

## Limitações v0

Sem Alembic, sem SSE, sem gateway local obrigatório, sem IAM corporativo, sem balanceamento sofisticado. O Prompt Console e Observatory são v0.2; existem pontos de integração e dashboard Streamlit básico atrás do profile `v0.2`.
