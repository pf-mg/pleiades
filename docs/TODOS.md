# Pleiades: open work

Updated on 2026-12-14. What is already delivered is in [ROADMAP.md](ROADMAP.md) (Phase 3). Long-term items stay in the roadmap (Phase 4).

The previous inventory in this file listed the desktop harness backlog (F1 to F17, packaging, typecheck, documentation site). The harness left this repository and the desktop client is now Rocket, in its own repository, so those items were removed. They can be read in the Git history of this file.

## Workers and models

- [ ] **Owner manages the worker's models without the terminal.** Today the owner runs `ollama pull` or `ollama rm` and reinstalls the worker with `-Models`; a new model enters the catalog as `pending_approval` and an administrator approves it in the panel. Administrators can also set a worker's allocation in the panel. Missing: a worker CLI command (for example `pleiades-worker models list|add|remove`) and a screen in the Rocket clients that change the allocation of the owner's own worker through a client-port route that accepts only the owner's personal key, with audit. The allocation becomes the single source of what a worker serves; `-Models` stays only as a local limit.
- [ ] **Keep each model entirely in GPU memory.** The Windows installer should set `OLLAMA_MAX_LOADED_MODELS=1` on single-GPU machines, so Ollama unloads one model before loading the next (set by hand on the pilot machine for now). The worker should also read `ollama ps` and refuse jobs for a model that is not 100% on the GPU (`size_vram < size`), reporting it to the server, because a partial CPU offload makes answers very slow. The server already refuses allocations that do not fit the VRAM.
- [ ] **Pin vLLM processes to GPUs.** Managed `vllm serve` processes share all GPUs through `gpu_memory_utilization`. For the 4×H200 server, allow pinning a model to some GPUs (`CUDA_VISIBLE_DEVICES`). See [gpu-server-vllm-runbook.md](gpu-server-vllm-runbook.md).
- [ ] **Quality levels and multipliers.** Today the cluster serves one model with multiplier 1. Set levels and multipliers from the benchmarks when a second model joins, for example with the 4×H200 server.

## Gateway

- [ ] **Embeddings and audio transcription through workers.** Add `/v1/embeddings` and `/v1/audio/transcriptions`, served by workers (an Ollama embedding model, Whisper), so Rocket Web document search and voice commands use cluster models while Rocket Web keeps its offline mode.
- [ ] **Institutional identity provider.** Replace the temporary Keycloak, now on the pilot server, for the panel and Rocket Web. Only environment variables change. Then remove the Keycloak.
- [ ] **On-demand TLS limit.** Add an `ask` endpoint to the proxy's internal CA ([security-findings.md](security-findings.md)).
- [ ] **Optional tests.** Property tests for the queue, retries, quota windows, admission and Auto, and the panel E2E, listed as optional in the `pleiades-gateway` spec.

## Development

- [ ] **Local stack for the E2E scripts.** The development stack was removed from the maintainer machine. The `scripts/e2e-*.py` checks need it again: `docker compose up -d` in `deploy/` (see [deploy/README.md](../deploy/README.md)).
