/**
 * Real LM Studio adapter (node-only). Mirrors the security posture of the Ollama adapter
 * (`ollama.ts`): loopback-only host allowlist, models-endpoint validation, and the environment
 * proxy is never consulted (§6.2) — node:http against localhost ignores HTTP(S)_PROXY.
 *
 * LM Studio expõe uma API compatível com OpenAI em http://127.0.0.1:1234 por padrão
 * (https://lmstudio.ai/docs/app/api). O servidor pode exigir um token de API opcional
 * (enviado como `Authorization: Bearer <token>`); sem token configurado no LM Studio a API
 * aceita requisições sem autenticação. Inventário usa a REST API nativa `/api/v0/models`
 * (metadados mais ricos: context length, estado loaded) com fallback para `/v1/models`.
 *
 * Imported only by the Electron main process — never by the renderer/browser bundle.
 */
import http from 'node:http';
import { URL } from 'node:url';
import type { ModelEndpoint } from '@pleiades/contracts';

const ALLOWED_HOSTS = new Set(['127.0.0.1', '::1', 'localhost']);

export interface LmStudioSecurity {
  lmstudio_url: string;
  host_allowed: boolean;
  loopback_only: boolean;
  models_endpoint_valid: boolean;
  auth_required: boolean;
  safe_to_use: boolean;
  warnings: string[];
}

export interface ChatTurn {
  role: 'user' | 'assistant' | 'system';
  content: string;
}

/** Shape of `/api/v0/models` entries (REST API nativa, beta) e de `/v1/models` (OpenAI-compat). */
interface V0Model {
  id: string;
  type?: string; // 'llm' | 'embeddings' | 'vlm' | ...
  state?: string; // 'loaded' | 'not-loaded'
  max_context_length?: number;
  loaded_context_length?: number;
  capabilities?: string[];
}

export class LmStudioClient {
  private baseUrl: string;
  private apiKey: string | null;

  constructor(baseUrl = 'http://127.0.0.1:1234', apiKey: string | null = null) {
    this.baseUrl = baseUrl;
    this.apiKey = apiKey?.trim() || null;
  }

  /** Reconfigure in place (Settings UI) without recreating call sites. */
  configure(baseUrl: string, apiKey: string | null): void {
    this.baseUrl = baseUrl || 'http://127.0.0.1:1234';
    this.apiKey = apiKey?.trim() || null;
  }

  url(): string {
    return this.baseUrl;
  }

  hasApiKey(): boolean {
    return this.apiKey !== null;
  }

  private authHeaders(): Record<string, string> {
    return this.apiKey ? { Authorization: `Bearer ${this.apiKey}` } : {};
  }

  /** Security parity with the Ollama adapter: host allowlist + models validity, no env proxy. */
  async validateSecurity(timeoutMs = 4000): Promise<LmStudioSecurity> {
    const host = new URL(this.baseUrl).hostname;
    const warnings: string[] = [];
    const host_allowed = ALLOWED_HOSTS.has(host);
    if (!host_allowed) warnings.push('lmstudio_host_not_allowed');
    let models_endpoint_valid = false;
    let auth_required = false;
    if (host_allowed) {
      try {
        const body = await this.getJson<{ data?: unknown[] }>('/v1/models', timeoutMs);
        models_endpoint_valid = Array.isArray(body.data);
      } catch (err) {
        const msg = (err as Error).message;
        if (msg.includes('401') || msg.includes('403')) {
          auth_required = true;
          warnings.push('lmstudio_auth_required');
        } else {
          warnings.push(`models_check_failed:${(err as Error).name}`);
        }
      }
    }
    return {
      lmstudio_url: this.baseUrl,
      host_allowed,
      loopback_only: host_allowed,
      models_endpoint_valid,
      auth_required,
      safe_to_use: host_allowed && models_endpoint_valid,
      warnings,
    };
  }

  async listModels(): Promise<ModelEndpoint[]> {
    // REST nativa primeiro (metadados ricos); fallback para a rota OpenAI-compat.
    try {
      const body = await this.getJson<{ data?: V0Model[] }>('/api/v0/models', 5000);
      return (body.data ?? [])
        .filter((m) => m.type !== 'embeddings')
        .map((m) => toEndpoint(m));
    } catch {
      const body = await this.getJson<{ data?: { id: string }[] }>('/v1/models', 5000);
      return (body.data ?? []).map((m) => toEndpoint({ id: m.id }));
    }
  }

