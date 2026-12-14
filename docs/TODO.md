# To do

Updated on 2026-12-14. Pleiades 1.0.0 runs on the pilot server, Rocket Web uses it as its model provider, and the first worker (Windows, Ollama) is connected. What is built is described in [architecture.md](architecture.md).

## Workers and models

- [ ] **Owner manages the worker's models without the terminal.** Today the owner runs `ollama pull`/`ollama rm` and reinstalls with `-Models`; a new model enters the catalog as `pending_approval` and an administrator approves it. Add a worker command (`models list|add|remove`) and a screen in the Rocket clients that change the allocation of the owner's own worker through a client-port route accepting only the owner's personal key, with audit. The allocation becomes the single source of what a worker serves.
- [ ] **Keep each model entirely in GPU memory.** Set `OLLAMA_MAX_LOADED_MODELS=1` from the Windows installer on single-GPU machines (set by hand on the pilot machine), and make the worker read `ollama ps` and refuse jobs for a model that is not 100% on the GPU.
- [ ] **Pin vLLM processes to GPUs** (`CUDA_VISIBLE_DEVICES` per model) for the multi-GPU server.
- [ ] **Connect the 4× H200 server** with vLLM when access is granted ([operations.md](operations.md#multi-gpu-server-with-vllm)).
- [ ] **Quality levels and multipliers.** One model with multiplier 1 today. Set them from the benchmarks when a second model joins.

## Gateway

- [ ] **Embeddings and audio transcription through workers** (`/v1/embeddings`, `/v1/audio/transcriptions`), so Rocket Web document search and voice use cluster models.
- [ ] **Institutional identity provider** for the panel and Rocket Web, then remove the temporary Keycloak.
- [ ] **On-demand TLS limit:** an `ask` endpoint for the proxy's internal CA.
- [ ] **Optional tests** of the `pleiades-gateway` spec (queue, retries, quota windows, admission, Auto, panel E2E).

## Rocket clients

The gateway side of each item already exists ([rocket-api-contract.md](rocket-api-contract.md)). They belong to the `rocket` repository.

- [ ] Rocket Desktop starts on `auto` and sends a stable `x-pleiades-session-id` per conversation.
- [ ] The model selector shows `pleiades.multiplier` and the quota (`GET /v1/pleiades/quota`).
- [ ] A "My GPU" group (`minha-gpu/<model>`) and a guided registration of the user's machine as a worker.
- [ ] A local direct mode with Ollama, clearly marked as outside Pleiades (no quota, no record).
- [ ] Own messages for `403 account_pending`, `429 quota_exceeded`/`quota_wait_timeout`, `503 own_worker_unavailable` and `503 identity_unavailable`.

## Later

- Local secrets in the operating system store; mTLS between components, signed jobs, a secret vault.
- Cost-center billing and per-application model profiles.
- Other runtimes: llama.cpp and LM Studio.
