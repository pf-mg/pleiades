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
}

export class ServerConnector {
  private settings: HarnessSettings;
  private client: PleiadesServerClient | null = null;
  private appKey: string | null = null;
  private nodeId: string | null = null;
  private allowedModels: string[] = [];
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
    };
  }

  /** Governed models exposed as selectable endpoints (approved centrally by definition). */
  serverModels(): ModelEndpoint[] {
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

  async chat(model: string, messages: { role: string; content: string }[], sessionId?: string): Promise<string> {
    if (!this.client || !this.appKey) throw new Error('servidor não conectado');
    const res = await this.client.chat(this.appKey, model, messages, sessionId);
    return res.response;
  }
}
