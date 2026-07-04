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
  type GitProjectState,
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
  const mockSettings: AppSettings = { piTimeoutSeconds: 300, openRouterKeyConfigured: false, providerKeysConfigured: {} };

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

    async listProjects(): Promise<Project[]> {
      return store.listProjects();
    },
    async createProject(input): Promise<Project> {
      return store.createProject(input);
    },
    async getGitState(projectId: string): Promise<GitProjectState | null> {
      return store.getGitState(projectId);
    },
    async listWorkspaceFiles(projectId: string): Promise<WorkspaceFile[]> {
      return store.listWorkspaceFiles(projectId);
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
