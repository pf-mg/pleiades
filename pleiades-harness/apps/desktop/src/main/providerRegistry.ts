/**
 * Registro dos provedores OpenAI-compat em execução (F16 Fase 3 — main-only).
 *
 * Junta as três peças da Fase 2 — configuração (`settings.ts`), segredos
 * (`providerSecrets.ts`) e cliente (`openai-compat.ts`) — e é a fonte única do inventário e
 * do estado desses provedores.
 *
 * Duas garantias governam este arquivo:
 *
 * - **Falha isolada (§7).** Um provedor fora do ar, lento ou com certificado trocado não
 *   pode esconder os demais nem travar a lista de modelos. Toda ida à rede é limitada por
 *   prazo e todo erro fica contido no provedor que o causou.
 * - **Só contribui modelo quem está saudável.** Provedor desabilitado, suspenso ou sem
 *   resposta simplesmente não aparece como opção — nunca aparece "quebrado e selecionável".
 */
import type { ModelEndpoint, ProviderStatus, ServiceStatus, TrustZone } from '@pleiades/contracts';
import {
  CertificatePinMismatchError,
  OpenAiCompatClient,
  parseModelId,
  probeCertificate,
} from '@pleiades/core/openai-compat';
import {
  loadSettings,
  migrateLmStudioProvider,
  removeProvider,
  saveProviders,
  upsertProvider,
  type OpenAiProviderConfig,
} from '@pleiades/project-store/settings';
import {
  deleteProviderSecret,
  getProviderSecret,
  providerSecretConfigured,
  setProviderSecret,
} from './providerSecrets';

/** Quanto cada custódia expõe o conteúdo — usado para detectar AMPLIAÇÃO na trilha (§6.4). */
const ZONE_EXPOSURE: Record<TrustZone, number> = { machine: 0, institutional: 1, external: 2 };

/** Prazo de cada ida à rede no inventário — curto de propósito (§7). */
const INVENTORY_TIMEOUT_MS = 6000;
/** Validade do probe de saúde; evita sondar a cada render do painel de status. */
const STATUS_TTL_MS = 30_000;

interface CachedStatus {
  at: number;
  status: ProviderStatus;
  models: ModelEndpoint[];
}

export class ProviderRegistry {
  private configs: OpenAiProviderConfig[] = [];
  private cache = new Map<string, CachedStatus>();

  constructor(
    private readonly audit: (kind: string, message: string, level: 'info' | 'notice' | 'warning') => void,
  ) {}

  /** Carrega o registro, rodando a migração do LM Studio na primeira vez (§5.2). */
  init(): void {
    const settings = loadSettings();
    const { providers, legacyApiKey, migrated } = migrateLmStudioProvider(
      settings,
      new Date().toISOString(),
    );
    this.configs = providers;
    if (migrated) {
      saveProviders(providers);
      if (legacyApiKey) setProviderSecret(providers[0]!.id, legacyApiKey);
      this.audit(
        'provider.migrate',
        `Configuração do LM Studio migrada para a lista de provedores${legacyApiKey ? ' (token movido para o cofre cifrado)' : ''}.`,
        'notice',
      );
    }
  }

  list(): OpenAiProviderConfig[] {
    return this.configs.map((c) => ({ ...c }));
  }

  find(providerId: string): OpenAiProviderConfig | undefined {
    return this.configs.find((c) => c.id === providerId);
  }

  /**
   * Provedores que podem ser consultados agora. Desabilitado e suspenso ficam de fora — a
   * suspensão existe justamente para interromper o uso até o usuário reconfirmar (§6.3).
   */
  private serviceable(): OpenAiProviderConfig[] {
    return this.configs.filter((c) => c.enabled && !c.suspendedReason);
  }

  private clientFor(config: OpenAiProviderConfig): OpenAiCompatClient | null {
    try {
      return new OpenAiCompatClient({
        id: config.id,
        label: config.label,
        baseUrl: config.baseUrl,
        trustZone: config.trustZone,
        apiKey: getProviderSecret(config.id),
        tlsCertPem: config.tlsCertPem ?? null,
        tlsFingerprint: config.tlsFingerprint ?? null,
        runtime: config.runtime,
      });
    } catch {
      // Construtor recusa zona incoerente com a URL. Config inválida não deve derrubar o
      // app: o provedor fica sem cliente e o status explica o motivo.
      return null;
    }
  }

