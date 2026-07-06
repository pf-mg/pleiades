/**
 * Composes the PLEIADES packages into a single PleiadesClient.
 *
 * The same factory runs in the Electron main process (exposed to the renderer over IPC)
 * and as an in-renderer fallback for `npm run preview:web` (browser, no Electron). Because
 * both paths share this code, the UI behaves identically whether or not Electron is present.
 */
import {
  type AppSettings,
  type AuditEvent,
  type ChatMessage,
  continuationTitle,
  type GitProjectState,
  HANDOFF_MAX_MESSAGES,
  handoffTruncationNotice,
  type HarnessEvent,
  type ModelEndpoint,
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
  type SystemStatus,
  type WorkspaceFile,
  type WorkspaceFileContent,
} from '@pleiades/contracts';
import { ModelInventory, seedSystemStatus } from '@pleiades/core';
import { HarnessAdapter } from '@pleiades/harness-adapter';
import { ProjectStore, uid } from '@pleiades/project-store';

export interface Backend extends PleiadesClient {
  /** Raw event tap for the IPC bridge to forward to the renderer. */
  tapEvents(cb: (e: HarnessEvent) => void): () => void;
}

export function createBackend(): Backend {
  const store = new ProjectStore();
  const inventory = new ModelInventory();
  const adapter = new HarnessAdapter();
  const status: SystemStatus = seedSystemStatus();
  const mockSettings: AppSettings = {
    piTimeoutSeconds: 300,
    openRouterKeyConfigured: false,
    providerKeysConfigured: {},
    analysisRowLimit: 10_000,
    analysisSampleLimit: 200,
    analysisTimeoutSeconds: 30,
  };
  let mockGlobalInstructions = '';
  const mockProjectInstructions = new Map<string, string>();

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
    async getGitState(projectId: string): Promise<GitProjectState | null> {
      return store.getGitState(projectId);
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
      return {
        relative_path: relativePath,
        ok: true,
        truncated: false,
        text: `Conteúdo simulado de "${relativePath}" (preview:web não lê o disco real).`,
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
      const userMsg: ChatMessage = {
        message_id: uid('msg'),
        session_id: input.session_id,
        role: 'user',
        content: input.content,
        mentions: input.mentions,
        streaming: false,
        created_at: new Date().toISOString(),
        tool_call_ids: [],
        diff_proposal_id: null,
      };
      store.appendMessage(userMsg);
      // Fire-and-forget; the renderer follows progress via harness events.
      void adapter.run(session, input.content, input.mentions);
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

    async listDataSources(projectId) {
      return store.listDataSources(projectId);
    },
    async registerDataSource(projectId, relativePath) {
      const source = store.registerDataSource(projectId, relativePath);
      store.pushAudit('data.register', `Fonte de dados "${source.view_name}" (${relativePath}) registrada`, 'notice');
      return source;
    },
    async removeDataSource(sourceId) {
      store.removeDataSource(sourceId);
      store.pushAudit('data.remove', `Fonte de dados ${sourceId} removida`, 'notice');
    },
    async refreshDataSource(sourceId) {
      const source = store.refreshDataSource(sourceId);
      store.pushAudit('data.refresh', `Fonte de dados "${source.view_name}" atualizada`, 'info');
      return source;
    },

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
