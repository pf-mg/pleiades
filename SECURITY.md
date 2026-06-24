# PLEIADES Security

## REDACTED por padrão

Na configuração padrão, o PLEIADES mantém colunas para prompt, resposta, texto extraído e payload bruto, mas grava, loga e exibe o valor literal `REDACTED`. Conteúdo real só é habilitado por variáveis explícitas e separadas para armazenamento, logging e exibição.

## Credenciais

- `PLEIADES_ADMIN_API_KEY`: administração do servidor.
- `PLEIADES_NODE_TOKEN`: registro, heartbeat e resultado operacional de Nodes.
- Application API Keys: consumo da API de inferência.

Application API Keys não são armazenadas em claro. O banco guarda hash HMAC-SHA256 e prefixo operacional. A chave completa aparece apenas no momento de criação.

## Separação Node Token vs Application API Key

O Node Token nunca autoriza `/chat` ou `/v1/chat/completions`. Mesmo o Prompt Console do Node usa uma Application API Key própria, criada automaticamente via `POST /node/console-key`, com scopes de consumidor.

Na v0.1/v0.2, a chave do Prompt Console fica em `~/.pleiades/node-config.json` com permissão `0600` em POSIX. Isso é limitação conhecida; o roadmap prevê keychain/Credential Manager/Secret Service.

## Governança de modelos

O PLEIADES usa whitelist local do Node e whitelist central do servidor. Um modelo só fica disponível quando é aprovado centralmente e compartilhado por um Node active, seguro e com heartbeat recente.

## Server ↔ Node

Na v0.1, o servidor usa push HTTP para `POST /local/execute`. Cada Node recebe um `local_api_shared_secret` no registro e o servidor envia `Authorization: Bearer <local_api_shared_secret>`.

Essa estratégia pressupõe rede institucional em que o servidor alcança a workstation. WAN/NAT ficam para `PullQueueTransport` futuro.

## Node ↔ Ollama

O Node só aceita `OLLAMA_URL` em `127.0.0.1` ou `::1`, usa `httpx` com `trust_env=False`, verifica `/api/tags`, tenta validar listeners e processo via `psutil` e bloqueia execução quando o runtime não é seguro em modo estrito.

Essas medidas reduzem riscos óbvios e exposição acidental. Não protegem contra comprometimento total da workstation.
