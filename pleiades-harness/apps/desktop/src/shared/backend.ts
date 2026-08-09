/**
 * Composes the PLEIADES packages into a single PleiadesClient.
 *
 * The same factory runs in the Electron main process (exposed to the renderer over IPC)
 * and as an in-renderer fallback for `npm run preview:web` (browser, no Electron). Because
 * both paths share this code, the UI behaves identically whether or not Electron is present.
 */
import {
  type AppSettings,
  type AppletSessionInfo,
  type AppletSummary,
  type AuditEvent,
  type BatchInput,
  type BatchRun,
  type BatchRunItem,
  type BatchSchedule,
  batchOutputPath,
  buildBatchItemPrompt,
  buildBatchSummaryTexts,
  type ChatMessage,
  type FileMention,
  continuationTitle,
  effectiveAllowedZones,
  effectiveConcurrency,
  BATCH_RUN_STATUS_LABEL,
  isLiveBatchRun,
  isModeAllowed,
  rebaseRoutineToProject,
  zoneOf,
  resolveBatchInputFiles,
  type Routine,
  type SaveRoutineInput,
  type GitCommitResult,
  type GitProjectState,
  HANDOFF_MAX_MESSAGES,
  handoffTruncationNotice,
  type HarnessEvent,
  IMAGE_ATTACHMENT_MAX_BYTES,
  type ImageAttachment,
  ImageAttachmentMime,
  KnowledgeBundle,
  knowledgeRootLabel,
  type ModelEndpoint,
  OKF_ENTRY_CANDIDATES,
  type PiRuntimeUpdateInfo,
  type ResourceUpdateEntry,
  type ResourceUpdateStatus,
  type ResourceUpdatesReport,
  normalizeRelativeFolder,
  type RegisterKnowledgeBundleInput,
  type Persona,
  type PleiadesClient,
  type Project,
  type PromptTemplate,
  type SavePersonaInput,
  type SavePromptTemplateInput,
  sha256Hex,
  type SendMessageInput,
  type Session,
  type SkillPackage,
  type ToolPackage,
  type ToolConfigStatus,
  effectiveToolConfig,
  missingToolConfig,
  type SystemStatus,
  type WorkspaceFile,
  type Workspace,
  type WorkspaceDeletionCheck,
  type CreateWorkspaceInput,
  type WorkspaceFileContent,
  describeHost,
  type CertificateInfo,
  type OpenAiProviderInput,
  type OpenAiProviderView,
} from '@pleiades/contracts';
import { ModelInventory, seedSystemStatus } from '@pleiades/core';
import { HarnessAdapter } from '@pleiades/harness-adapter';
import { ProjectStore, buildMethodAnnex, methodAnnexFilename, uid } from '@pleiades/project-store';

export interface Backend extends PleiadesClient {
  /** Raw event tap for the IPC bridge to forward to the renderer. */
  tapEvents(cb: (e: HarnessEvent) => void): () => void;
}

