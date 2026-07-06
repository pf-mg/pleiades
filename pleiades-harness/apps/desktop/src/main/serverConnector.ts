/**
 * Manages the live connection to a PLEIADES Server: node registration, Application API Key
 * acquisition (the node_console flow, reimplemented in TS per §6/§14.1), periodic heartbeat
 * with the local model inventory, and governed (non-streaming) inference. Node status in the
 * UI reflects this connector. Imported only by the Electron main process.
 */
import type { ModelEndpoint } from '@pleiades/contracts';
import { PleiadesServerClient } from '@pleiades/core/server';
import { loadSettings, saveSettings, type HarnessSettings } from '@pleiades/project-store/settings';

export interface ConnectorStatus {
  configured: boolean;
  connected: boolean;
  url: string | null;
  node_id: string | null;
  detail: string;
  node_token_configured: boolean;
  admin_token_configured: boolean;
}

interface CatalogModel {
  model: string;
  display_name?: string;
  context_window_hint?: number;
}

export class ServerConnector {
  private settings: HarnessSettings;
  private client: PleiadesServerClient | null = null;
  private appKey: string | null = null;
  private nodeId: string | null = null;
  private allowedModels: string[] = [];
  private catalog: CatalogModel[] = [];
  private catalogError: string | null = null;
  private connected = false;
  private lastError: string | null = null;
  private hbTimer: ReturnType<typeof setInterval> | null = null;

  constructor() {
    this.settings = loadSettings();
    if (this.isConfigured()) {
      this.client = new PleiadesServerClient({ apiUrl: this.settings.apiUrl!, nodeToken: this.settings.nodeToken! });
      this.appKey = this.settings.applicationApiKey ?? null;
      this.nodeId = this.settings.nodeId ?? null;
    }
  }

  isConfigured(): boolean {
    return !!(this.settings.apiUrl && this.settings.nodeToken);
  }

  /**
   * Reconfigures the server URL, Node Token and/or admin token from the Settings UI. Empty
   * `nodeToken`/`adminToken` keep the previously stored ones (both fields are write-only and
   * left blank by default). Since the node registration and Application API Key are tied to the
   * old server, they're cleared so the next `connect()` re-registers against the new one from
   * scratch.
   */
  configure(apiUrl: string, nodeToken: string, adminToken: string): void {
    if (this.hbTimer) {
      clearInterval(this.hbTimer);
      this.hbTimer = null;
    }
    this.settings = saveSettings({
      apiUrl,
      nodeToken: nodeToken || this.settings.nodeToken,
      adminToken: adminToken || this.settings.adminToken,
      nodeId: undefined,
      applicationApiKey: undefined,
      applicationId: undefined,
    });
    this.client = this.isConfigured()
      ? new PleiadesServerClient({ apiUrl: this.settings.apiUrl!, nodeToken: this.settings.nodeToken! })
      : null;
    this.appKey = null;
    this.nodeId = null;
    this.allowedModels = [];
    this.catalog = [];
    this.catalogError = null;
    this.connected = false;
    this.lastError = null;
  }

  /** Refreshes the full governed model catalog via `GET /models` (admin-token auth). */
  async refreshCatalog(): Promise<void> {
    this.catalogError = null;
    if (!this.client) return;
    if (!this.settings.adminToken) {
      this.catalogError = 'Admin Token não configurado (Configurações → Servidor PLEIADES)';
      return;
    }
    try {
      const res = await this.client.listModels(this.settings.adminToken);
      this.catalog = res.data ?? [];
    } catch (err) {
      this.catalogError = (err as Error).message;
    }
  }

  /** Last `/models` fetch error (or null if the last attempt succeeded), independent of connect()'s lastError. */
  catalogStatus(): string | null {
    return this.catalogError;
  }

