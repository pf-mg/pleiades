/**
 * @pleiades/core — model inventory, governance and system status (MVP scaffold).
 *
 * The production target rewrites the Python node in TS: registration, heartbeat, dynamic
 * Ollama inventory, server/OpenShift inference clients — all with the environment proxy
 * disabled on sensitive calls and Ollama security parity (spec §6.2). Here the data is
 * seeded so the desktop UI can demonstrate dual-whitelist governance (RF-003) and the
 * inference-path indicators (§10A) end-to-end.
 */
import type { InferencePath, ModelEndpoint, SystemStatus } from '@pleiades/contracts';

export function inferencePathForProvider(provider: ModelEndpoint['provider']): InferencePath {
  switch (provider) {
    case 'local':
      return 'local_only';
    case 'pleiades_server':
      return 'pleiades_server';
    case 'openshift_ai':
      return 'openshift_ai';
    default:
      return 'pi_provider';
  }
}

/** Human traits of each inference path — drives the UI microcopy (§12A.2, RF-006). */
export const PATH_TRAITS: Record<
  InferencePath,
  { label: string; streams: boolean; offline: boolean; governed: boolean; external: boolean }
> = {
  local_only: { label: 'Local direto', streams: true, offline: true, governed: false, external: false },
  pleiades_server: { label: 'PLEIADES Server', streams: false, offline: false, governed: true, external: false },
  openshift_ai: { label: 'OpenShift AI', streams: false, offline: false, governed: true, external: false },
  pi_provider: { label: 'Provedor Pi', streams: true, offline: false, governed: false, external: true },
  // F16: `external` aqui é indicativo — a custódia real de um provedor OpenAI-compat é a zona
  // declarada (`zoneOf`), não uma constante da rota. Use zoneOf para qualquer decisão.
  openai_compat: { label: 'Servidor OpenAI-compat', streams: true, offline: false, governed: false, external: false },
};

export class ModelInventory {
  private models: ModelEndpoint[] = seedModels();

  list(): ModelEndpoint[] {
    return structuredClone(this.models);
  }

  /** Simulates a dynamic refresh (RF-002): occasionally surfaces a newly pulled local model. */
  refresh(): ModelEndpoint[] {
    if (!this.models.some((m) => m.model_id === 'gemma2:9b')) {
      this.models.push({
        model_id: 'gemma2:9b',
        display_name: 'gemma2:9b',
        provider: 'local',
        runtime: 'ollama',
        inference_path: 'local_only',
        supports_streaming: true,
        available: true,
        shared_locally: false,
        approved_centrally: false,
        blocked_reason: null,
        context_window: 8192,
        capabilities: ['chat'],
        size_label: '5.4 GB',
      });
    }
    return this.list();
  }
}