  /** Cliente para um `model_id` namespaced — null se o modelo não é de provedor configurado. */
  clientForModel(modelId: string): OpenAiCompatClient | null {
    const { providerId } = parseModelId(modelId);
    if (!providerId) return null;
    const config = this.serviceable().find((c) => c.id === providerId);
    return config ? this.clientFor(config) : null;
  }

  /**
   * Custódia declarada de um provedor utilizável — `null` quando ele não existe, está
   * desabilitado ou suspenso. Fail-closed de propósito: quem pergunta (o gate de gravação de
   * rotina, a checagem antes de um lote) trata `null` como "não pode usar".
   */
  zoneForModel(modelId: string): TrustZone | null {
    const { providerId } = parseModelId(modelId);
    if (!providerId) return null;
    return this.serviceable().find((c) => c.id === providerId)?.trustZone ?? null;
  }

  /**
   * Encaminha uma chamada de chat para o provedor dono do modelo — é o outro lado da ponte
   * local que o Pi consome. `null` = provedor não utilizável agora.
   */
  async forwardChatCompletion(
    providerId: string,
    payload: string,
  ): Promise<{ status: number; contentType: string; body: string } | null> {
    const config = this.serviceable().find((c) => c.id === providerId);
    if (!config) return null;
    const client = this.clientFor(config);
    if (!client) return null;
    try {
      return await client.chatCompletionRaw(payload);
    } catch (err) {
      this.handleFailure(config, err as Error);
      throw err;
    }
  }

  /** O id como o servidor remoto o conhece (sem o namespace do provedor). */
  remoteModelId(modelId: string): string {
    return parseModelId(modelId).remoteId;
  }

  /**
   * Inventário de todos os provedores utilizáveis. Falhas ficam contidas: `allSettled` mais
   * o prazo do cliente garantem que um provedor pendurado não atrase os outros além do teto.
   */
  async listModels(): Promise<ModelEndpoint[]> {
    const results = await Promise.allSettled(
      this.serviceable().map(async (config) => {
        const client = this.clientFor(config);
        if (!client) return [] as ModelEndpoint[];
        try {
          const models = await client.listModels(INVENTORY_TIMEOUT_MS);
          this.cacheModels(config.id, models);
          return models;
        } catch (err) {
          this.handleFailure(config, err as Error);
          return [] as ModelEndpoint[];
        }
      }),
    );
    return results.flatMap((r) => (r.status === 'fulfilled' ? r.value : []));
  }

  private cacheModels(providerId: string, models: ModelEndpoint[]): void {
    const entry = this.cache.get(providerId);
    if (entry) entry.models = models;
  }

  /**
   * Trata falha de um provedor. A troca de certificado é a única que muda estado
   * persistente: suspende o provedor, porque é o sinal mais barato de que a máquina do outro
   * lado pode não ser a que o usuário declarou (§6.3).
   */
  private handleFailure(config: OpenAiProviderConfig, err: Error): void {
    if (err instanceof CertificatePinMismatchError) {
      this.suspend(config.id, err.message);
    }
  }

  /**
   * Falha observada FORA do inventário — tipicamente no meio de um turno de chat. Sem isto, a
   * troca de certificado só seria detectada no próximo probe, e o turno seguinte ainda sairia
   * pelo servidor não confirmado.
   */
  reportModelFailure(modelId: string, err: Error): void {
    const { providerId } = parseModelId(modelId);
    const config = providerId ? this.find(providerId) : undefined;
    if (config) this.handleFailure(config, err);
  }

  suspend(providerId: string, reason: string): void {
    const config = this.find(providerId);
    if (!config || config.suspendedReason === reason) return;
    this.configs = this.configs.map((c) =>
      c.id === providerId ? { ...c, suspendedReason: reason } : c,
    );
    saveProviders(this.configs);
    this.cache.delete(providerId);
    this.audit('provider.suspend', `Provedor "${config.label}" suspenso: ${reason}`, 'warning');
  }