  /** Register the node and obtain (or reuse) the Application API Key. Idempotent. */
  async connect(nodeName: string, ollamaSafe: boolean, getLocalModels: () => string[]): Promise<void> {
    if (!this.client) return;
    try {
      if (!(await this.client.health())) throw new Error('servidor sem resposta');
      if (!this.nodeId) {
        const reg = await this.client.register(nodeName, ollamaSafe);
        this.nodeId = reg.node_id;
        saveSettings({ nodeId: reg.node_id });
      }
      if (!this.appKey) {
        // First acquisition returns the plaintext key; regenerate to be sure we hold it.
        const ck = await this.client.consoleKey(this.nodeId, nodeName, true);
        if (ck.api_key) {
          this.appKey = ck.api_key;
          saveSettings({ applicationApiKey: ck.api_key, applicationId: ck.application_id });
        }
      }
      const hb = await this.client.heartbeat(this.nodeId, getLocalModels(), getLocalModels(), ollamaSafe);
      this.allowedModels = hb.server_allowed_models ?? [];
      this.connected = true;
      this.lastError = null;
      this.startHeartbeat(nodeName, ollamaSafe, getLocalModels);
    } catch (err) {
      this.connected = false;
      this.lastError = (err as Error).message;
    }
  }

  private startHeartbeat(nodeName: string, ollamaSafe: boolean, getLocalModels: () => string[]): void {
    if (this.hbTimer || !this.client || !this.nodeId) return;
    this.hbTimer = setInterval(() => {
      void this.client!.heartbeat(this.nodeId!, getLocalModels(), getLocalModels(), ollamaSafe)
        .then((hb) => {
          this.allowedModels = hb.server_allowed_models ?? this.allowedModels;
          this.connected = true;
        })
        .catch((err) => {
          this.connected = false;
          this.lastError = (err as Error).message;
        });
    }, 15_000);
    if (this.hbTimer.unref) this.hbTimer.unref();
  }

  status(): ConnectorStatus {
    return {
      configured: this.isConfigured(),
      connected: this.connected,
      url: this.settings.apiUrl ?? null,
      node_id: this.nodeId,
      detail: !this.isConfigured()
        ? 'Não configurado'
        : this.connected
          ? `Conectado · ${this.allowedModels.length} modelos governados`
          : this.lastError
            ? `Sem conexão: ${this.lastError}`
            : 'Conectando…',
      node_token_configured: !!this.settings.nodeToken,
      admin_token_configured: !!this.settings.adminToken,
    };
  }

  /**
   * Governed models exposed as selectable endpoints (approved centrally by definition). Prefers
   * the `/models` catalog (richer: display names, context windows) when it's been fetched via
   * `refreshCatalog()`; falls back to the heartbeat's bare model-name list otherwise.
   */
  serverModels(): ModelEndpoint[] {
    if (this.catalog.length > 0) {
      return this.catalog.map((m) => ({
        model_id: m.model,
        display_name: m.display_name ?? m.model,
        provider: 'pleiades_server',
        runtime: 'pleiades',
        inference_path: 'pleiades_server',
        supports_streaming: false,
        available: this.connected,
        shared_locally: false,
        approved_centrally: true,
        blocked_reason: this.connected ? null : 'Servidor desconectado',
        context_window: m.context_window_hint ?? null,
        capabilities: ['chat'],
      }));
    }
    return this.allowedModels.map((name) => ({
      model_id: name,
      display_name: name,
      provider: 'pleiades_server',
      runtime: 'pleiades',
      inference_path: 'pleiades_server',
      supports_streaming: false,
      available: this.connected,
      shared_locally: false,
      approved_centrally: true,
      blocked_reason: this.connected ? null : 'Servidor desconectado',
      context_window: null,
      capabilities: ['chat'],
    }));
  }

  canServe(): boolean {
    return this.connected && !!this.appKey;
  }

  async chat(
    model: string,
    messages: { role: string; content: string }[],
    sessionId?: string,
    signal?: AbortSignal,
  ): Promise<string> {
    if (!this.client || !this.appKey) throw new Error('servidor não conectado');
    const res = await this.client.chat(this.appKey, model, messages, sessionId, signal);
    return res.response;
  }
}