function seedModels(): ModelEndpoint[] {
  return [
    m('qwen2.5:14b', 'qwen2.5:14b', 'local', 'ollama', { stream: true, shared: true, approved: true, ctx: 32768, size: '9.0 GB', caps: ['chat', 'tools'] }),
    m('llama3.1:8b', 'llama3.1:8b', 'local', 'ollama', { stream: true, shared: true, approved: true, ctx: 131072, size: '4.7 GB', caps: ['chat', 'tools'] }),
    m('mistral-nemo:12b', 'mistral-nemo:12b', 'local', 'ollama', { stream: true, shared: true, approved: false, ctx: 1024000, size: '7.1 GB', caps: ['chat'] }),
    // F11 — modelo local com visão no preview, para exercitar colar imagem sem bloqueio.
    m('llava:13b', 'llava:13b', 'local', 'ollama', { stream: true, shared: true, approved: true, ctx: 32768, size: '8.0 GB', caps: ['chat', 'vision'] }),
    m('deepseek-r1:7b', 'deepseek-r1:7b', 'local', 'ollama', { stream: true, shared: false, approved: true, ctx: 65536, size: '4.7 GB', caps: ['chat', 'reasoning'] }),
    m('phi4:14b', 'phi4:14b', 'local', 'ollama', { stream: true, shared: false, approved: false, ctx: 16384, size: '9.1 GB', caps: ['chat'] }),
    m('uncensored-mix:8b', 'uncensored-mix:8b', 'local', 'ollama', { stream: true, shared: false, approved: false, ctx: 8192, size: '4.9 GB', blocked: 'Bloqueado por política central de conteúdo' }),
    m('PLEIADES-Forense-70B', 'PLEIADES Forense 70B', 'pleiades_server', 'pleiades', { stream: false, shared: true, approved: true, ctx: 32768, caps: ['chat', 'tools', 'long-context'] }),
    m('PLEIADES-Geral-32B', 'PLEIADES Geral 32B', 'pleiades_server', 'pleiades', { stream: false, shared: true, approved: true, ctx: 16384, caps: ['chat'] }),
    m('rhoai/llama-3.3-70b', 'RHOAI · Llama 3.3 70B', 'openshift_ai', 'openshift_ai', { stream: false, shared: true, approved: true, ctx: 65536, caps: ['chat', 'tools'] }),
    m('openai-codex/gpt-5.5', 'openai-codex · gpt-5.5', 'pi_authenticated_provider', 'pleiades', { stream: true, shared: true, approved: true, ctx: 200000, caps: ['chat', 'tools', 'vision'], external: true }),
    m('openai-codex/gpt-5.4', 'openai-codex · gpt-5.4', 'pi_authenticated_provider', 'pleiades', { stream: true, shared: true, approved: true, ctx: 200000, caps: ['chat', 'tools', 'vision'], external: true }),
    m('openai-codex/gpt-5.4-mini', 'openai-codex · gpt-5.4-mini', 'pi_authenticated_provider', 'pleiades', { stream: true, shared: true, approved: true, ctx: 128000, caps: ['chat', 'tools'], external: true }),
    // F16 — modelos servidos por um provedor OpenAI-compat configurado (id com namespace,
    // custódia declarada). Sob um projeto `local_strict` estes têm de aparecer bloqueados.
    {
      model_id: 'lab-inferencia::llama-3.3-70b',
      display_name: 'llama-3.3-70b · Laboratório · vLLM',
      provider: 'openai_compatible',
      runtime: 'vllm',
      inference_path: 'openai_compat',
      trust_zone: 'institutional',
      provider_id: 'lab-inferencia',
      supports_streaming: true,
      available: true,
      shared_locally: false,
      approved_centrally: false,
      blocked_reason: null,
      context_window: 65536,
      capabilities: ['chat', 'tools'],
    },
    {
      model_id: 'lab-inferencia::qwen2.5:14b',
      display_name: 'qwen2.5:14b · Laboratório · vLLM',
      provider: 'openai_compatible',
      runtime: 'vllm',
      inference_path: 'openai_compat',
      trust_zone: 'institutional',
      provider_id: 'lab-inferencia',
      supports_streaming: true,
      available: true,
      shared_locally: false,
      approved_centrally: false,
      blocked_reason: null,
      context_window: 32768,
      capabilities: ['chat'],
    },
  ];
}

function m(
  id: string,
  name: string,
  provider: ModelEndpoint['provider'],
  runtime: ModelEndpoint['runtime'],
  o: { stream: boolean; shared: boolean; approved: boolean; ctx?: number; size?: string; caps?: string[]; blocked?: string; external?: boolean },
): ModelEndpoint {
  const path = inferencePathForProvider(provider);
  return {
    model_id: id,
    display_name: name,
    provider,
    runtime,
    inference_path: path,
    supports_streaming: o.stream,
    available: !o.blocked,
    shared_locally: o.shared,
    approved_centrally: o.approved,
    blocked_reason: o.blocked ?? null,
    context_window: o.ctx ?? null,
    capabilities: o.caps ?? ['chat'],
    ...(o.size ? { size_label: o.size } : {}),
  };
}

export function seedSystemStatus(): SystemStatus {
  return {
    node: { state: 'active', node_id: 'nd_7f3a', detail: 'Registrado e enviando heartbeat' },
    server: {
      state: 'active',
      url: 'https://pleiades.interno:8443',
      detail: 'Conectado · whitelist sincronizada',
      node_token_configured: true,
      admin_token_configured: true,
    },
    openshift_ai: { state: 'unavailable', detail: 'Endpoint institucional não configurado' },
    ollama: { state: 'active', secure: true, detail: 'localhost:11434 · 6 modelos · origem verificada' },
    // F16 — o mock não configura provedores; o preview web exercita a lista vazia.
    providers: [],
    pi: { state: 'active', detail: 'Harness Pi ativo (RPC JSONL)' },
    offline: false,
  };
}
