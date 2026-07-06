/**
 * Real PLEIADES Server client (node-only). Implements the verified contract of the FastAPI
 * server (pleiades-server/app/main.py):
 *   POST /register          (Node Token)        → { node_id, local_api_shared_secret }
 *   POST /node/console-key  (Node Token)        → Application API Key (the node_console app)
 *   POST /heartbeat         (Node Token)        → { server_allowed_models }
 *   GET  /models            (Application Key)   → governed model list
 *   POST /chat              (Application Key)    → non-streaming job result
 *
 * Credential separation (§15.1): the Node Token only registers/heartbeats; inference uses the
 * Application API Key obtained via /node/console-key. As in §6.2, requests never consult the
 * environment proxy (we use node:http/https directly with no agent/proxy).
 *
 * Imported only by the Electron main process.
 */
import http from 'node:http';
import https from 'node:https';
import { URL } from 'node:url';

export interface ServerConfig {
  apiUrl: string;
  nodeToken: string;
}

export interface RegisterResult {
  node_id: string;
  local_api_shared_secret: string;
}
export interface ConsoleKeyResult {
  application_id: string;
  api_key_id: string;
  key_prefix: string;
  api_key: string | null;
  created: boolean;
}
export interface ServerChatResult {
  job_id: string;
  status: string;
  response: string;
  node_id: string | null;
  duration_ms: number | null;
}

export interface HealthCheckResult {
  ok: boolean;
  detail: string;
}

/**
 * Standalone `/health` probe, independent of `PleiadesServerClient` — used by the Settings UI's
 * "Testar" button, which must work before a Node Token is saved (health has no auth).
 */
export function pingHealth(apiUrl: string, timeoutMs = 8_000): Promise<HealthCheckResult> {
  return new Promise((resolve) => {
    let url: URL;
    try {
      url = new URL(apiUrl.replace(/\/$/, '') + '/health');
    } catch {
      resolve({ ok: false, detail: 'URL inválida' });
      return;
    }
    const lib = url.protocol === 'https:' ? https : http;
    const req = lib.request(url, { method: 'GET', headers: { Accept: 'application/json' } }, (res) => {
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (c) => (data += c));
      res.on('end', () => {
        if (res.statusCode !== 200) {
          resolve({ ok: false, detail: `HTTP ${res.statusCode ?? 0}: ${data.slice(0, 200)}` });
          return;
        }
        try {
          const body = JSON.parse(data) as { ok?: boolean; component?: string; version?: string };
          resolve({
            ok: body.ok === true,
            detail: body.ok === true
              ? `${body.component ?? 'servidor'} · v${body.version ?? '?'}`
              : `Resposta inesperada: ${data.slice(0, 200)}`,
          });
        } catch {
          resolve({ ok: false, detail: `Resposta não é JSON: ${data.slice(0, 200)}` });
        }
      });
    });
    req.setTimeout(timeoutMs, () => req.destroy(new Error('timeout')));
    req.on('error', (err) => resolve({ ok: false, detail: err.message }));
    req.end();
  });
}

export class PleiadesServerClient {
  private base: string;
  private nodeToken: string;

  constructor(cfg: ServerConfig) {
    this.base = cfg.apiUrl.replace(/\/$/, '');
    this.nodeToken = cfg.nodeToken;
  }

  async health(): Promise<boolean> {
    try {
      const r = await this.request('GET', '/health');
      return r.status === 200;
    } catch {
      return false;
    }
  }

  register(nodeName: string, ollamaSafe: boolean, localApiUrl?: string): Promise<RegisterResult> {
    return this.json<RegisterResult>('POST', '/register', this.nodeToken, {
      node_name: nodeName,
      local_api_url: localApiUrl ?? null,
      ollama_security: { safe_to_use: ollamaSafe },
    });
  }

  consoleKey(nodeId: string, nodeName: string, regenerate = false): Promise<ConsoleKeyResult> {
    return this.json<ConsoleKeyResult>('POST', '/node/console-key', this.nodeToken, {
      node_id: nodeId,
      node_name: nodeName,
      regenerate,
    });
  }

  heartbeat(nodeId: string, localModels: string[], sharedModels: string[], ollamaSafe: boolean): Promise<{ ok: boolean; server_allowed_models: string[] }> {
    return this.json('POST', '/heartbeat', this.nodeToken, {
      node_id: nodeId,
      local_models: localModels,
      locally_shared_models: sharedModels,
      ollama_security: { safe_to_use: ollamaSafe },
    });
  }

  /** Tolerant of either `{ data: [...] }` or a bare `[...]` response shape. */
  async listModels(appKey: string): Promise<{ data: { model: string; display_name?: string; context_window_hint?: number }[] }> {
    const res = await this.json<unknown>('GET', '/models', appKey);
    if (Array.isArray(res)) return { data: res as { model: string }[] };
    return res as { data: { model: string; display_name?: string; context_window_hint?: number }[] };
  }

  /** Non-streaming governed inference (§10A): blocks until the node returns the job result. */
  chat(
    appKey: string,
    model: string,
    messages: { role: string; content: string }[],
    sessionId?: string,
    signal?: AbortSignal,
  ): Promise<ServerChatResult> {
    return this.json<ServerChatResult>('POST', '/chat', appKey, { model, messages, session_id: sessionId }, 180_000, signal);
  }

  private json<T>(method: string, path: string, token: string, body?: unknown, timeoutMs = 15_000, signal?: AbortSignal): Promise<T> {
    return this.request(method, path, token, body, timeoutMs, signal).then((r) => {
      if (r.status >= 400) {
        let detail = r.text;
        try {
          detail = JSON.stringify((JSON.parse(r.text) as { detail?: unknown }).detail ?? r.text);
        } catch {
          /* keep raw */
        }
        throw new Error(`${method} ${path} → ${r.status}: ${detail}`);
      }
      return JSON.parse(r.text) as T;
    });
  }

  private request(
    method: string,
    path: string,
    token?: string,
    body?: unknown,
    timeoutMs = 15_000,
    signal?: AbortSignal,
  ): Promise<{ status: number; text: string }> {
    const url = new URL(this.base + path);
    const isHttps = url.protocol === 'https:';
    const lib = isHttps ? https : http;
    const payload = body !== undefined ? JSON.stringify(body) : undefined;
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (payload) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = String(Buffer.byteLength(payload));
    }
    return new Promise((resolve, reject) => {
      const req = lib.request(url, { method, headers }, (res) => {
        let data = '';
        res.setEncoding('utf8');
        res.on('data', (c) => (data += c));
        res.on('end', () => resolve({ status: res.statusCode ?? 0, text: data }));
      });
      req.setTimeout(timeoutMs, () => req.destroy(new Error('timeout')));
      req.on('error', reject);
      if (signal) {
        if (signal.aborted) req.destroy(new Error('aborted'));
        signal.addEventListener('abort', () => req.destroy(new Error('aborted')), { once: true });
      }
      if (payload) req.write(payload);
      req.end();
    });
  }
}
