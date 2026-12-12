# Outbound connections

Pleiades opens no connection to the internet unless the administrator configures it. This page lists what the upstream gateway (LiteLLM v1.113.2, see `gateway/UPSTREAM.md`) contacts on its own, how Pleiades turns each one off, and how to check that nothing leaves the host.

The connections the administrator configures on purpose are not covered here: the model runtimes reached through the workers, the SSO provider (`PLEIADES_SSO_ISSUER`), Rocket Web (`PLEIADES_ROCKET_WEB_URL`) and any logging callback or provider added to the gateway configuration.

## What the upstream gateway does on its own

Found by reading the proxy (`gateway/litellm/`) and the panel (`gateway/litellm/ui/litellm-dashboard/`) on 2026-12-12.

| Feature | Destination | When | Pleiades default |
| --- | --- | --- | --- |
| Model price and context map | `raw.githubusercontent.com/BerriAI/litellm/.../model_prices_and_context_window.json` | Import of the gateway package, then on reload | Bundled copy (`LITELLM_LOCAL_MODEL_COST_MAP=True`, `LITELLM_OFFLINE_MODE=true`) |
| Anthropic beta headers, auto-router presets, policy templates | `raw.githubusercontent.com/BerriAI/litellm/...` | Start and first use | Bundled copies (`LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS`, `LITELLM_LOCAL_AUTOROUTER_PRESETS`, `LITELLM_LOCAL_POLICY_TEMPLATES`, offline mode) |
| Blog posts ("What's new" card, update feed, blog menu) | `docs.litellm.ai/blog/rss.xml`, served to the panel by `/public/litellm_blog_posts` | Panel home page and notification bell | Bundled copy (`LITELLM_LOCAL_BLOG_POSTS=True`). The panel no longer shows or requests them. |
| Latest release check | `api.github.com/repos/BerriAI/litellm/releases`, `docs.litellm.ai/release_notes` | Background task of the proxy and notification bell | Off (`LITELLM_DISABLE_LATEST_RELEASE_CHECK=true`, offline mode) |
| Usage telemetry of the proxy and the panel ("Telemetry" page, `/telemetry/*`, `POST /telemetry/ui_events`) | Local table or `LITELLM_TELEMETRY_ENDPOINT` | Only when a destination and groups are chosen | Vetoed (`LITELLM_TELEMETRY_DISABLED=true`). The Telemetry page and its banner are removed from the panel. |
| Password breach check | `api.pwnedpasswords.com` (k-anonymity range API) | Password change | Off (offline mode). The panel signs in through SSO only. |
| Euro reference exchange rates | `www.ecb.europa.eu` | Spend reports in other currencies | Off (offline mode) |
| Codex model catalog | `raw.githubusercontent.com/openai/codex/...` | Codex clients asking for `/v1/models` | Bundled copy (offline mode) |
| Tokenizers | `huggingface.co` | First token count for some models | Bundled tokenizers only (offline mode, `HF_HUB_OFFLINE=1`) |
| Enterprise license check | `license.litellm.ai` | Only when `LITELLM_LICENSE` is set | Never set by Pleiades |
| Prisma update check | Prisma checkpoint service | Migrations at start | Off (`CHECKPOINT_DISABLE=1`, `PRISMA_HIDE_UPDATE_MESSAGE=1`) |
| Next.js build telemetry | Vercel | Image build only | Off (`NEXT_TELEMETRY_DISABLED=1` in `deploy/Dockerfile.gateway`) |

The panel has no analytics script (PostHog, Segment, Google Analytics or similar). Its links to the upstream documentation, community chat, repositories, sales and scheduling pages point to the local Documentation screen (`/ui/documentation`) instead.

## How the defaults are applied

`server/egress.py` sets the variables of the table before the gateway package is imported (`server/boot.py`, the entry point of the image). A variable is only set when it is absent, so an explicit value in `deploy/.env` wins and the gateway logs `outbound connections allowed by the administrator: <names>` at start. For example, `LITELLM_OFFLINE_MODE=false` and `LITELLM_LOCAL_MODEL_COST_MAP=False` bring back the remote price map.

## Checks

- `scripts/scan-panel-egress.py` fails when the built panel refers to a telemetry, analytics or upstream service host. It runs in `tests/unit/test_panel_egress.py` (build output and image) and as a step of `deploy/Dockerfile.gateway`, which fails the image build.
- `scripts/localize-panel-links.py` rewrites the upstream links of the dashboard sources to `/ui/documentation`. Run it after each upstream update (`--check` fails when a file would change).

To confirm on a running stack that the gateway opens nothing at start and while the panel is used, cut the external route of the gateway container and use the panel:

```sh
# The gateway keeps its own network (proxy, PostgreSQL); only the route to the internet is removed.
docker run --rm --net container:pleiades-gateway --cap-add NET_ADMIN nicolaka/netshoot ip route del default
docker restart pleiades-gateway   # start without a default route, then sign in to the panel at https://localhost:4443
docker logs pleiades-gateway 2>&1 | grep -iE "fetch|timed out|unreachable|connect"
```

With the defaults above the gateway starts healthy and the panel works with no route to the internet. Restarting the container restores the route, because Docker rebuilds the network namespace.