  /**
   * Stream a chat completion via `/v1/chat/completions` (SSE, OpenAI-compat). Calls `onToken`
   * for each delta and resolves with the full text. Multi-turn history is sent verbatim.
   */
  async chatStream(
    model: string,
    messages: ChatTurn[],
    onToken: (delta: string) => void,
    signal?: AbortSignal,
  ): Promise<string> {
    const payload = JSON.stringify({ model, messages, stream: true });
    return new Promise<string>((resolve, reject) => {
      const url = new URL('/v1/chat/completions', this.baseUrl);
      const req = http.request(
        url,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(payload),
            ...this.authHeaders(),
          },
        },
        (res) => {
          if (res.statusCode && res.statusCode >= 400) {
            res.resume();
            reject(
              new Error(
                res.statusCode === 401 || res.statusCode === 403
                  ? `LM Studio /v1/chat/completions ${res.statusCode} — token de API exigido ou inválido`
                  : `LM Studio /v1/chat/completions ${res.statusCode}`,
              ),
            );
            return;
          }
          let full = '';
          let buffer = '';
          res.setEncoding('utf8');
          res.on('data', (chunk: string) => {
            buffer += chunk;
            let nl: number;
            while ((nl = buffer.indexOf('\n')) >= 0) {
              const line = buffer.slice(0, nl).trim();
              buffer = buffer.slice(nl + 1);
              if (!line.startsWith('data:')) continue;
              const data = line.slice(5).trim();
              if (!data || data === '[DONE]') continue;
              try {
                const obj = JSON.parse(data) as {
                  choices?: { delta?: { content?: string } }[];
                  error?: { message?: string } | string;
                };
                if (obj.error) {
                  reject(new Error(typeof obj.error === 'string' ? obj.error : obj.error.message ?? 'erro do LM Studio'));
                  return;
                }
                const delta = obj.choices?.[0]?.delta?.content ?? '';
                if (delta) {
                  full += delta;
                  onToken(delta);
                }
              } catch {
                /* ignore partial/non-JSON line */
              }
            }
          });
          res.on('end', () => resolve(full));
          res.on('error', reject);
        },
      );
      req.on('error', reject);
      if (signal) {
        if (signal.aborted) req.destroy(new Error('aborted'));
        signal.addEventListener('abort', () => req.destroy(new Error('aborted')), { once: true });
      }
      req.write(payload);
      req.end();
    });
  }

  private getJson<T>(path: string, timeoutMs: number): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const url = new URL(path, this.baseUrl);
      const req = http.get(url, { headers: this.authHeaders() }, (res) => {
        if (res.statusCode && res.statusCode >= 400) {
          res.resume();
          reject(new Error(`HTTP ${res.statusCode}`));
          return;
        }
        let data = '';
        res.setEncoding('utf8');
        res.on('data', (c) => (data += c));
        res.on('end', () => {
          try {
            resolve(JSON.parse(data) as T);
          } catch (err) {
            reject(err as Error);
          }
        });
      });
      req.setTimeout(timeoutMs, () => req.destroy(new Error('timeout')));
      req.on('error', reject);
    });
  }
}

function toEndpoint(m: V0Model): ModelEndpoint {
  const caps = m.capabilities && m.capabilities.length > 0 ? m.capabilities : ['chat'];
  return {
    model_id: m.id,
    display_name: m.id,
    provider: 'local',
    runtime: 'lm_studio',
    inference_path: 'local_only',
    supports_streaming: true,
    available: true,
    shared_locally: true, // local models are usable locally; central approval is separate (RF-003)
    approved_centrally: false,
    blocked_reason: null,
    context_window: m.loaded_context_length ?? m.max_context_length ?? null,
    capabilities: caps.includes('chat') ? caps : [...caps, 'chat'],
    ...(m.state === 'loaded' ? { size_label: 'carregado' } : {}),
  };
}
