# Rocket Web setup

Rocket Web (the Open WebUI v0.6.5 fork in the `rocket-web` repository) uses Pleiades as an OpenAI-compatible provider. It calls the client port (4000) with one service key and forwards the e-mail of the signed-in user in a header. Pleiades counts usage and quotas against that e-mail (Requirements 18.1, 18.2 and 18.5).

The routes, error codes and response fields Rocket Web relies on are in [rocket-api-contract.md](rocket-api-contract.md).

## Rocket Web variables

Set these in the `.env` of Rocket Web:

| Variable | Value | Why |
| --- | --- | --- |
| `OPENAI_API_BASE_URL` | `http://<pleiades-host>:4000/v1` | Client port of the gateway. The worker port (4001) and the admin port (4443) answer 404 to the client routes. |
| `OPENAI_API_KEY` | The service key, the same value as `PLEIADES_ROCKET_WEB_SERVICE_KEY` in `deploy/.env` of Pleiades | Rocket Web sends it as `Authorization: Bearer <key>` on every model call. |
| `ENABLE_FORWARD_USER_INFO_HEADERS` | `true` | Rocket Web then sends `X-OpenWebUI-User-Email`, `-Name`, `-Id` and `-Role`. Pleiades reads only the e-mail. Without the header, a request with the service key is refused with `403 forbidden_origin`. |
| `DEFAULT_MODELS` | `auto` | New chats start on the Auto model, which picks a real model for each request. `auto` is always the first item of `GET /v1/models`. |
| `BYPASS_MODEL_ACCESS_CONTROL` | `true` | Without it, Open WebUI hides from a regular user every model that an admin has not saved with access for that user, so the selector of a user is empty even though the gateway returned the list (verified by `scripts/e2e-rocket-clients.py`). Pleiades already decides which models a person may use, so Rocket Web should list what the gateway returns. The alternative is to save each model with public access in the Rocket Web admin settings, which has to be repeated for every new model. |

Generate the service key once, for example with `python -c "import secrets; print(secrets.token_urlsafe(32))"`, and keep it only in the two `.env` files. Rotating it means changing both files and recreating both containers.

### Points to check in the Rocket Web deployment

- The `docker-compose.yaml` of Rocket Web passes `OPENAI_API_BASE_URL`, `OPENAI_API_KEY`, `ENABLE_FORWARD_USER_INFO_HEADERS`, `DEFAULT_MODELS` and `BYPASS_MODEL_ACCESS_CONTROL` (commits `92ac982`, `b8a666f` and `9f53190` of the `rocket-web` repository). Copy that file to the server together with the `.env` values.
- `OPENAI_API_BASE_URL`, `OPENAI_API_KEY` and `DEFAULT_MODELS` are persistent settings in Open WebUI (`ENABLE_PERSISTENT_CONFIG`, default `true`). After the first start, the values saved in the Rocket Web database win over the environment. To change them later, use the admin settings of Rocket Web (Connections for the OpenAI URL and key, the default model in the interface settings) or start once with `ENABLE_PERSISTENT_CONFIG=false`.
- `ENABLE_FORWARD_USER_INFO_HEADERS` is read only from the environment, so it always needs the compose entry.
- Disable other model connections that should not be offered (for example `ENABLE_OLLAMA_API=false`), so the model selector lists only what Pleiades offers to the user.

## Pleiades variables

Set these in `deploy/.env` of Pleiades (see `deploy/.env.example`):

| Variable | Value |
| --- | --- |
| `PLEIADES_ROCKET_WEB_SERVICE_KEY` | The same value as `OPENAI_API_KEY` of Rocket Web. |
| `PLEIADES_ROCKET_WEB_ADDRESSES` | Comma-separated IPs or CIDR ranges that Rocket Web connects from, as the gateway sees them. The service key is accepted only from these addresses. |
| `PLEIADES_ROCKET_WEB_URL` | Base URL of Rocket Web. Pleiades calls `GET /api/v1/rocket/key-status` there to validate the personal keys used by Rocket Desktop. |

When Rocket Web and Pleiades run on the same host and Rocket Web calls the published port, the source address the gateway sees is usually the gateway address of a Docker network, not the address of the host. `scripts/e2e-stack.py` finds it with `docker network inspect`. Confirm the value with the check below: a wrong address answers `403 forbidden_origin`.

On the pilot server Rocket Web (its own compose network) calls the published port of the gateway through the host address. The gateway then sees the address of the host side of the `pleiades` network (its gateway address, the first address of `PLEIADES_SUBNET`), so `PLEIADES_ROCKET_WEB_ADDRESSES` holds that one address. Find it with `docker network inspect pleiades`. Anything running on the server itself reaches the gateway from the same address, so the service key must stay secret on the host.

## Check

From the Rocket Web host, with the service key in `$KEY`:

```sh
curl -s http://<pleiades-host>:4000/v1/models \
  -H "Authorization: Bearer $KEY" \
  -H "X-OpenWebUI-User-Email: <user-email>"
```

The answer is `200` with `auto` first. A `403` with `forbidden_origin` means the address is not in `PLEIADES_ROCKET_WEB_ADDRESSES` or the e-mail header is missing. Then send one chat message in Rocket Web and check that the usage appears for that e-mail in the Quotas screen of the panel, or in `GET /v1/pleiades/quota` with the same headers.

The end-to-end check with both clients is `scripts/e2e-rocket-clients.py`. It starts a throwaway Rocket Web (own container, database and port) against the local gateway and the development Keycloak, then removes it. See the header of the script.
