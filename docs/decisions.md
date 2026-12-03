# Decisions

Short architecture decision records. Each has Context, Decision and Consequences.

## ADR 1: Patch over LiteLLM, not a fork

**Context.** The product needs budgets, billing, streaming and a model proxy. LiteLLM provides these. It lacks pull workers, idle-hardware quotas and job resume. A fork means carrying a large codebase, and part of it has a separate license.

**Decision.** Pleiades is a patch over a pinned upstream LiteLLM release. The repository holds no LiteLLM code. It uses official extension points first (custom auth, callbacks and hooks, custom providers, extra routes, configuration) and version-controlled patch files only as a last resort. The enterprise-licensed parts are not used.

**Consequences.** Each LiteLLM release needs revalidation and possibly a rebase. Internal APIs may change without notice. Some features may not fit the extension points and may need a service beside LiteLLM. Security fixes come from upstream, so the pinned version must be kept current. The Phase 2 evaluation confirms or changes this decision.

## ADR 2: Rocket web is a fork of Open WebUI v0.6.5

**Context.** The web chat needs the Rocket identity. Open WebUI licensing changed after v0.6.5 and added a branding clause that restricts replacing its name and logo for deployments above a user threshold.

**Decision.** Rocket web is based on Open WebUI v0.6.5, the last release before that clause, with the Rocket identity applied as an overlay on a pinned version. Credit to Open WebUI is kept.

**Consequences.** Security fixes made upstream after v0.6.5 must be reviewed and ported by hand. Moving to a newer release requires a new license check.

## ADR 3: Generic OIDC login, provider set by environment

**Context.** The identity provider differs between environments and may change.

**Decision.** Rocket web signs users in with a generic OIDC client. Issuer, client id, client secret and scopes come from environment variables. No provider is named in the code.

**Consequences.** Any compliant provider works. Deployments must supply the variables. Users are identified by the e-mail claim.

## ADR 4: Users are identified by e-mail and keys are personal

**Context.** Quotas must follow the person. A key that carries the quota can be bypassed by creating another key.

**Decision.** The user's e-mail is the identifier. The key is generated in Rocket web, pasted in Rocket desktop and validated by Pleiades through a Rocket web endpoint that returns the e-mail and role. Pleiades never stores or logs the key. It may keep a short-lived hash as a cache.

**Consequences.** If Rocket web is down, new key validations fail until the cache is warm or the service returns. Rocket web must allow the validation route for API keys. The key is as sensitive as a password.

## ADR 5: Allowed e-mail domains are set by an administrator in Rocket web

**Context.** Access must be limited to some e-mail domains, and that list changes over time.

**Decision.** An administrator configures the allowed domains in Rocket web. Pleiades may also check the domain as an optional second layer, set by environment.

**Consequences.** Rocket web is the main control. The second check in Pleiades protects against a misconfigured Rocket web, at the cost of one more setting.

## ADR 6: Operational and consumption credentials are separate

**Context.** The prototype showed that mixing credentials, for example an admin key stored in a browser to run chats, exposes the whole system.

**Decision.** Operational credentials (administrator access, worker credential) never authorize inference. Consumption credentials (personal keys) never authorize administration or worker actions. Chat clients never hold an administrator key.

**Consequences.** More credential types to issue and rotate. A leaked key limits the damage to its own role.

## ADR 7: Sensitive data is redacted by default

**Context.** Prompts, responses and file text can hold sensitive content. LiteLLM may write them to spend logs.

**Decision.** Prompts, responses, file text and raw payloads are redacted by default. Store, log and display are independent switches, all off by default. Debug or pilot modes are explicit and temporary. Payloads have a retention limit.

**Consequences.** Debugging needs an explicit switch. The Phase 2 report must show how to keep this default in LiteLLM.

## ADR 8: Model governance with a local and a central whitelist

**Context.** Owners of GPU machines decide what they share. Administrators decide what is allowed overall.

**Decision.** A model is available only when the worker's local list and the central list both allow it. A worker that cannot fetch the central policy runs no jobs.

**Consequences.** Two lists to keep in step. The dashboard must show why a model is unavailable.

## ADR 9: The v0 prototype is superseded

**Context.** The v0 prototype (single server, push to workers, SQLite, Redis in compose, Streamlit dashboard, one key per application) proved the credential and governance model. Its transport, storage and quota design do not scale to the target.

**Decision.** The prototype stays in the repository until Phase 3 replaces it. Gaps in it are listed in the roadmap and are not fixed in place. Its useful content was moved into the roadmap and these documents.

**Consequences.** The prototype is not a base for new features. Its tests and scripts are removed or rewritten with the code they cover.

## ADR 10: The public repository is neutral

**Context.** The repository is public. It must not expose real hosts, addresses, keys or the identity of any organization.

**Decision.** Documents and code use placeholders such as `<SERVER_IP>` and `<ADMIN_API_KEY>`. Real values live only in a local, git-ignored `.env`. A list of terms to avoid is kept locally outside the repository. A scanner script checks the working tree, paths, commit messages and commit trees against that list and against secret patterns. Commits and pushes happen only when the scanner reports nothing.

**Consequences.** Every change must pass the scanner. The terms list must be maintained by hand. The history of the old repository is not published. A new repository gets a single clean commit.

## ADR 11: Documents in `docs/` are the source of truth, specs are for work in progress

**Context.** Local specs are not versioned and are written in another language. Contributors cannot see them.

**Decision.** `docs/ROADMAP.md`, `docs/architecture.md` and `docs/decisions.md` (English, neutral) hold the plan, the design and the decisions. Local specs hold only work in progress. Finished specs move to a local archive. When a phase starts, a new and smaller spec is created for it.

**Consequences.** Plans and decisions must be updated in `docs/` when they change. Specs may be discarded without losing the project's knowledge.