  /** Reativa após o usuário reconfirmar; opcionalmente fixando o certificado novo. */
  resume(providerId: string, tlsCertPem?: string | null, tlsFingerprint?: string | null): void {
    const config = this.find(providerId);
    if (!config) return;
    this.configs = this.configs.map((c) =>
      c.id === providerId
        ? {
            ...c,
            suspendedReason: null,
            ...(tlsCertPem !== undefined ? { tlsCertPem } : {}),
            ...(tlsFingerprint !== undefined ? { tlsFingerprint } : {}),
          }
        : c,
    );
    saveProviders(this.configs);
    this.cache.delete(providerId);
    this.audit(
      'provider.resume',
      `Provedor "${config.label}" reativado pelo usuário${tlsFingerprint ? ` com novo certificado fixado (${tlsFingerprint})` : ''}.`,
      'notice',
    );
  }

  /**
   * Estado de todos os provedores, incluindo os desabilitados e suspensos (a UI precisa
   * mostrá-los). Respeita o TTL para não sondar a rede a cada leitura do painel.
   */
  async statuses(force = false): Promise<ProviderStatus[]> {
    const now = Date.now();
    return Promise.all(
      this.configs.map(async (config) => {
        const cached = this.cache.get(config.id);
        if (!force && cached && now - cached.at < STATUS_TTL_MS) return cached.status;
        const status = await this.probe(config);
        this.cache.set(config.id, { at: now, status, models: cached?.models ?? [] });
        return status;
      }),
    );
  }

  private async probe(config: OpenAiProviderConfig): Promise<ProviderStatus> {
    const apiKeyConfigured = providerSecretConfigured(config.id);
    const base = {
      provider_id: config.id,
      label: config.label,
      base_url: config.baseUrl,
      trust_zone: config.trustZone,
      api_key_configured: apiKeyConfigured,
    };

    if (!config.enabled) {
      return {
        ...base,
        state: 'unconfigured' as ServiceStatus,
        detail: 'Desabilitado',
        model_count: 0,
        is_loopback: false,
        zone_valid: true,
        uses_tls: config.baseUrl.startsWith('https:'),
        cert_pinned: !!config.tlsFingerprint,
      };
    }
    if (config.suspendedReason) {
      return {
        ...base,
        state: 'blocked' as ServiceStatus,
        detail: config.suspendedReason,
        model_count: 0,
        is_loopback: false,
        zone_valid: true,
        uses_tls: config.baseUrl.startsWith('https:'),
        cert_pinned: !!config.tlsFingerprint,
      };
    }

    const client = this.clientFor(config);
    if (!client) {
      return {
        ...base,
        state: 'degraded' as ServiceStatus,
        detail: 'Zona declarada incompatível com o endereço — revise a configuração',
        model_count: 0,
        is_loopback: false,
        zone_valid: false,
        uses_tls: config.baseUrl.startsWith('https:'),
        cert_pinned: !!config.tlsFingerprint,
      };
    }

    const sec = await client.validateSecurity(INVENTORY_TIMEOUT_MS);
    let modelCount = 0;
    if (sec.safe_to_use) {
      try {
        modelCount = (await client.listModels(INVENTORY_TIMEOUT_MS)).length;
      } catch (err) {
        this.handleFailure(config, err as Error);
      }
    }

    const state: ServiceStatus = sec.safe_to_use
      ? 'active'
      : sec.auth_required
        ? 'degraded'
        : 'unavailable';
    const detail = sec.safe_to_use
      ? `${config.baseUrl} · ${modelCount} modelo(s)${sec.cert_pinned ? ' · certificado fixado' : ''}`
      : sec.auth_required
        ? `${config.baseUrl} · token de API exigido ou inválido`
        : `Sem resposta em ${config.baseUrl}`;

    return {
      ...base,
      state,
      detail,
      model_count: modelCount,
      is_loopback: sec.is_loopback,
      zone_valid: sec.zone_valid,
      uses_tls: sec.uses_tls,
      cert_pinned: sec.cert_pinned,
    };
  }

