# PLEIADES Demo

## URLs e credenciais

O `docker compose up --build` sobe o PLEIADES Server em `http://127.0.0.1:8000`.
As rotas administrativas e públicas documentadas abaixo devem ser chamadas nesse
servidor.

O Node headless iniciado com `scripts/start-node.sh` sobe sua API local em
`http://127.0.0.1:7842`. Essa porta é usada pelo Server para dispatch local e
expõe apenas endpoints do Node, como:

```bash
curl http://127.0.0.1:7842/health
```

Portanto, chamadas como `GET /admin/nodes` devem ir para `:8000`, não para
`:7842`. Se você chamar `/admin/nodes` no Node local, a resposta esperada é
`{"detail":"Not Found"}`.

Quando o Server roda em Docker e o Node roda diretamente no host, o Node deve
anunciar uma URL que seja alcançável de dentro do container:

```bash
PLEIADES_LOCAL_API_BIND=0.0.0.0 \
PLEIADES_LOCAL_API_URL=http://host.docker.internal:7842 \
python -m app.headless
```

`PLEIADES_LOCAL_API_BIND` define onde o Node escuta. `PLEIADES_LOCAL_API_URL`
define qual URL o Server registra e usa para chamar o Node. Se
`PLEIADES_LOCAL_API_URL` não for definida, o Node mantém o comportamento antigo
e anuncia `http://{PLEIADES_LOCAL_API_BIND}:{PLEIADES_LOCAL_API_PORT}`.

Use a Admin API Key para rotas `/admin/*`:

```bash
curl http://127.0.0.1:8000/admin/nodes \
  -H "Authorization: Bearer ${PLEIADES_ADMIN_API_KEY:-demo-admin-key}"
```

Use uma Application API Key para rotas de aplicação, como
`/v1/chat/completions`.

## Exemplos com curl

Defina a chave admin usada nos exemplos:

```bash
ADMIN="${PLEIADES_ADMIN_API_KEY:-demo-admin-key}"
```

Confirme os Nodes registrados:

```bash
curl http://127.0.0.1:8000/admin/nodes \
  -H "Authorization: Bearer $ADMIN"
```

Liste as aplicações existentes, incluindo aplicações criadas automaticamente:

```bash
curl http://127.0.0.1:8000/admin/applications \
  -H "Authorization: Bearer $ADMIN"
```

Crie uma aplicação para testes:

```bash
curl -X POST http://127.0.0.1:8000/admin/applications \
  -H "Authorization: Bearer $ADMIN" \
  -H "Content-Type: application/json" \
  -d '{"name":"siscrim-demo","owner_id":"pf","system_id":"siscrim"}'
```

A resposta traz o `application_id`. Use esse valor para criar uma Application
API Key:

```bash
APP_ID="app-xxxxxxxxxxxx"

curl -X POST "http://127.0.0.1:8000/admin/applications/$APP_ID/keys" \
  -H "Authorization: Bearer $ADMIN" \
  -H "Content-Type: application/json" \
  -d '{"scopes":"chat:write,jobs:read,models:read,files:upload"}'
```

A resposta desse POST traz a `api_key` em texto claro. Guarde esse valor para
chamar as rotas de aplicação:

```bash
APP_KEY="pld_live_..."
```

Veja os modelos detectados pelos Nodes:

```bash
curl http://127.0.0.1:8000/admin/models/detected \
  -H "Authorization: Bearer $ADMIN"
```

Aprove um modelo na whitelist central. O `model_name` deve bater com um dos
modelos detectados e compartilhados pelo Node:

```bash
curl -X POST http://127.0.0.1:8000/admin/models/whitelist \
  -H "Authorization: Bearer $ADMIN" \
  -H "Content-Type: application/json" \
  -d '{
    "model_name": "qwen2.5:14b",
    "display_name": "Qwen 2.5 14B",
    "status": "approved",
    "is_enabled": true
  }'
```

Confirme os modelos disponíveis para aplicações:

```bash
curl http://127.0.0.1:8000/models \
  -H "Authorization: Bearer $APP_KEY"
```

Envie um prompt usando a Application API Key:

```bash
curl -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer $APP_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen2.5:14b",
    "messages": [
      {
        "role": "user",
        "content": "Explique o PLEIADES em uma frase."
      }
    ],
    "session_id": "demo-session"
  }'
```

Consulte jobs da aplicação:

```bash
curl http://127.0.0.1:8000/jobs \
  -H "Authorization: Bearer $APP_KEY"
```

## Roteiro

1. Suba o plano central com `docker compose up --build`.
2. Inicie um Node headless com `scripts/start-node.sh`.
3. Confirme registro em `GET http://127.0.0.1:8000/admin/nodes` com Admin API Key.
4. Confirme a criação automática da aplicação `pleiades-node-console-{node_name}` em `GET /admin/applications`.
5. Confirme modelos detectados em `GET /admin/models/detected`.
6. Aprove modelos com `POST /admin/models/whitelist` ou CLI.
7. Veja `GET /models` retornar apenas modelos aprovados centralmente e compartilhados por Node active/seguro.
8. Envie prompt com Application API Key para `/v1/chat/completions`.
9. Tente usar Node Token em `/chat` e observe `invalid_credential_type`.
10. Veja jobs em `GET /jobs` e confirme `prompt`, `response`, `file_text` e `raw_payload` como `REDACTED`.
11. Reinicie com `.env.pilot.example` para demonstrar armazenamento/display controlado de prompt e resposta.
12. Use `docker compose --profile v0.2 up` para abrir o Observatory básico em Streamlit.

Roteiros específicos ficam nos scripts `test-redaction.sh`, `test-api-keys.sh`, `test-model-governance.sh`, `test-node-console.sh` e `test-ollama-security.sh`.
