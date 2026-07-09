/**
 * Real Ollama adapter (node-only). Mirrors the security posture of the Python node
 * (`pleiades-node/app/ollama_security.py`): loopback-only host allowlist, `/api/tags`
 * validation, and — crucially — the environment proxy is never consulted (§6.2). We use
 * node:http directly against localhost, which does not honour HTTP(S)_PROXY env vars, so
 * credentials/proxy can't leak the way `httpx(trust_env=False)` guards against in Python.
 *
 * Imported only by the Electron main process — never by the renderer/browser bundle.
 */
import http from 'node:http';
import { URL } from 'node:url';
import type { ModelEndpoint } from '@pleiades/contracts';

const ALLOWED_HOSTS = new Set(['127.0.0.1', '::1', 'localhost']);

export interface OllamaSecurity {
  ollama_url: string;
  host_allowed: boolean;
  loopback_only: boolean;
  tags_endpoint_valid: boolean;
  safe_to_use: boolean;
  warnings: string[];
}

export interface ChatTurn {
  role: 'user' | 'assistant' | 'system';
  content: string;
  /**
   * F11 — imagens do turno em base64 (sem prefixo data:), no formato nativo do
   * `/api/chat` do Ollama. Só faz sentido em turnos de usuário com modelo de visão;
   * o payload segue verbatim, então o campo ausente não muda nada nos turnos comuns.
   */
  images?: string[];
}

interface TagModel {
  name: string;
  model: string;
  size?: number;
  details?: { parameter_size?: string; family?: string; context_length?: number };
  capabilities?: string[];
}

export class OllamaClient {
  private readonly baseUrl: string;

  constructor(baseUrl = 'http://127.0.0.1:11434') {
    this.baseUrl = baseUrl;
  }

  private get parsed(): URL {
    return new URL(this.baseUrl);
  }

  /** Security parity with ollama_security.py: host allowlist + tags validity, no env proxy. */
  async validateSecurity(timeoutMs = 4000): Promise<OllamaSecurity> {
    const host = this.parsed.hostname;
    const warnings: string[] = [];
    const host_allowed = ALLOWED_HOSTS.has(host);
    if (!host_allowed) warnings.push('ollama_host_not_allowed');
    let tags_endpoint_valid = false;
    if (host_allowed) {
      try {
        const body = await this.getJson<{ models?: unknown[] }>('/api/tags', timeoutMs);
        tags_endpoint_valid = Array.isArray(body.models);
      } catch (err) {
        warnings.push(`tags_check_failed:${(err as Error).name}`);
      }
    }
    return {
      ollama_url: this.baseUrl,
      host_allowed,
      loopback_only: host_allowed,
      tags_endpoint_valid,
      safe_to_use: host_allowed && tags_endpoint_valid,
      warnings,
    };
  }

  async listModels(): Promise<ModelEndpoint[]> {
    const body = await this.getJson<{ models?: TagModel[] }>('/api/tags', 5000);
    return (body.models ?? []).map((m) => toEndpoint(m));
  }

  /**
   * Stream a chat completion. Calls `onToken` for each delta and resolves with the full text.
   * Multi-turn history is sent verbatim (fixes the server's single-message behaviour, §6.1).
   */
  async chatStream(
    model: string,
    messages: ChatTurn[],
    onToken: (delta: string) => void,
    signal?: AbortSignal,
  ): Promise<string> {
    const payload = JSON.stringify({ model, messages, stream: true });
    return new Promise<string>((resolve, reject) => {
      const url = new URL('/api/chat', this.baseUrl);
      const req = http.request(
        url,
        { method: 'POST', headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) } },
        (res) => {
          if (res.statusCode && res.statusCode >= 400) {
            res.resume();
            reject(new Error(`ollama /api/chat ${res.statusCode}`));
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
              if (!line) continue;
              try {
                const obj = JSON.parse(line) as { message?: { content?: string }; done?: boolean; error?: string };
                if (obj.error) {
                  reject(new Error(obj.error));
                  return;
                }
                const delta = obj.message?.content ?? '';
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
      const req = http.get(url, (res) => {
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

function toEndpoint(m: TagModel): ModelEndpoint {
  const caps = m.capabilities ?? ['completion'];
  const ctx = m.details?.context_length ?? null;
  return {
    model_id: m.name,
    display_name: m.name,
    provider: 'local',
    runtime: 'ollama',
    inference_path: 'local_only',
    supports_streaming: true,
    available: true,
    shared_locally: true, // local models are usable locally; central approval is separate (RF-003)
    approved_centrally: false,
    blocked_reason: null,
    context_window: ctx,
    capabilities: caps.includes('tools') ? [...caps, 'chat'] : caps,
    ...(m.size ? { size_label: `${(m.size / 1e9).toFixed(1)} GB` } : {}),
  };
}