  /** Insere/atualiza um provedor. Token write-only: `null` mantém, `''` limpa. */
  save(config: OpenAiProviderConfig, apiKey: string | null): OpenAiProviderConfig[] {
    const now = new Date().toISOString();
    const previous = this.find(config.id);
    this.configs = upsertProvider(this.configs, config, now);
    saveProviders(this.configs);
    if (apiKey !== null) setProviderSecret(config.id, apiKey.trim() || null);
    this.cache.delete(config.id);
    // Atestação (§6.4): a declaração de custódia é evento de governança, não preferência de
    // UI. AMPLIAR a custódia (machine → institutional → external) é o movimento que expõe
    // conteúdo a um destino menos controlado, então sobe para `warning` na trilha.
    const zoneChanged = !!previous && previous.trustZone !== config.trustZone;
    const widened = zoneChanged && ZONE_EXPOSURE[config.trustZone] > ZONE_EXPOSURE[previous.trustZone];
    const zoneNote = zoneChanged
      ? ` · custódia declarada ${previous.trustZone} → ${config.trustZone}${widened ? ' (AMPLIADA)' : ''}`
      : ` · custódia declarada: ${config.trustZone}`;
    this.audit(
      zoneChanged ? 'provider.declare' : previous ? 'provider.update' : 'provider.create',
      `Provedor "${config.label}" ${previous ? 'atualizado' : 'adicionado'} (${config.baseUrl})${zoneNote}`,
      widened ? 'warning' : 'notice',
    );
    if (config.tlsFingerprint && config.tlsFingerprint !== previous?.tlsFingerprint) {
      this.audit(
        'provider.pin',
        `Certificado fixado para "${config.label}": ${config.tlsFingerprint}`,
        'notice',
      );
    }
    return this.list();
  }

  remove(providerId: string): OpenAiProviderConfig[] {
    const config = this.find(providerId);
    this.configs = removeProvider(this.configs, providerId);
    saveProviders(this.configs);
    deleteProviderSecret(providerId);
    this.cache.delete(providerId);
    if (config) this.audit('provider.remove', `Provedor "${config.label}" removido.`, 'notice');
    return this.list();
  }

  /** Sonda uma configuração candidata sem gravá-la — o botão "Testar" da UI. */
  async test(
    config: Omit<OpenAiProviderConfig, 'declaredAt' | 'declaredZoneHistory'>,
    apiKey: string | null,
  ): Promise<{ ok: boolean; detail: string }> {
    let client: OpenAiCompatClient;
    try {
      client = new OpenAiCompatClient({
        id: config.id,
        label: config.label,
        baseUrl: config.baseUrl,
        trustZone: config.trustZone,
        apiKey: apiKey === null ? getProviderSecret(config.id) : apiKey.trim() || null,
        tlsCertPem: config.tlsCertPem ?? null,
        tlsFingerprint: config.tlsFingerprint ?? null,
        runtime: config.runtime,
      });
    } catch (err) {
      return { ok: false, detail: (err as Error).message };
    }
    try {
      const sec = await client.validateSecurity(INVENTORY_TIMEOUT_MS);
      if (sec.auth_required) return { ok: false, detail: 'token de API exigido ou inválido' };
      if (sec.warnings.includes('cert_pin_mismatch')) {
        return {
          ok: false,
          detail:
            'o certificado apresentado não confere com o fixado — verifique o certificado de novo e confirme a troca com quem administra o servidor',
        };
      }
      if (!sec.models_endpoint_valid) {
        // Sem o motivo, "sem resposta válida" cobre desde servidor fora do ar até certificado
        // interno não fixado — e o usuário não tem como saber qual dos dois consertar.
        const why = sec.warnings.find((w) => w.startsWith('models_check_failed:'));
        const reason = why ? ` — ${why.slice('models_check_failed:'.length)}` : '';
        const endpoint = new URL('/v1/models', config.baseUrl).toString();
        return { ok: false, detail: `sem resposta válida em ${endpoint}${reason}` };
      }
      const count = (await client.listModels(INVENTORY_TIMEOUT_MS)).length;
      const warn = sec.warnings.includes('remote_without_tls')
        ? ' — atenção: destino remoto sem TLS, o conteúdo trafega em claro'
        : '';
      return { ok: true, detail: `${count} modelo(s) disponível(is)${warn}` };
    } catch (err) {
      return { ok: false, detail: (err as Error).message };
    }
  }

  /** Lê o certificado do servidor para o usuário conferir antes de fixá-lo (§6.3). */
  async inspectCertificate(
    baseUrl: string,
  ): Promise<{ fingerprint: string; pem: string; subject: string; issuer: string; validTo: string }> {
    return probeCertificate(baseUrl);
  }
}