export function createBackend(): Backend {
  const store = new ProjectStore();
  const inventory = new ModelInventory();
  const adapter = new HarnessAdapter();
  const status: SystemStatus = seedSystemStatus();

  /**
   * F16 — provedores do preview. Dois exemplos deliberadamente contrastantes: um loopback com
   * custódia `machine` e um remoto `institutional`, para a UI de zona ficar exercitada.
   */
  const mockProviders: OpenAiProviderView[] = [
    {
      id: 'lmstudio-migrado',
      label: 'LM Studio (local)',
      base_url: 'http://127.0.0.1:1234',
      trust_zone: 'machine',
      enabled: true,
      runtime: 'lm_studio',
      tls_fingerprint: null,
      suspended_reason: null,
      declared_at: '2026-08-04T10:00:00.000Z',
      declared_zone_history: [{ zone: 'machine', at: '2026-08-04T10:00:00.000Z' }],
    },
    {
      id: 'lab-inferencia',
      label: 'Laboratório · vLLM',
      base_url: 'https://192.0.2.10:8000',
      trust_zone: 'institutional',
      enabled: true,
      runtime: 'vllm',
      tls_fingerprint: 'A1:B2:C3:D4:E5:F6:07:18:29:3A:4B:5C:6D:7E:8F:90:A1:B2:C3:D4:E5:F6:07:18:29:3A:4B:5C:6D:7E:8F:90',
      suspended_reason: null,
      declared_at: '2026-08-04T10:00:00.000Z',
      declared_zone_history: [{ zone: 'machine', at: '2026-08-03T09:00:00.000Z' }, { zone: 'institutional', at: '2026-08-04T10:00:00.000Z' }],
    },
    {
      // Terceiro estado exercitado pelo preview: suspenso por troca de certificado. O
      // fingerprint fixado aqui é DIFERENTE do que o mock devolve em
      // `inspectProviderCertificate`, então o fluxo de reativação mostra o aviso de
      // divergência — que é justamente o que o §6.3 quer que o usuário veja.
      id: 'vps-externa',
      label: 'VPS · llama.cpp',
      base_url: 'https://203.0.113.9:8443',
      trust_zone: 'external',
      enabled: true,
      runtime: 'llama_cpp',
      tls_fingerprint: '11:22:33:44:55:66:77:88:99:00:AA:BB:CC:DD:EE:FF:11:22:33:44:55:66:77:88:99:00:AA:BB:CC:DD:EE:FF',
      suspended_reason:
        'Certificado do servidor não confere com o fixado. O provedor foi suspenso: a máquina do outro lado pode não ser a que você declarou.',
      declared_at: '2026-08-02T08:00:00.000Z',
      declared_zone_history: [{ zone: 'external', at: '2026-08-02T08:00:00.000Z' }],
    },
  ];
  const mockProviderKeys = new Set<string>(['lab-inferencia']);

  /** Reflete a lista de provedores no painel de status (o preview não vai à rede). */
  function syncProviderStatuses(): void {
    status.providers = mockProviders.map((p) => ({
      provider_id: p.id,
      label: p.label,
      base_url: p.base_url,
      trust_zone: p.trust_zone,
      state: !p.enabled ? 'unconfigured' : p.suspended_reason ? 'blocked' : 'unavailable',
      detail: !p.enabled
        ? 'Desabilitado'
        : p.suspended_reason ?? `Sem resposta em ${p.base_url} (preview do navegador)`,
      model_count: 0,
      is_loopback: describeHost(p.base_url).kind === 'loopback',
      zone_valid: true,
      uses_tls: p.base_url.startsWith('https:'),
      cert_pinned: !!p.tls_fingerprint,
      api_key_configured: mockProviderKeys.has(p.id),
    }));
  }

  const mockSettings: AppSettings = {
    piTimeoutSeconds: 300,
    openRouterKeyConfigured: false,
    providerKeysConfigured: {},
    analysisRowLimit: 10_000,
    analysisSampleLimit: 200,
    analysisTimeoutSeconds: 30,
    promptInjectionMode: 'block_high',
    promptInjectionMandatoryForLocalStrict: true,
  };
  let mockGlobalInstructions = '';
  const mockProjectInstructions = new Map<string, string>();
  // F11 — imagens coladas do preview: relative_path → data URL e image_id → relative_path.
  const mockPastedImages = new Map<string, string>();
  const mockPastedImagePathById = new Map<string, string>();

  // Accumulate assistant text from the event stream so it can be persisted on `done`.
  const drafts = new Map<string, { content: string; started_at: string }>();
  adapter.on((e: HarnessEvent) => {
    if (e.type === 'message') {
      const p = e.payload as { message_id: string; content?: string };
      const d = drafts.get(p.message_id) ?? { content: '', started_at: e.timestamp };
      if (typeof p.content === 'string') d.content = p.content;
      drafts.set(p.message_id, d);
    } else if (e.type === 'token') {
      const p = e.payload as { message_id: string; text: string };
      const d = drafts.get(p.message_id) ?? { content: '', started_at: e.timestamp };
      d.content += p.text;
      drafts.set(p.message_id, d);
    } else if (e.type === 'done') {
      const p = e.payload as { message_id: string };
      const d = drafts.get(p.message_id);
      const session = findSessionForEvent(e.session_id);
      if (d && session) {
        const persona = session.persona_id ? store.getPersona(session.persona_id) : undefined;
        const msg: ChatMessage = {
          message_id: p.message_id,
          session_id: e.session_id,
          role: 'assistant',
          content: d.content,
          mentions: [],
          model: session.model,
          inference_path: session.inference_path,
          persona_prompt_hash: persona ? sha256Hex(persona.system_prompt) : null,
          streaming: false,
          created_at: d.started_at,
          completed_at: e.timestamp,
          tool_call_ids: [],
          diff_proposal_id: null,
        };
        store.appendMessage(msg);
      }
      drafts.delete(p.message_id);
    }
  });

  const findSessionForEvent = (sid: string): Session | null => store.getSession(sid);

  /** Config F7 no mock: mesmo formato do backend real, com o cofre simulado do store. */
  function mockToolConfigStatus(toolId: string): ToolConfigStatus {
    const pkg = store.listToolPackages().find((p) => p.tool_package_id === toolId);
    if (!pkg) throw new Error('Ferramenta não encontrada.');
    const schema = pkg.manifest.config;
    const secretKeys = Object.keys(schema).filter((f) => schema[f]!.secret);
    const values = effectiveToolConfig(schema, store.getToolConfigValues(toolId));
    const secretsSet = store.toolSecretsSet(toolId, secretKeys);
    return { schema, values, secrets_set: secretsSet, missing: missingToolConfig(schema, values, secretsSet) };
  }

  /* ── F6 — runner mock de rotinas em batch (serial; 1 sessão por item) ─────── */
  const batchStopRequests = new Set<string>();
  /** Sessão de item em execução → run (chave é a sessão: um run paralelo tem várias). */
  const batchActiveSession = new Map<string, string>();
  const scheduleTimers = new Map<string, ReturnType<typeof setTimeout>>();

  function beginScheduledRun(runId: string): void {
    const timer = scheduleTimers.get(runId);
    if (timer) clearTimeout(timer);
    scheduleTimers.delete(runId);
    const run = store.getBatchRun(runId);
    if (!run || run.status !== 'scheduled') return;
    store.updateBatchRun(runId, { status: 'running', started_at: new Date().toISOString() });
    void runMockBatch(runId);
  }

  function armScheduleTimer(run: BatchRun): void {
    if (run.schedule.kind !== 'at') return;
    const delay = Math.max(0, Date.parse(run.schedule.start_at) - Date.now());
    scheduleTimers.set(
      run.run_id,
      setTimeout(() => beginScheduledRun(run.run_id), delay),
    );
  }

  async function runMockBatch(runId: string): Promise<void> {
    const run = store.getBatchRun(runId);
    const routine = run ? store.getRoutine(run.routine_id) : undefined;
    if (!run || !routine) return;
    const template =
      routine.action.kind === 'prompt_template'
        ? store.listPromptTemplates().find((t) => t.template_id === (routine.action as { template_id: string }).template_id) ?? null
        : null;

    // Espelha o pool do backend real (realBackend.ts): o preview precisa mostrar o mesmo
    // comportamento que o parâmetro promete, senão a opção aparece na UI e não faz nada.
    const limit = effectiveConcurrency(run.max_concurrency);
    const queue = store.listBatchRunItems(runId).filter((i) => i.status === 'pending');
    let cursor = 0;
    const runOne = async (item: BatchRunItem): Promise<void> => {
      const fileName = item.input_ref.split(/[/\\]/).pop() ?? item.input_ref;
      const session = store.createSession({
        title: `Rotina "${routine.name}" · ${fileName}`,
        project_id: routine.project_id,
        persona_id: routine.action.kind === 'persona_task' ? routine.action.persona_id : null,
        model: routine.model ?? undefined,
      });
      store.updateBatchRunItem(runId, item.item_id, { status: 'running', session_id: session.session_id });
      const { content, mentions } = buildBatchItemPrompt(routine.action, template, item.input_ref);
      store.appendMessage({
        message_id: uid('msg'),
        session_id: session.session_id,
        role: 'user',
        content,
        mentions,
        streaming: false,
        created_at: new Date().toISOString(),
        tool_call_ids: [],
        diff_proposal_id: null,
      });
      batchActiveSession.set(session.session_id, runId);
      try {
        // Resposta determinística (mesmo espírito do resumo de transição mockado, F5):
        // o caminho agêntico simulado do adapter pausa em gates de aprovação, o que não
        // exercita o fluxo de batch no preview — o backend real usa a inferência de verdade.
        await new Promise((r) => setTimeout(r, 1200 + Math.random() * 800));
        if (batchStopRequests.has(runId)) {
          store.updateBatchRunItem(runId, item.item_id, { status: 'pending', session_id: null, summary: '' });
          return;
        }
        const reply =
          `**Categoria:** ofício\n\n**Justificativa:** o documento \`${item.input_ref}\` tem estrutura de ` +
          `comunicação oficial (mock do preview).\n\n**Entidades citadas:** Marola Participações S.A. (12.345.678/0001-90).`;
        store.appendMessage({
          message_id: uid('msg'),
          session_id: session.session_id,
          role: 'assistant',
          content: reply,
          mentions: [],
          model: session.model,
          inference_path: session.inference_path,
          streaming: false,
          created_at: new Date().toISOString(),
          completed_at: new Date().toISOString(),
          tool_call_ids: [],
          diff_proposal_id: null,
        });
        if (routine.output) {
          // Modo saída em arquivo (mock): sem disco real no navegador — registra o
          // caminho que o backend real gravaria e descarta a sessão do item.
          const outPath = batchOutputPath(item.input_ref, routine.output);
          store.deleteSession(session.session_id);
          store.updateBatchRunItem(runId, item.item_id, {
            status: 'succeeded',
            session_id: null,
            output_path: outPath,
            summary: `Gravado em ${outPath}`,
            error: null,
          });
        } else {
          const summary = reply.replace(/\s+/g, ' ').replace(/\*/g, '').trim().slice(0, 160);
          store.updateBatchRunItem(runId, item.item_id, { status: 'succeeded', summary, error: null });
        }
      } catch (err) {
        store.updateBatchRunItem(runId, item.item_id, { status: 'failed', error: (err as Error).message });
      } finally {
        batchActiveSession.delete(session.session_id);
      }
    };
    const worker = async (): Promise<void> => {
      for (;;) {
        if (batchStopRequests.has(runId)) return;
        const item = queue[cursor++];
        if (!item) return;
        await runOne(item);
      }
    };
    await Promise.all(Array.from({ length: limit }, () => worker()));

    if (batchStopRequests.has(runId)) {
      batchStopRequests.delete(runId);
      store.updateBatchRun(runId, { status: 'paused' });
      return;
    }
    const items = store.listBatchRunItems(runId);
    const ok = items.filter((i) => i.status === 'succeeded').length;
    const failed = items.filter((i) => i.status === 'failed').length;
    const skipped = items.filter((i) => i.status === 'skipped').length;
    const parts = [`${ok} ok`];
    if (failed > 0) parts.push(`${failed} erro(s)`);
    if (skipped > 0) parts.push(`${skipped} pulado(s)`);

    // Modo saída em arquivo: sessão-resumo sintética (espelha o backend real).
    let summarySessionId: string | null = null;
    if (routine.output && (ok > 0 || failed > 0)) {
      const actionLabel =
        routine.action.kind === 'prompt_template'
          ? `template "${template?.title ?? 'desconhecido'}"`
          : 'tarefa de persona';
      const texts = buildBatchSummaryTexts(routine.name, actionLabel, run.input, items, routine.output);
      const summarySession = store.createSession({
        title: `Rotina "${routine.name}" — resumo da execução`,
        project_id: routine.project_id,
        model: routine.model ?? undefined,
      });
      const now = (): string => new Date().toISOString();
      store.appendMessage({
        message_id: uid('msg'),
        session_id: summarySession.session_id,
        role: 'user',
        content: texts.user,
        mentions: [],
        streaming: false,
        created_at: now(),
        tool_call_ids: [],
        diff_proposal_id: null,
      });
      store.appendMessage({
        message_id: uid('msg'),
        session_id: summarySession.session_id,
        role: 'assistant',
        content: texts.assistant,
        mentions: [],
        model: summarySession.model,
        inference_path: summarySession.inference_path,
        streaming: false,
        created_at: now(),
        completed_at: now(),
        tool_call_ids: [],
        diff_proposal_id: null,
      });
      summarySessionId = summarySession.session_id;
    }

    store.updateBatchRun(runId, {
      status: failed > 0 ? 'completed_with_errors' : 'succeeded',
      finished_at: new Date().toISOString(),
      summary: parts.join(' · '),
      summary_session_id: summarySessionId,
    });
    store.pushAudit('routine.finish', `Rotina "${routine.name}" concluída: ${parts.join(' · ')}`, failed > 0 ? 'warning' : 'notice');
  }

  // F16 — reflete os provedores de exemplo no painel de status já na abertura.
  syncProviderStatuses();

  return {
    async getSystemStatus(): Promise<SystemStatus> {
      return structuredClone(status);
    },
    async listModels(): Promise<ModelEndpoint[]> {
      return inventory.list();
    },
    async refreshModels(): Promise<ModelEndpoint[]> {
      store.pushAudit('model.inventory', 'Inventário Ollama atualizado manualmente', 'info');
      return inventory.refresh();
    },

    // Preview no navegador não tem runtime Pi de verdade — devolve um estado plausível.
    async checkPiUpdate(): Promise<PiRuntimeUpdateInfo> {
      return {
        activeVersion: '0.80.10',
        activeSource: 'embedded',
        bundledVersion: '0.80.10',
        managedVersion: null,
        previousVersion: null,
        latestVersion: '0.80.10',
        checkError: null,
      };
    },
    async applyPiUpdate(): Promise<PiRuntimeUpdateInfo> {
      throw new Error('Atualização do Pi indisponível no preview do navegador');
    },
    async revertPiUpdate(): Promise<PiRuntimeUpdateInfo> {
      throw new Error('Atualização do Pi indisponível no preview do navegador');
    },

    /**
     * F18 — o preview não tem rede, registro npm nem `git`: percorre os cinco estados em
     * ciclo pelas skills instaladas, para a aba ser navegável e revisável no navegador com
     * todos os casos visíveis (critério de aceite do §12).
     */
    async checkResourceUpdates(): Promise<ResourceUpdatesReport> {
      // Ordenado por importância, não por simetria: o preview mostra um estado por skill
      // instalada, e o mock hoje tem menos skills que estados — os primeiros da lista são os
      // que precisam ser revisáveis sempre.
      const simulated: { status: ResourceUpdateStatus; available: (v: string) => string | null; detail?: string }[] = [
        { status: 'update_available', available: () => '2.1.0' },
        { status: 'up_to_date', available: (v) => v },
        { status: 'check_failed', available: () => null, detail: 'Registro npm inacessível (simulado).' },
        { status: 'no_source', available: () => null, detail: 'Sem origem registrada (simulado).' },
        // `available` é a própria versão instalada: é nela que a origem está fixada.
        { status: 'pinned', available: (v) => v, detail: 'Origem fixada nesta versão (simulado).' },
      ];
      const entries: ResourceUpdateEntry[] = [
        {
          kind: 'pi_runtime',
          id: 'pi',
          name: 'Runtime Pi',
          installed_version: '0.80.10',
          available_version: '0.80.10',
          status: 'up_to_date',
        },
        ...store.listSkillPackages().map((pkg, i): ResourceUpdateEntry => {
          const sim = simulated[i % simulated.length]!;
          return {
            kind: 'skill',
            id: pkg.skill_package_id,
            name: pkg.name,
            installed_version: pkg.version,
            available_version: sim.available(pkg.version),
            status: sim.status,
            source: sim.status === 'no_source' ? undefined : pkg.source,
            detail: sim.detail,
          };
        }),
      ];
      return { checked_at: new Date().toISOString(), entries };
    },

    // Browser-preview fallback keeps settings in memory only — the real Electron
    // backend persists them to ~/.pleiades/settings.json.
    async getSettings(): Promise<AppSettings> {
      return { ...mockSettings };
    },
    async saveSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
      Object.assign(mockSettings, patch);
      return { ...mockSettings };
    },
    async setOpenRouterKey(key: string | null): Promise<AppSettings> {
      return this.setProviderKey('openrouter', key);
    },
    async setProviderKey(providerId: string, key: string | null): Promise<AppSettings> {
      const configured = !!key?.trim();
      mockSettings.providerKeysConfigured = { ...mockSettings.providerKeysConfigured, [providerId]: configured };
      if (providerId === 'openrouter') mockSettings.openRouterKeyConfigured = configured;
      return { ...mockSettings };
    },
    async saveServerConfig(apiUrl: string, nodeToken: string, adminToken: string): Promise<void> {
      status.server.url = apiUrl.trim() || null;
      status.server.state = apiUrl.trim() ? 'active' : 'unconfigured';
      status.server.detail = apiUrl.trim() ? `Conectado · ${apiUrl.trim()}` : 'Não configurado';
      if (nodeToken.trim()) status.server.node_token_configured = true;
      if (adminToken.trim()) status.server.admin_token_configured = true;
    },
    /* F16 — provedores no mock: em memória, para o preview web exercitar a UI de configuração. */
    async listProviders(): Promise<OpenAiProviderView[]> {
      return mockProviders.map((p) => ({ ...p }));
    },
    async saveProvider(input: OpenAiProviderInput, apiKey: string | null): Promise<OpenAiProviderView[]> {
      // Mesma recusa dura do backend real: `machine` exige loopback (F16 §6.2).
      const host = describeHost(input.base_url.trim());
      if (input.trust_zone === 'machine' && host.kind !== 'loopback') {
        throw new Error(
          'A zona "Só esta máquina" exige um endereço de loopback (127.0.0.1, ::1 ou localhost). Para uma máquina remota, declare "Institucional interno" ou "Externo".',
        );
      }
      const now = new Date().toISOString();
      const id = input.id.trim() || `prov-${Math.random().toString(36).slice(2, 8)}`;
      const existing = mockProviders.find((p) => p.id === id);
      const zoneChanged = !!existing && existing.trust_zone !== input.trust_zone;
      const next: OpenAiProviderView = {
        id,
        label: input.label.trim(),
        base_url: input.base_url.trim(),
        trust_zone: input.trust_zone,
        enabled: input.enabled,
        runtime: input.runtime,
        tls_fingerprint: input.tls_fingerprint ?? existing?.tls_fingerprint ?? null,
        suspended_reason: null,
        declared_at: zoneChanged || !existing ? now : existing.declared_at,
        declared_zone_history: existing
          ? zoneChanged
            ? [...existing.declared_zone_history, { zone: input.trust_zone, at: now }]
            : existing.declared_zone_history
          : [{ zone: input.trust_zone, at: now }],
      };
      if (existing) mockProviders.splice(mockProviders.indexOf(existing), 1, next);
      else mockProviders.push(next);
      if (apiKey !== null) {
        if (apiKey.trim()) mockProviderKeys.add(id);
        else mockProviderKeys.delete(id);
      }
      syncProviderStatuses();
      return mockProviders.map((p) => ({ ...p }));
    },
    async removeProvider(providerId: string): Promise<OpenAiProviderView[]> {
      const at = mockProviders.findIndex((p) => p.id === providerId);
      if (at >= 0) mockProviders.splice(at, 1);
      mockProviderKeys.delete(providerId);
      syncProviderStatuses();
      return mockProviders.map((p) => ({ ...p }));
    },
    async testProvider(input: OpenAiProviderInput): Promise<{ ok: boolean; detail: string }> {
      return { ok: false, detail: 'teste real indisponível no preview do navegador (use o app)' };
    },
    async inspectProviderCertificate(baseUrl: string): Promise<CertificateInfo> {
      // O preview roda no navegador e não faz handshake TLS bruto. Devolvemos um certificado
      // plausível para que o fluxo de conferência/fixação seja exercitável na UI; no app o
      // valor vem do servidor de verdade (`probeCertificate`).
      if (!baseUrl.trim().startsWith('https:')) {
        throw new Error('o endereço precisa usar https para ter certificado');
      }
      const host = (() => {
        try {
          return new URL(baseUrl.trim()).hostname;
        } catch {
          return 'desconhecido';
        }
      })();
      return {
        fingerprint: 'A1:B2:C3:D4:E5:F6:07:18:29:3A:4B:5C:6D:7E:8F:90:A1:B2:C3:D4:E5:F6:07:18:29:3A:4B:5C:6D:7E:8F:90',
        pem: '-----BEGIN CERTIFICATE-----\n(exemplo do preview)\n-----END CERTIFICATE-----\n',
        subject: host,
        issuer: 'CA interna (exemplo do preview)',
        validTo: 'Dec 31 23:59:59 2027 GMT',
      };
    },
    async resumeProvider(providerId: string): Promise<OpenAiProviderView[]> {
      const p = mockProviders.find((x) => x.id === providerId);
      if (p) p.suspended_reason = null;
      syncProviderStatuses();
      return mockProviders.map((x) => ({ ...x }));
    },
    async testServerConnection(apiUrl: string): Promise<{ ok: boolean; detail: string }> {
      // Browser-preview fallback: real `fetch` against the given URL (subject to CORS —
      // the real Electron backend does a raw Node request with no such restriction).
      try {
        const res = await fetch(`${apiUrl.trim().replace(/\/$/, '')}/health`, { method: 'GET' });
        if (!res.ok) return { ok: false, detail: `HTTP ${res.status}` };
        const body = (await res.json()) as { ok?: boolean; component?: string; version?: string };
        return body.ok === true
          ? { ok: true, detail: `${body.component ?? 'servidor'} · v${body.version ?? '?'}` }
          : { ok: false, detail: 'Resposta inesperada' };
      } catch (err) {
        return { ok: false, detail: (err as Error).message };
      }
    },
    async reconnectServer(): Promise<void> {
      // Nothing to reconnect in the browser-preview mock — status is static/in-memory.
    },
    async getGlobalInstructions(): Promise<string> {
      return mockGlobalInstructions;
    },
    async saveGlobalInstructions(text: string): Promise<void> {
      mockGlobalInstructions = text;
    },
    async getProjectInstructions(projectId: string): Promise<string> {
      return mockProjectInstructions.get(projectId) ?? '';
    },
    async saveProjectInstructions(projectId: string, text: string): Promise<void> {
      mockProjectInstructions.set(projectId, text);
    },

    /* ── Workspaces (F19) ─────────────────────────────────────────────────── */
    async listWorkspaces(includeArchived = false): Promise<Workspace[]> {
      return store.listWorkspaces(includeArchived);
    },
    async getActiveWorkspace(): Promise<Workspace> {
      const id = store.activeWorkspaceId();
      const ws = store.getWorkspace(id);
      if (!ws) throw new Error('Workspace ativo não encontrado.');
      return ws;
    },
    async setActiveWorkspace(workspaceId: string): Promise<Workspace> {
      const ws = store.setActiveWorkspace(workspaceId);
      store.pushAudit('workspace.activate', `Workspace "${ws.name}" ativado.`, 'info');
      return ws;
    },
    async createWorkspace(input: CreateWorkspaceInput): Promise<Workspace> {
      const { start_from, source_workspace_id, ...rest } = input;
      if (start_from === 'duplicate') {
        if (!source_workspace_id) throw new Error('Informe o workspace de origem para duplicar.');
        return store.duplicateWorkspace(source_workspace_id, rest);
      }
      return store.createWorkspace(rest);
    },
    async updateWorkspace(id: string, patch: Partial<Workspace>): Promise<Workspace> {
      return store.updateWorkspace(id, patch);
    },
    async setWorkspaceArchived(id: string, archived: boolean): Promise<Workspace> {
      return store.setWorkspaceArchived(id, archived);
    },
    async inspectWorkspaceDeletion(id: string): Promise<WorkspaceDeletionCheck> {
      return store.inspectWorkspaceDeletion(id);
    },
    async deleteWorkspace(id: string): Promise<void> {
      store.deleteWorkspace(id);
    },
    async copySkillPackageToWorkspace(packageId: string, targetWorkspaceId: string): Promise<SkillPackage[]> {
      store.copySkillPackageToWorkspace(packageId, targetWorkspaceId);
      return store.listSkillPackages();
    },
    async copyToolPackageToWorkspace(packageId: string, targetWorkspaceId: string): Promise<ToolPackage[]> {
      store.copyToolPackageToWorkspace(packageId, targetWorkspaceId);
      return store.listToolPackages();
    },
    async listPackagePresence(packageId: string, kind: 'skill' | 'tool') {
      return store.listPackagePresence(packageId, kind);
    },

    async listProjects(): Promise<Project[]> {
      return store.listProjects();
    },
    async createProject(input): Promise<Project> {
      return store.createProject(input);
    },
    async updateProject(id, patch): Promise<Project> {
      return store.updateProject(id, patch);
    },
    async deleteProject(id): Promise<void> {
      store.deleteProject(id);
    },
    // Mesma limitação da F9/F17: mover uma pasta é I/O de verdade e só existe no desktop.
    async inspectProjectMove() {
      throw new Error('Mudar a pasta do projeto exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async moveProject() {
      throw new Error('Mudar a pasta do projeto exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async getGitState(projectId: string): Promise<GitProjectState | null> {
      return store.getGitState(projectId);
    },
    // Mock do preview: muta o estado em memória para a UI refletir init/commit sem git real.
    async gitInit(projectId: string): Promise<GitProjectState | null> {
      const state = store.getGitState(projectId);
      const project = store.listProjects().find((p) => p.project_id === projectId);
      if (!state || !project) return state;
      Object.assign(state, {
        is_git_repo: true,
        repo_root: project.root_path,
        current_branch: 'main',
        working_tree_status: { staged: 0, unstaged: 0, untracked: 1 },
      });
      return state;
    },
    async gitCommit(projectId: string, _message?: string): Promise<GitCommitResult> {
      const state = store.getGitState(projectId);
      if (!state?.is_git_repo) throw new Error('Sem repositório Git nesta pasta.');
      const s = state.working_tree_status;
      const files = s.staged + s.unstaged + s.untracked;
      if (files === 0) throw new Error('Nada para commitar.');
      Object.assign(state, {
        working_tree_status: { staged: 0, unstaged: 0, untracked: 0 },
        last_commit_hash: Math.random().toString(16).slice(2, 9),
        last_commit_at: new Date().toISOString(),
      });
      return { hash: state.last_commit_hash!, files };
    },
    // Mock do preview: gera o Markdown mas não grava arquivo (sem workspace real no browser).
    async generateMethodAnnex(
      projectId: string,
      options?: { detail?: 'summary' | 'transcript' },
    ): Promise<{ relative_path: string; markdown: string }> {
      const project = store.listProjects().find((p) => p.project_id === projectId);
      if (!project) throw new Error('Projeto não encontrado.');
      const generatedAt = new Date().toISOString();
      const markdown = buildMethodAnnex({
        project,
        sessions: store
          .listSessions()
          .filter((s) => s.project_id === projectId)
          .map((session) => ({ session, messages: store.getMessages(session.session_id) })),
        dataSources: store.listDataSources(projectId),
        audit: store.listAuditEvents(),
        git: store.getGitState(projectId),
        generatedAt,
        detail: options?.detail,
      });
      return { relative_path: methodAnnexFilename(generatedAt), markdown };
    },
    async listWorkspaceFiles(projectId: string): Promise<WorkspaceFile[]> {
      return store.listWorkspaceFiles(projectId);
    },
    async searchWorkspaceFiles(projectId: string, query: string): Promise<WorkspaceFile[]> {
      const q = query.trim().toLowerCase();
      const flat: WorkspaceFile[] = [];
      const walk = (nodes: WorkspaceFile[]): void => {
        for (const n of nodes) {
          if (n.kind === 'file' && (!q || n.relative_path.toLowerCase().includes(q))) flat.push(n);
          if (n.children) walk(n.children);
        }
      };
      walk(store.listWorkspaceFiles(projectId));
      return flat.slice(0, 30);
    },
    async readWorkspaceFile(_projectId: string, relativePath: string): Promise<WorkspaceFileContent> {
      const isPrompt = /\.(md|txt)$/i.test(relativePath);
      if (!isPrompt) {
        return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Formato não suportado.' };
      }
      // Página sintética no formato que o leitor de wiki (F3) encontra no disco —
      // frontmatter, link Markdown relativo e wikilink — para que o preview:web
      // exercite a navegação, e não só a renderização de um parágrafo solto.
      const name = relativePath.split('/').pop() ?? relativePath;
      return {
        relative_path: relativePath,
        ok: true,
        truncated: false,
        text: [
          '---',
          `title: ${name}`,
          'tags: [simulado, preview]',
          '---',
          '',
          `# ${name}`,
          '',
          `Conteúdo simulado de \`${relativePath}\` — o preview:web não lê o disco real.`,
          '',
          '## Links de exemplo',
          '',
          '- [Outra página da wiki](outra-pagina.md)',
          '- [[Nota no estilo Obsidian]]',
          '- [Site externo](https://example.org)',
          '',
          '## Tabela de exemplo',
          '',
          '| Norma | Ano | Situação |',
          '| --- | --- | --- |',
          '| CONAMA 420 | 2009 | vigente |',
          '| Lei 9.605 | 1998 | vigente |',
        ].join('\n'),
      };
    },

    async listSessions(): Promise<Session[]> {
      return store.listSessions();
    },
    async getSession(sessionId: string): Promise<Session | null> {
      return store.getSession(sessionId);
    },
    async createSession(input): Promise<Session> {
      return store.createSession(input);
    },
    async updateSession(sessionId, patch): Promise<Session> {
      return store.updateSession(sessionId, patch);
    },
    async deleteSession(sessionId): Promise<void> {
      store.deleteSession(sessionId);
    },

    async getMessages(sessionId): Promise<ChatMessage[]> {
      return store.getMessages(sessionId);
    },
    async deleteMessagesFrom(sessionId, messageId): Promise<ChatMessage[]> {
      const remaining = store.deleteMessagesFrom(sessionId, messageId);
      store.pushAudit('session.truncate', 'Mensagens removidas a partir de um ponto da conversa', 'notice');
      return remaining;
    },
    // F5 — resumo de transição mockado (preview:web): mesma orquestração do backend
    // real (nova sessão herdando projeto/persona/modelo, vínculo bidirecional, resumo
    // como primeira mensagem system), mas com o texto gerado deterministicamente.
    async summarizeAndContinue(sessionId: string): Promise<{ from: Session; to: Session }> {
      const session = store.getSession(sessionId);
      if (!session) throw new Error('Conversa não encontrada.');
      const history = store.getMessages(sessionId);
      if (history.length === 0) throw new Error('A conversa ainda não tem mensagens para resumir.');

      const summary = mockHandoffSummary(session, history);

      const to = store.createSession({
        title: continuationTitle(session.title),
        project_id: session.project_id,
        persona_id: session.persona_id,
        provider: session.provider,
        model: session.model,
        inference_path: session.inference_path,
        inference_policy: session.inference_policy,
        storage_policy: session.storage_policy,
        redaction_policy: session.redaction_policy,
        continued_from_session_id: session.session_id,
      });
      store.appendMessage({
        message_id: uid('msg'),
        session_id: to.session_id,
        role: 'system',
        content: summary,
        mentions: [],
        model: session.model,
        inference_path: session.inference_path,
        streaming: false,
        created_at: new Date().toISOString(),
        tool_call_ids: [],
        diff_proposal_id: null,
      });
      const from = store.updateSession(sessionId, { continued_to_session_id: to.session_id });
      store.pushAudit(
        'session.continue',
        `Sessão "${session.title}" continuada em "${to.title}" (resumo de transição gerado por ${session.model})`,
        'notice',
      );
      return { from, to: store.getSession(to.session_id)! };
    },

    async sendMessage(input: SendMessageInput): Promise<void> {
      const session = store.getSession(input.session_id);
      if (!session) throw new Error('session not found');
      const images = input.images ?? [];
      const userMsg: ChatMessage = {
        message_id: uid('msg'),
        session_id: input.session_id,
        role: 'user',
        content: input.content,
        mentions: input.mentions,
        ...(images.length > 0 ? { images } : {}),
        streaming: false,
        created_at: new Date().toISOString(),
        tool_call_ids: [],
        diff_proposal_id: null,
      };
      store.appendMessage(userMsg);
      // Fire-and-forget; the renderer follows progress via harness events.
      void adapter.run(session, input.content, input.mentions);
    },

    // F11 — mock do preview: sem disco real no navegador, a "gravação" fica em memória
    // (data URL por image_id/relative_path); exercita UI, contrato e miniatura no histórico.
    async savePastedImage(sessionId, bytesBase64, mimeType): Promise<ImageAttachment> {
      const session = store.getSession(sessionId);
      if (!session) throw new Error('Conversa não encontrada.');
      const mime = ImageAttachmentMime.safeParse(mimeType.toLowerCase() === 'image/jpg' ? 'image/jpeg' : mimeType.toLowerCase());
      if (!mime.success) throw new Error(`Formato de imagem não suportado: ${mimeType}. Use PNG, JPEG, WebP ou GIF.`);
      const sizeBytes = Math.floor((bytesBase64.length * 3) / 4);
      if (sizeBytes > IMAGE_ATTACHMENT_MAX_BYTES) {
        throw new Error(`Imagem excede o limite de ${Math.round(IMAGE_ATTACHMENT_MAX_BYTES / (1024 * 1024))} MB por imagem colada.`);
      }
      const image_id = uid('img');
      const ext = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'image/gif': 'gif' }[mime.data];
      const relative_path = `.pleiades/pasted-images/${image_id}.${ext}`;
      mockPastedImages.set(relative_path, `data:${mime.data};base64,${bytesBase64}`);
      mockPastedImagePathById.set(image_id, relative_path);
      store.pushAudit('image.paste', `Imagem colada registrada em ${relative_path} (mock do preview)`, 'info');
      return {
        image_id,
        relative_path,
        mime_type: mime.data,
        width: null,
        height: null,
        size_bytes: sizeBytes,
        source: 'clipboard',
        created_at: new Date().toISOString(),
      };
    },
    // Anexos de avulsa: no preview não há diálogo nativo nem disco — devolve menções
    // sintéticas para exercitar chips/contrato quando chamado programaticamente.
    async importAttachedFiles(sessionId, absolutePaths): Promise<FileMention[]> {
      const session = store.getSession(sessionId);
      if (!session) throw new Error('Conversa não encontrada.');
      if (session.project_id) throw new Error('Conversas de projeto anexam arquivos do próprio workspace (botões @/+).');
      return absolutePaths.map((abs) => {
        const name = abs.split('/').pop() || 'arquivo';
        return {
          file_id: uid('att'),
          label: `@${name}`,
          relative_path: `attachments/${name}`,
          hash: null,
          size_bytes: null,
          attach: true,
        };
      });
    },
    async discardPastedImage(imageId): Promise<void> {
      const rel = mockPastedImagePathById.get(imageId);
      mockPastedImagePathById.delete(imageId);
      if (rel) mockPastedImages.delete(rel);
    },
    async readPastedImage(_sessionId, relativePath): Promise<string | null> {
      return mockPastedImages.get(relativePath) ?? null;
    },

    async stopGeneration(sessionId: string): Promise<void> {
      adapter.stop(sessionId);
    },

    async listPersonas(): Promise<Persona[]> {
      return store.listPersonas();
    },
    async savePersona(input: SavePersonaInput): Promise<Persona> {
      const isUpdate = !!input.persona_id;
      const persona = store.savePersona(input);
      store.pushAudit(
        'persona.save',
        `Persona "${persona.name}" ${isUpdate ? 'atualizada' : 'criada'} (prompt sha256:${sha256Hex(persona.system_prompt).slice(0, 12)}…)`,
        'info',
      );
      return persona;
    },
    async deletePersona(personaId: string): Promise<void> {
      store.deletePersona(personaId);
      store.pushAudit('persona.delete', `Persona ${personaId} removida`, 'notice');
    },
    async importPersonas(json: string): Promise<Persona[]> {
      const list = store.importPersonas(json);
      store.pushAudit('persona.import', 'Personas importadas de arquivo JSON', 'notice');
      return list;
    },

    async listPromptTemplates(): Promise<PromptTemplate[]> {
      return store.listPromptTemplates();
    },
    async savePromptTemplate(input: SavePromptTemplateInput): Promise<PromptTemplate> {
      const isUpdate = !!input.template_id;
      const tpl = store.savePromptTemplate(input);
      store.pushAudit('template.save', `Template "${tpl.title}" ${isUpdate ? 'atualizado' : 'criado'}`, 'info');
      return tpl;
    },
    async deletePromptTemplate(templateId: string): Promise<void> {
      store.deletePromptTemplate(templateId);
      store.pushAudit('template.delete', `Template ${templateId} removido`, 'notice');
    },
    async markTemplateUsed(templateId: string): Promise<void> {
      store.markTemplateUsed(templateId);
    },
    async importPromptTemplates(json: string): Promise<PromptTemplate[]> {
      const list = store.importPromptTemplates(json);
      store.pushAudit('template.import', 'Templates importados de arquivo JSON', 'notice');
      return list;
    },

    /* F9 — o pacote de recursos é um artefato no sistema de arquivos, que o
     * `preview:web` não tem. O mock recusa com a mesma mensagem que a UI mostraria,
     * mantendo a tela navegável para revisão de design (limitação prevista em §9). */
    async exportResourceBundle() {
      throw new Error('Exportar pacote de recursos exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async previewResourceBundle() {
      throw new Error('Importar pacote de recursos exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async importResourceBundle() {
      throw new Error('Importar pacote de recursos exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },

    // F17 — mesma limitação da F9: no `preview:web` a seleção é navegável, mas gravar e
    // ler o pacote é I/O de verdade e só existe no desktop.
    async exportProjectBundle() {
      throw new Error('Exportar projeto exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async previewProjectBundle() {
      throw new Error('Importar projeto exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async estimateProjectBundle() {
      throw new Error('Estimar o tamanho do pacote exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },
    async importProjectBundle() {
      throw new Error('Importar projeto exige o aplicativo desktop (o preview no navegador não acessa arquivos).');
    },

    async listSkillPackages(): Promise<SkillPackage[]> {
      return store.listSkillPackages();
    },
    async installSkillPackage(source) {
      try {
        const pkg = store.installSkillPackage(source);
        store.pushAudit('skill.install', `Pacote "${pkg.name}" instalado (${source.kind})`, 'notice');
        return { ok: true, pkg, packages: store.listSkillPackages() };
      } catch (err) {
        return { ok: false, error: (err as Error).message, packages: store.listSkillPackages() };
      }
    },
    async updateSkillPackage(packageId, source) {
      const previous = store.listSkillPackages().find((p) => p.skill_package_id === packageId);
      try {
        const { pkg, changed } = store.updateSkillPackage(packageId, source);
        store.pushAudit(
          'skill.update',
          changed
            ? `Pacote "${pkg.name}" atualizado (${previous?.version ?? '?'} → ${pkg.version})`
            : `Pacote "${pkg.name}" reinstalado sem mudança de conteúdo (${pkg.version})`,
          'notice',
        );
        return { ok: true, pkg, previous_version: previous?.version, changed, packages: store.listSkillPackages() };
      } catch (err) {
        return {
          ok: false,
          error: (err as Error).message,
          previous_version: previous?.version,
          packages: store.listSkillPackages(),
        };
      }
    },
    async setSkillPackageEnabled(packageId, enabled) {
      const list = store.setSkillPackageEnabled(packageId, enabled);
      store.pushAudit('skill.toggle', `Pacote ${packageId} ${enabled ? 'habilitado' : 'desabilitado'}`, 'info');
      return list;
    },
    async removeSkillPackage(packageId) {
      const list = store.removeSkillPackage(packageId);
      store.pushAudit('skill.remove', `Pacote ${packageId} removido`, 'notice');
      return list;
    },
    async listImportableSkills() {
      return store.listImportableSkills();
    },
    async importSkill(name) {
      const list = store.importSkill(name);
      store.pushAudit('skill.import', `Skill "${name}" importada de ~/.agents/skills`, 'notice');
      return list;
    },

    async listToolPackages() {
      return store.listToolPackages();
    },
    async installToolPackage(source) {
      try {
        const pkg = store.installToolPackage(source);
        store.pushAudit('tool.install', `Ferramenta "${pkg.name}" instalada (${source.kind})`, 'notice');
        return { ok: true, pkg, packages: store.listToolPackages() };
      } catch (err) {
        return { ok: false, error: (err as Error).message, packages: store.listToolPackages() };
      }
    },
    async setToolPackageEnabled(toolId, enabled) {
      const list = store.setToolPackageEnabled(toolId, enabled);
      store.pushAudit('tool.toggle', `Ferramenta ${toolId} ${enabled ? 'habilitada' : 'desabilitada'}`, 'info');
      return list;
    },
    async removeToolPackage(toolId) {
      const list = store.removeToolPackage(toolId);
      store.pushAudit('tool.remove', `Ferramenta ${toolId} removida`, 'notice');
      return list;
    },
    async checkToolRequirements(toolId) {
      return store.checkToolRequirements(toolId);
    },
    async getToolConfig(toolId) {
      return mockToolConfigStatus(toolId);
    },
    async setToolConfig(toolId, values, secrets) {
      store.setToolConfigValues(toolId, values);
      if (secrets && Object.keys(secrets).length > 0) store.setToolSecretsMock(toolId, secrets);
      store.pushAudit('tool.config', `Configuração da ferramenta ${toolId} atualizada`, 'info');
      return mockToolConfigStatus(toolId);
    },

    async describeDataFile(projectId, relativePath) {
      // Mock: sem DuckDB no preview — devolve uma estrutura plausível para a aba Dados.
      void projectId;
      const base = relativePath.split('/').pop() ?? relativePath;
      const ext = base.includes('.') ? base.slice(base.lastIndexOf('.') + 1).toLowerCase() : 'csv';
      const format = (['csv', 'parquet', 'xlsx'].includes(ext) ? ext : ext === 'pq' ? 'parquet' : ext === 'xls' ? 'xlsx' : ['sqlite', 'db', 'duckdb'].includes(ext) ? 'sqlite' : 'csv') as 'csv' | 'parquet' | 'xlsx' | 'sqlite';
      const viewName = base.replace(/\.[^.]+$/, '').toLowerCase().replace(/[^a-z0-9_]/g, '_') || 'fonte';
      const columns = [
        { name: 'id', type: 'BIGINT' },
        { name: 'nome', type: 'VARCHAR' },
        { name: 'valor', type: 'DOUBLE' },
        { name: 'data', type: 'DATE' },
      ];
      return {
        relative_path: relativePath,
        format,
        view_name: viewName,
        tables:
          format === 'sqlite'
            ? [
                { name: `${viewName}.clientes`, row_count: 128, columns },
                { name: `${viewName}.pedidos`, row_count: 1043, columns },
              ]
            : [{ name: viewName, row_count: 512, columns }],
      };
    },

    /* ── Base de conhecimento (F3 — validação sobre a árvore mock; sem disco real) ── */
    async listKnowledgeBundles(projectId: string): Promise<KnowledgeBundle[]> {
      return store.listKnowledgeBundles(projectId);
    },
    async listWorkspaceKnowledgeBundles(): Promise<KnowledgeBundle[]> {
      return store.listWorkspaceKnowledgeBundles();
    },
    /**
     * F19 Fase 2c — leitura roteada pelo BUNDLE. O mock não tem disco (o conteúdo é a mesma
     * página sintética do `readWorkspaceFile`), então o que a paridade exercita aqui é o
     * roteamento: que o leitor chame ancorado no dono certo, e que uma wiki de outro
     * Workspace seja recusada em vez de servida.
     */
    async readKnowledgeFile(bundleId: string, relativePath: string): Promise<WorkspaceFileContent> {
      const bundle = store.getKnowledgeBundle(bundleId);
      if (!bundle) {
        return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Wiki não encontrada.' };
      }
      if (!bundle.project_id && bundle.workspace_id !== store.activeWorkspaceId()) {
        return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Esta wiki pertence a outro workspace.' };
      }
      return this.readWorkspaceFile(bundle.project_id ?? '', relativePath);
    },
    async registerKnowledgeBundle(input: RegisterKnowledgeBundleInput): Promise<KnowledgeBundle> {
      // Mesma resolução de dono do backend real (F19 Fase 2 §4) — o mock só troca a árvore
      // de arquivos por uma em memória, e é essa paridade que faz o preview exercitar o
      // fluxo de verdade em vez de uma imitação dele.
      if (input.project_id && input.workspace_id) {
        throw new Error('Informe projeto OU workspace como dono da wiki, nunca os dois.');
      }
      const owner = input.workspace_id
        ? (() => {
            const ws = store.getWorkspace(input.workspace_id!);
            if (!ws) throw new Error('Workspace não encontrado.');
            if (ws.workspace_id !== store.activeWorkspaceId()) {
              throw new Error('Só é possível registrar uma wiki no workspace ativo.');
            }
            return {
              kind: 'workspace' as const,
              id: ws.workspace_id,
              name: ws.name,
              rootPath: `~/.pleiades/workspaces/${ws.workspace_id}/knowledge`,
              siblings: store.listWorkspaceKnowledgeBundles(),
              possessive: 'deste workspace',
            };
          })()
        : (() => {
            if (!input.project_id) throw new Error('Informe projeto ou workspace como dono da wiki.');
            const project = store.getProject(input.project_id);
            if (!project) throw new Error('Projeto não encontrado.');
            return {
              kind: 'project' as const,
              id: project.project_id,
              name: project.name,
              rootPath: project.root_path,
              siblings: store.listKnowledgeBundles(project.project_id),
              possessive: 'deste projeto',
            };
          })();
      // rel vazio = raiz do dono inteira como wiki (mesma regra do backend real).
      const rel = normalizeRelativeFolder(input.root_relative_path);
      const label = knowledgeRootLabel(rel, owner.kind === 'workspace' ? 'workspace' : 'project');
      if (owner.siblings.some((b) => b.root_relative_path === rel)) {
        throw new Error(`A pasta "${label}" já está registrada como wiki ${owner.possessive}.`);
      }
      let createdSkeleton = false;
      const roots =
        owner.kind === 'workspace' ? store.workspaceKnowledgeTree(owner.id) : store.listWorkspaceFiles(owner.id);
      const candidates = input.entry_file?.trim() ? [input.entry_file.trim()] : OKF_ENTRY_CANDIDATES;
      const findEntry = (nodes: WorkspaceFile[]): string | undefined =>
        candidates.find((name) =>
          nodes.some((c) => c.kind === 'file' && c.name.toLowerCase() === name.toLowerCase()),
        );
      let children = rel ? findDirNode(roots, rel)?.children ?? null : roots;
      // create_if_missing cobre a pasta e o sumário (a raiz sempre existe — falta o sumário).
      if (input.create_if_missing && (!children || !findEntry(children))) {
        children =
          owner.kind === 'workspace'
            ? store.createWorkspaceKnowledgeSkeleton(owner.id, rel, input.entry_file?.trim() || 'index.md')
            : store.createKnowledgeSkeleton(owner.id, rel, input.entry_file?.trim() || 'index.md');
        createdSkeleton = true;
      }
      if (!children) throw new Error(`Pasta não encontrada no projeto: ${rel}`);
      const entryFile = findEntry(children);
      if (!entryFile) {
        throw new Error(
          input.entry_file?.trim()
            ? `Não encontrei "${input.entry_file.trim()}" em ${label}. Confira o nome do arquivo de sumário.`
            : `A pasta "${label}" não tem um sumário na raiz (${OKF_ENTRY_CANDIDATES.join(', ')}). ` +
              'O padrão OKF navega a wiki a partir de um sumário — crie o arquivo listando as páginas, ou informe o nome do sumário existente.',
        );
      }
      const bundle = KnowledgeBundle.parse({
        bundle_id: uid('kb'),
        project_id: owner.kind === 'project' ? owner.id : null,
        workspace_id: owner.kind === 'workspace' ? owner.id : null,
        name: input.name.trim() || rel.split('/').pop() || owner.name,
        root_path: rel ? `${owner.rootPath}/${rel}` : owner.rootPath,
        root_relative_path: rel,
        entry_file: entryFile,
        doc_count: countMarkdownFiles(children),
        registered_at: new Date().toISOString(),
      });
      store.addKnowledgeBundle(bundle);
      store.pushAudit(
        'knowledge.register',
        `Wiki "${bundle.name}" ${createdSkeleton ? 'criada e registrada' : 'registrada'} em ${label} (${bundle.doc_count} página(s), sumário ${bundle.entry_file})`,
        'notice',
      );
      return bundle;
    },
    async removeKnowledgeBundle(bundleId: string): Promise<void> {
      const bundle = store.getKnowledgeBundle(bundleId);
      store.removeKnowledgeBundle(bundleId);
      store.pushAudit('knowledge.remove', `Wiki ${bundle ? `"${bundle.name}"` : bundleId} removida do registro (arquivos preservados)`, 'notice');
    },
    async proposeKnowledgePageUpdate() {
      throw new Error('Salvar aprendizado exige o aplicativo desktop (o preview não grava arquivos).');
    },
    async saveKnowledgePageUpdate() {
      throw new Error('Salvar aprendizado exige o aplicativo desktop (o preview não grava arquivos).');
    },

    /* ── Rotinas em batch (F6 — runner mock: mesma orquestração, respostas simuladas) ── */
    async listRoutines(): Promise<Routine[]> {
      return store.listRoutines();
    },
    async saveRoutine(input: SaveRoutineInput): Promise<Routine> {
      const project = store.getProject(input.project_id);
      if (!project) throw new Error('Projeto não encontrado.');
      const existing = input.routine_id ? store.getRoutine(input.routine_id) : undefined;
      const isUpdate = !!existing;
      // Mesma regra do backend real: mover a rotina re-deriva a rota da política do destino
      // (§5.1) e só é permitido quando nenhuma execução da rotina está viva.
      const moved = !!existing && existing.project_id !== input.project_id;
      const fromName = moved ? store.getProject(existing!.project_id)?.name ?? existing!.project_id : '';
      let patch = input;
      if (existing && moved) {
        const live = store.listBatchRuns().filter((r) => r.routine_id === existing.routine_id && isLiveBatchRun(r.status));
        if (live.length > 0) {
          throw new Error(
            `Esta rotina tem execução não concluída (${live
              .map((r) => BATCH_RUN_STATUS_LABEL[r.status].toLowerCase())
              .join(', ')}). Conclua ou pare a execução antes de mover a rotina para outro projeto.`,
          );
        }
        patch = rebaseRoutineToProject(input, project.default_inference_policy);
      }
      // Mesmo gate do backend real: a rota da rotina nunca amplia o sigilo do PROJETO —
      // validado sobre o `patch` já reprojetado. Ver realBackend.saveRoutine (inclusive o
      // porquê de o teto da persona não entrar aqui).
      const requested = patch.inference_route ?? existing?.inference_route ?? project.default_inference_policy;
      const requestedPath = patch.inference_path ?? (input.routine_id ? existing?.inference_path : null) ?? null;
      // `openai_compat` exige checagem por ENDPOINT (a custódia é declarada por provedor);
      // no preview o inventário mock carrega a zona no próprio endpoint.
      const zones = effectiveAllowedZones([project.secrecy_profile]);
      const zone =
        requestedPath === 'openai_compat'
          ? zoneOf(inventory.list().find((m) => m.model_id === patch.model) ?? { inference_path: 'openai_compat' })
          : null;
      const allowed =
        requestedPath === 'openai_compat'
          ? zone !== null && zones.includes(zone)
          : isModeAllowed(requested, [project.secrecy_profile]);
      if (!allowed) {
        throw new Error(
          requestedPath === 'openai_compat' && zone === null
            ? 'O servidor OpenAI-compat deste modelo não está utilizável (removido, desabilitado ou suspenso). Escolha outro modelo.'
            : `A rota "${requested}" não é permitida pelo sigilo do projeto. Escolha um modelo compatível.`,
        );
      }
      const routine = store.saveRoutine(patch, project.default_inference_policy);
      store.pushAudit(
        'routine.save',
        moved
          ? `Rotina "${routine.name}" movida do projeto "${fromName}" para "${project.name}" (rota redefinida: ${routine.inference_route})`
          : `Rotina "${routine.name}" ${isUpdate ? 'atualizada' : 'criada'} (rota: ${routine.inference_route})`,
        'notice',
      );
      return routine;
    },
    async deleteRoutine(routineId: string): Promise<void> {
      store.deleteRoutine(routineId);
      store.pushAudit('routine.delete', `Rotina ${routineId} removida`, 'notice');
    },
    async previewBatchInput(projectId: string, input: BatchInput): Promise<string[]> {
      return resolveBatchInputFiles(store.listWorkspaceFiles(projectId), input);
    },
    async startBatchRun(routineId, input, options): Promise<BatchRun> {
      const routine = store.getRoutine(routineId);
      if (!routine) throw new Error('Rotina não encontrada.');
      const files = resolveBatchInputFiles(store.listWorkspaceFiles(routine.project_id), input);
      if (files.length === 0) throw new Error('Nenhum arquivo corresponde ao conjunto de entradas.');
      const processed = options?.skip_processed !== false ? store.succeededItemRefs(routineId) : new Set<string>();
      const now = new Date().toISOString();
      const runId = uid('brun');
      const items: BatchRunItem[] = files.map((file) => ({
        item_id: uid('bit'),
        run_id: runId,
        input_ref: file,
        session_id: null,
        status: processed.has(file) ? 'skipped' : 'pending',
        error: null,
        summary: processed.has(file) ? 'Já processado com sucesso em execução anterior.' : '',
        output_path: null,
      }));
      const schedule: BatchSchedule = options?.schedule ?? { kind: 'now' };
      const immediate = schedule.kind === 'now' || Date.parse(schedule.start_at) <= Date.now();
      const run = store.createBatchRun(
        {
          run_id: runId,
          routine_id: routineId,
          project_id: routine.project_id,
          input,
          schedule,
          items_total: files.length,
          max_concurrency: effectiveConcurrency(options?.max_concurrency ?? routine.max_concurrency),
          status: immediate ? 'running' : 'scheduled',
          created_at: now,
          started_at: immediate ? now : null,
          finished_at: null,
          summary: '',
          summary_session_id: null,
        },
        items,
      );
      store.touchRoutineRun(routineId);
      store.pushAudit(
        'routine.run',
        immediate
          ? `Rotina "${routine.name}" disparada sobre ${files.length} arquivo(s)`
          : `Rotina "${routine.name}" agendada — ${files.length} arquivo(s)`,
        'notice',
      );
      if (immediate) void runMockBatch(runId);
      else armScheduleTimer(run);
      return run;
    },
    async listBatchRuns(): Promise<BatchRun[]> {
      return store.listBatchRuns();
    },
    async getBatchRun(runId: string): Promise<BatchRun | null> {
      return store.getBatchRun(runId);
    },
    async listBatchRunItems(runId: string): Promise<BatchRunItem[]> {
      return store.listBatchRunItems(runId);
    },
    async stopBatchRun(runId: string): Promise<void> {
      const run = store.getBatchRun(runId);
      if (run?.status === 'scheduled') {
        const timer = scheduleTimers.get(runId);
        if (timer) clearTimeout(timer);
        scheduleTimers.delete(runId);
        store.updateBatchRun(runId, {
          status: 'cancelled',
          finished_at: new Date().toISOString(),
          summary: 'Agendamento cancelado pelo usuário.',
        });
        return;
      }
      batchStopRequests.add(runId);
      for (const [sid, activeRunId] of batchActiveSession) {
        if (activeRunId === runId) adapter.stop(sid);
      }
    },
    async resumeBatchRun(runId: string): Promise<BatchRun> {
      const run = store.getBatchRun(runId);
      if (!run) throw new Error('Execução não encontrada.');
      if (run.status === 'scheduled') {
        beginScheduledRun(runId);
        return store.getBatchRun(runId)!;
      }
      if (run.status !== 'paused') throw new Error('Só execuções pausadas ou agendadas podem ser iniciadas.');
      const updated = store.updateBatchRun(runId, { status: 'running' });
      void runMockBatch(runId);
      return updated;
    },

    /* ── F13 — applets governados (mock: galeria para o preview web) ────────── */
    async listApplets(): Promise<AppletSummary[]> {
      return [
        {
          tool_package_id: 'applet_demo_painel',
          name: 'painel_de_dados',
          title: 'Painel de dados',
          description: 'Dashboard com tabelas e gráficos fixados das conversas (F4), re-executados ao abrir.',
          version: '0.1.0',
          icon: '📊',
          category: 'análise',
          permissions: { filesystem: 'workspace_read', network: false, runs_external_binary: false },
          has_inference: false,
          enabled: true,
          disabled_reason: null,
        },
        {
          tool_package_id: 'applet_demo_triagem',
          name: 'triagem_entidades',
          title: 'Triagem de entidades',
          description: 'Revisa entidades extraídas (CPF, CNPJ, IP…) com aprovação item a item.',
          version: '1.0.0',
          icon: '🔍',
          category: 'análise',
          permissions: { filesystem: 'workspace_write', network: false, runs_external_binary: false },
          has_inference: true,
          enabled: false,
          disabled_reason: 'desabilitado em Skills & Ferramentas',
        },
      ];
    },
    async openApplet(): Promise<AppletSessionInfo> {
      throw new Error('Applets abrem no app desktop — o preview web mostra só a galeria.');
    },
    async closeApplet(): Promise<void> {},

    async listAuditEvents(): Promise<AuditEvent[]> {
      return store.listAuditEvents();
    },

    async resolvePermission(requestId, decision): Promise<void> {
      adapter.resolvePermission(requestId, decision);
      store.pushAudit(
        'permission.' + (decision === 'approved' ? 'grant' : 'deny'),
        `Permissão ${decision === 'approved' ? 'concedida' : 'negada'} (${requestId})`,
        'notice',
      );
    },
    async resolveDiff(proposalId, decisions): Promise<void> {
      const approved = Object.values(decisions).filter((d) => d === 'approved').length;
      const rejected = Object.values(decisions).filter((d) => d === 'rejected').length;
      store.pushAudit(
        'patch.apply',
        `Diff ${proposalId}: ${approved} arquivo(s) aplicados, ${rejected} recusado(s)`,
        'notice',
      );
    },

    onHarnessEvent(cb): () => void {
      return adapter.on(cb);
    },
    tapEvents(cb): () => void {
      return adapter.on(cb);
    },
  };
}

/** Localiza um nó de diretório pelo caminho relativo na árvore mock do workspace (F3). */
function findDirNode(nodes: WorkspaceFile[], relativePath: string): WorkspaceFile | null {
  for (const n of nodes) {
    if (n.kind === 'dir') {
      if (n.relative_path === relativePath) return n;
      const inner = n.children ? findDirNode(n.children, relativePath) : null;
      if (inner) return inner;
    }
  }
  return null;
}

/** Conta páginas .md sob um conjunto de nós da árvore mock (F3 — doc_count derivado). */
function countMarkdownFiles(nodes: WorkspaceFile[]): number {
  let count = 0;
  const walk = (list: WorkspaceFile[]): void => {
    for (const n of list) {
      if (n.kind === 'file' && n.name.toLowerCase().endsWith('.md')) count += 1;
      if (n.children) walk(n.children);
    }
  };
  walk(nodes);
  return count;
}

/**
 * Resumo de transição determinístico para o preview de navegador (F5 §8 — "funciona no
 * preview:web com resumo mockado"). Segue as mesmas regras de conteúdo do prompt real:
 * apenas caminhos de arquivos, nunca conteúdo integral nem logs brutos.
 */
function mockHandoffSummary(session: Session, history: ChatMessage[]): string {
  const convo = history.filter((m) => m.role === 'user' || m.role === 'assistant');
  const truncated = convo.length > HANDOFF_MAX_MESSAGES;
  const recent = truncated ? convo.slice(-HANDOFF_MAX_MESSAGES) : convo;
  const firstUser = recent.find((m) => m.role === 'user');
  const last = recent[recent.length - 1];
  const paths = [...new Set(recent.flatMap((m) => m.mentions.map((f) => f.relative_path)))];
  const excerpt = (text: string | undefined): string =>
    (text ?? '').replace(/\s+/g, ' ').trim().slice(0, 160) || '(sem texto)';

  const parts = [
    `## Objetivo da conversa\n${firstUser ? `- ${excerpt(firstUser.content)}` : `- Continuar o trabalho de "${session.title}".`}`,
    `## Decisões tomadas\n- Escopo alinhado ao longo de ${convo.length} mensagem(ns) nesta conversa.`,
    `## Estado atual\n- Última interação (${last?.role === 'user' ? 'usuário' : 'assistente'}): "${excerpt(last?.content)}"`,
    `## Pendências e próximos passos\n- Retomar deste ponto na nova conversa, re-mencionando com @ os arquivos necessários.`,
    `## Arquivos e artefatos relevantes\n${paths.length > 0 ? paths.map((p) => `- \`${p}\``).join('\n') : '- Nenhum arquivo mencionado.'}`,
  ];
  if (truncated) parts.push(handoffTruncationNotice());
  return parts.join('\n\n');
}
