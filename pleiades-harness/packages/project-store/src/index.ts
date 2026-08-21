/**
 * @pleiades/project-store — in-memory store for projects, sessions, messages, Git and skills.
 *
 * MVP scaffold (GUI-first): state is seeded and held in memory so the desktop UI is fully
 * demonstrable end-to-end. The production target is SQLite via better-sqlite3 (spec §9.4),
 * with clear-by-default content and optional redaction/encryption.
 */
import {
  type AuditEvent,
  type AuditScope,
  type ChatMessage,
  type CreateProjectInput,
  type GitProjectState,
  type InferencePath,
  type InferenceMode,
  type ModelProvider,
  Persona,
  type Project,
  PromptTemplate,
  type SavePersonaInput,
  type SavePromptTemplateInput,
  buildSystemPersonas,
  type DataSource,
  KnowledgeBundle,
  effectiveAllowedPaths,
  pathForMode,
  parsePersonasExport,
  parsePromptTemplatesExport,
  type SecrecyProfile,
  type Session,
  sha256Hex,
  type ImportableSkill,
  type SkillInstallSource,
  type SkillPackage,
  type ToolManifest,
  type ToolPackage,
  type ToolRequirementsResult,
  type WorkspaceFile,
  Routine,
  type BatchRun,
  type BatchRunItem,
  type SaveRoutineInput,
  type Workspace,
  type WorkspaceDeletionCheck,
  WORKSPACE_DEFAULT_ID,
  workspaceSlug,
} from '@pleiades/contracts';

let idSeq = 0;
export const uid = (prefix: string): string =>
  `${prefix}_${(++idSeq).toString(36)}${Math.random().toString(36).slice(2, 7)}`;

const iso = (offsetMs = 0): string => new Date(Date.now() + offsetMs).toISOString();

function inferenceForSecrecy(profile: SecrecyProfile): {
  provider: ModelProvider;
  model: string;
  mode: InferenceMode;
  path: InferencePath;
} {
  switch (profile) {
    case 'institutional_internal':
      return { provider: 'pleiades_server', model: 'PLEIADES-Forense-70B', mode: 'pleiades_server_allowed', path: 'pleiades_server' };
    case 'pi_subscriptions_allowed':
      return { provider: 'pi_authenticated_provider', model: 'openai-codex/gpt-5.5', mode: 'pi_authenticated_providers_allowed', path: 'pi_provider' };
    case 'local_strict':
    case 'mixed_controlled':
    default:
      return { provider: 'local', model: 'qwen2.5:14b', mode: 'local_only', path: 'local_only' };
  }
}

function modeForProvider(provider: ModelProvider): InferenceMode {
  switch (provider) {
    case 'pleiades_server':
      return 'pleiades_server_allowed';
    case 'pi_authenticated_provider':
    case 'future_provider':
      return 'pi_authenticated_providers_allowed';
    default:
      return 'local_only';
  }
}

const dedupe = (values: string[]): string[] => [...new Set(values)];
const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;

export class ProjectStore {
  private workspaces: Workspace[] = [];
  private projects: Project[] = [];
  private git = new Map<string, GitProjectState>();
  private files = new Map<string, WorkspaceFile[]>();
  private sessions: Session[] = [];
  private messages = new Map<string, ChatMessage[]>();
  /**
   * Skills e ferramentas POR Workspace (F19 §7.1). No `JsonStore` a separação é física —
   * um diretório por ambiente; aqui, que é o mock do `preview:web`, são listas separadas.
   * Getter/setter em vez de campo para os ~18 pontos de uso continuarem escrevendo
   * `this.skills`, exatamente como os getters de diretório do store real.
   */
  private skillsByWorkspace = new Map<string, SkillPackage[]>();
  private toolsByWorkspace = new Map<string, ToolPackage[]>();

  private get skills(): SkillPackage[] {
    return this.skillsByWorkspace.get(this.activeWorkspaceId()) ?? [];
  }
  private set skills(list: SkillPackage[]) {
    this.skillsByWorkspace.set(this.activeWorkspaceId(), list);
  }
  private get tools(): ToolPackage[] {
    return this.toolsByWorkspace.get(this.activeWorkspaceId()) ?? [];
  }
  private set tools(list: ToolPackage[]) {
    this.toolsByWorkspace.set(this.activeWorkspaceId(), list);
  }
  private toolConfigValues: Record<string, Record<string, string | number | boolean>> = {};
  private toolSecretsStore: Record<string, Set<string>> = {};
  private audit: AuditEvent[] = [];
  private promptTemplates: PromptTemplate[] = [];
  private personas: Persona[] = [];
  private dataSources: DataSource[] = [];
  private knowledgeBundles: KnowledgeBundle[] = [];
  private routines: Routine[] = [];
  private batchRuns: BatchRun[] = [];
  private batchRunItems = new Map<string, BatchRunItem[]>();

  constructor() {
    this.ensureDefaultWorkspace();
    this.seed();
  }

  /* ── workspaces (paridade com o JsonStore — F19) ─────────────────────────── */
  private ensureDefaultWorkspace(): void {
    if (this.workspaces.some((w) => w.workspace_id === WORKSPACE_DEFAULT_ID)) return;
    const now = iso();
    this.workspaces.unshift({
      workspace_id: WORKSPACE_DEFAULT_ID,
      slug: WORKSPACE_DEFAULT_ID,
      name: 'Default',
      description: '',
      icon: '🗂',
      color: 'slate',
      builtin: true,
      archived: false,
      active_persona_id: null,
      created_at: now,
      updated_at: now,
    });
  }
  /**
   * Workspace ativo. No mock vive em memória — o `preview:web` não tem `settings.json` —,
   * mas o COMPORTAMENTO é o mesmo do `JsonStore`, inclusive a queda para o `Default` quando
   * o ativo some ou é arquivado. É essa paridade que faz a revisão de design no navegador
   * exercitar o isolamento real, e não uma imitação dele (mesma disciplina da F17 Fase 0).
   */
  private activeWorkspace: string = WORKSPACE_DEFAULT_ID;

  activeWorkspaceId(): string {
    const ws = this.workspaces.find((w) => w.workspace_id === this.activeWorkspace);
    return ws && !ws.archived ? ws.workspace_id : WORKSPACE_DEFAULT_ID;
  }
  setActiveWorkspace(id: string): Workspace {
    const ws = this.workspaces.find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    if (ws.archived) throw new Error('Workspace arquivado: desarquive antes de ativá-lo.');
    this.activeWorkspace = id;
    return structuredClone(ws);
  }
  createWorkspace(input: { name: string; description?: string; icon?: string; color?: string }): Workspace {
    const now = iso();
    const base = workspaceSlug(input.name);
    let slug = base;
    for (let n = 2; this.workspaces.some((w) => w.slug === slug); n++) slug = `${base}-${n}`;
    const ws: Workspace = {
      workspace_id: uid('ws'),
      slug,
      name: input.name,
      description: input.description ?? '',
      icon: input.icon ?? '🗂',
      color: input.color ?? 'slate',
      builtin: false,
      archived: false,
      active_persona_id: null,
      created_at: now,
      updated_at: now,
    };
    this.workspaces.push(ws);
    return structuredClone(ws);
  }

  updateWorkspace(id: string, patch: Partial<Workspace>): Workspace {
    const ws = this.workspaces.find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    const { workspace_id: _i, builtin: _b, archived: _a, created_at: _c, ...allowed } = patch;
    if (allowed.name !== undefined) {
      if (!allowed.name.trim()) throw new Error('Informe um nome para o workspace.');
      ws.slug = workspaceSlug(allowed.name);
    }
    Object.assign(ws, allowed, { updated_at: iso() });
    return structuredClone(ws);
  }
  setWorkspaceArchived(id: string, archived: boolean): Workspace {
    const ws = this.workspaces.find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    if (ws.builtin && archived) throw new Error('O workspace Default não pode ser arquivado.');
    if (archived && id === this.activeWorkspaceId()) {
      throw new Error('Este workspace está ativo: troque de workspace antes de arquivá-lo.');
    }
    ws.archived = archived;
    ws.updated_at = iso();
    return structuredClone(ws);
  }
  inspectWorkspaceDeletion(id: string): WorkspaceDeletionCheck {
    const ws = this.workspaces.find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    const projects = this.projects.filter((p) => p.workspace_id === id);
    const projectIds = new Set(projects.map((p) => p.project_id));
    return {
      workspace_id: id,
      name: ws.name,
      projects: projects.length,
      sessions: this.sessions.filter((x) => x.workspace_id === id).length,
      routines: this.routines.filter((r) => projectIds.has(r.project_id)).length,
      batch_runs: this.batchRuns.filter((r) => projectIds.has(r.project_id)).length,
      skill_packages: (this.skillsByWorkspace.get(id) ?? []).length,
      tool_packages: (this.toolsByWorkspace.get(id) ?? []).length,
      knowledge_bundles: this.knowledgeBundles.filter((b) => !b.project_id && b.workspace_id === id).length,
      untouched_root_paths: projects.map((p) => p.root_path),
    };
  }
  deleteWorkspace(id: string): void {
    const ws = this.workspaces.find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    if (ws.builtin) throw new Error('O workspace Default não pode ser excluído.');
    if (id === this.activeWorkspaceId()) {
      throw new Error('Este workspace está ativo: troque de workspace antes de excluí-lo.');
    }
    const projectIds = new Set(this.projects.filter((p) => p.workspace_id === id).map((p) => p.project_id));
    for (const session of this.sessions.filter((x) => x.workspace_id === id)) this.messages.delete(session.session_id);
    this.sessions = this.sessions.filter((x) => x.workspace_id !== id);
    this.projects = this.projects.filter((p) => p.workspace_id !== id);
    this.personas = this.personas.filter((p) => p.workspace_id !== id);
    this.promptTemplates = this.promptTemplates.filter((t) => t.workspace_id !== id);
    // Dois níveis, como no `JsonStore` (F19 Fase 2 §7): as wikis dos projetos e as do ambiente.
    this.knowledgeBundles = this.knowledgeBundles.filter(
      (b) => !(b.project_id && projectIds.has(b.project_id)) && b.workspace_id !== id,
    );
    this.dataSources = this.dataSources.filter((d) => !projectIds.has(d.project_id));
    this.routines = this.routines.filter((r) => !projectIds.has(r.project_id));
    for (const run of this.batchRuns) if (projectIds.has(run.project_id)) this.batchRunItems.delete(run.run_id);
    this.batchRuns = this.batchRuns.filter((r) => !projectIds.has(r.project_id));
    this.skillsByWorkspace.delete(id);
    this.toolsByWorkspace.delete(id);
    this.workspaces = this.workspaces.filter((w) => w.workspace_id !== id);
  }
  duplicateWorkspace(sourceId: string, input: { name: string; description?: string; icon?: string; color?: string }): Workspace {
    const source = this.workspaces.find((w) => w.workspace_id === sourceId);
    if (!source) throw new Error('Workspace de origem não encontrado.');
    const created = this.createWorkspace({ icon: source.icon, color: source.color, ...input });
    for (const persona of this.personas.filter((p) => p.workspace_id === sourceId)) {
      this.personas.push({ ...structuredClone(persona), persona_id: uid('psn'), workspace_id: created.workspace_id });
    }
    for (const template of this.promptTemplates.filter((t) => t.workspace_id === sourceId)) {
      this.promptTemplates.push({
        ...structuredClone(template),
        template_id: uid('tpl'),
        workspace_id: created.workspace_id,
        usage_count: 0,
      });
    }
    this.skillsByWorkspace.set(created.workspace_id, structuredClone(this.skillsByWorkspace.get(sourceId) ?? []));
    this.toolsByWorkspace.set(created.workspace_id, structuredClone(this.toolsByWorkspace.get(sourceId) ?? []));
    // Wikis do ambiente: identidade nova, como personas e prompts acima (F19 Fase 2 §7).
    for (const bundle of this.knowledgeBundles.filter((b) => !b.project_id && b.workspace_id === sourceId)) {
      this.knowledgeBundles.push({
        ...structuredClone(bundle),
        bundle_id: uid('kb'),
        workspace_id: created.workspace_id,
      });
    }
    const stored = this.workspaces.find((w) => w.workspace_id === created.workspace_id)!;
    stored.active_persona_id = source.active_persona_id;
    return structuredClone(stored);
  }
  copySkillPackageToWorkspace(packageId: string, targetWorkspaceId: string): void {
    this.copyPackage(packageId, targetWorkspaceId, 'skill');
  }
  copyToolPackageToWorkspace(packageId: string, targetWorkspaceId: string): void {
    this.copyPackage(packageId, targetWorkspaceId, 'tool');
  }
  private copyPackage(packageId: string, targetWorkspaceId: string, kind: 'skill' | 'tool'): void {
    const label = kind === 'skill' ? 'Pacote' : 'Ferramenta';
    if (targetWorkspaceId === this.activeWorkspaceId()) throw new Error(`${label} já está neste workspace.`);
    const target = this.workspaces.find((w) => w.workspace_id === targetWorkspaceId);
    if (!target) throw new Error('Workspace de destino não encontrado.');
    if (kind === 'skill') {
      const pkg = this.skills.find((p) => p.skill_package_id === packageId);
      if (!pkg) throw new Error(`${label} não encontrado neste workspace.`);
      const dest = this.skillsByWorkspace.get(targetWorkspaceId) ?? [];
      if (dest.some((p) => p.skill_package_id === packageId)) {
        throw new Error(`Já existe "${pkg.name}" no workspace "${target.name}".`);
      }
      this.skillsByWorkspace.set(targetWorkspaceId, [...dest, structuredClone(pkg)]);
    } else {
      const pkg = this.tools.find((p) => p.tool_package_id === packageId);
      if (!pkg) throw new Error(`${label} não encontrado neste workspace.`);
      const dest = this.toolsByWorkspace.get(targetWorkspaceId) ?? [];
      if (dest.some((p) => p.tool_package_id === packageId)) {
        throw new Error(`Já existe "${pkg.name}" no workspace "${target.name}".`);
      }
      this.toolsByWorkspace.set(targetWorkspaceId, [...dest, structuredClone(pkg)]);
    }
  }
  listPackagePresence(packageId: string, kind: 'skill' | 'tool'): { workspace_id: string; version: string }[] {
    const out: { workspace_id: string; version: string }[] = [];
    for (const ws of this.workspaces) {
      const found =
        kind === 'skill'
          ? (this.skillsByWorkspace.get(ws.workspace_id) ?? []).find((p) => p.skill_package_id === packageId)
          : (this.toolsByWorkspace.get(ws.workspace_id) ?? []).find((p) => p.tool_package_id === packageId);
      if (found) out.push({ workspace_id: ws.workspace_id, version: found.version });
    }
    return out;
  }

  /* ── isolamento (paridade com o JsonStore — F19 §6) ─────────────────────── */
  private inActiveWorkspace(workspaceId: string | null | undefined): boolean {
    return workspaceId == null || workspaceId === this.activeWorkspaceId();
  }
  private projectInActiveWorkspace(projectId: string): boolean {
    const project = this.projects.find((p) => p.project_id === projectId);
    return !!project && this.inActiveWorkspace(project.workspace_id);
  }

  /** Pares não-filtrados para identidade (§13.1.1). NÃO EXPOR no PleiadesClient. */
  findProjectAnyWorkspace(id: string): Project | undefined {
    return structuredClone(this.projects.find((p) => p.project_id === id));
  }
  findSessionAnyWorkspace(id: string): Session | undefined {
    return structuredClone(this.sessions.find((x) => x.session_id === id));
  }
  findPersonaAnyWorkspace(id: string): Persona | undefined {
    return structuredClone(this.personas.find((p) => p.persona_id === id));
  }
  findPromptTemplateAnyWorkspace(id: string): PromptTemplate | undefined {
    return structuredClone(this.promptTemplates.find((t) => t.template_id === id));
  }
  findRoutineAnyWorkspace(id: string): Routine | undefined {
    return structuredClone(this.routines.find((r) => r.routine_id === id));
  }
  listWorkspaces(includeArchived = false): Workspace[] {
    const all = structuredClone(this.workspaces);
    return includeArchived ? all : all.filter((w) => !w.archived);
  }
  getWorkspace(id: string): Workspace | undefined {
    return structuredClone(this.workspaces.find((w) => w.workspace_id === id));
  }

  /* ── projects ───────────────────────────────────────────────────────────── */
  listProjects(): Project[] {
    return structuredClone(this.projects.filter((p) => this.inActiveWorkspace(p.workspace_id)));
  }
  getProject(id: string): Project | undefined {
    return this.projects.find((p) => p.project_id === id && this.inActiveWorkspace(p.workspace_id));
  }
  getGitState(projectId: string): GitProjectState | null {
    return this.git.get(projectId) ?? null;
  }
  createProject(input: CreateProjectInput): Project {
    const inference = inferenceForSecrecy(input.secrecy_profile);
    const project: Project = {
      project_id: uid('proj'),
      workspace_id: this.activeWorkspaceId(),
      sandbox_id: uid('sb'),
      name: input.name,
      root_path: input.root_path,
      default_provider: inference.provider,
      default_model: inference.model,
      secrecy_profile: input.secrecy_profile,
      default_inference_policy: inference.mode,
      default_workflow_ids: [],
      default_skill_ids: [],
      default_tool_ids: [],
      read_policy: 'project',
      write_policy: input.permission_profile === 'free_read' ? 'approval' : 'approval',
      command_policy: input.permission_profile === 'trusted_workspace' ? 'safe_auto' : 'approval',
      network_policy: 'blocked',
      git_policy: input.git_policy,
      permission_profile: input.permission_profile,
      allowed_tools: ['ler', 'buscar', 'aplicar_patch', 'rodar_comando'],
      archived: false,
    };
    this.projects.push(project);
    this.files.set(project.project_id, []);
    this.git.set(project.project_id, {
      project_id: project.project_id,
      is_git_repo: false,
      repo_root: null,
      current_branch: null,
      remotes: [],
      working_tree_status: { staged: 0, unstaged: 0, untracked: 0 },
      auto_commit_enabled: input.git_policy === 'auto_on_approval',
      commit_policy: input.git_policy === 'auto_on_approval' ? 'auto_on_approval' : 'manual',
      last_commit_hash: null,
      last_commit_at: null,
      ahead: null,
      behind: null,
    });
    this.pushAudit('project.create', `Projeto "${project.name}" adicionado (${input.secrecy_profile})`, 'notice', {
      project_id: project.project_id,
    });
    return structuredClone(project);
  }
  updateProject(id: string, patch: Partial<Project>): Project {
    const p = this.projects.find((x) => x.project_id === id);
    if (!p) throw new Error(`project ${id} not found`);
    Object.assign(p, patch);
    if (patch.git_policy) {
      const g = this.git.get(id);
      if (g) {
        g.auto_commit_enabled = patch.git_policy === 'auto_on_approval';
        g.commit_policy = patch.git_policy === 'auto_on_approval' ? 'auto_on_approval' : 'manual';
      }
    }
    return structuredClone(p);
  }
  /** Mesma cascata do `JsonStore` (F17 Fase 0): nenhuma coleção com `project_id` fica órfã. */
  deleteProject(id: string): void {
    const orphanedSessions = this.sessions.filter((s) => s.project_id === id);
    for (const s of orphanedSessions) this.messages.delete(s.session_id);
    this.sessions = this.sessions.filter((s) => s.project_id !== id);
    this.projects = this.projects.filter((p) => p.project_id !== id);
    this.knowledgeBundles = this.knowledgeBundles.filter((b) => b.project_id !== id);
    this.dataSources = this.dataSources.filter((s) => s.project_id !== id);
    this.routines = this.routines.filter((r) => r.project_id !== id);
    for (const run of this.batchRuns) {
      if (run.project_id === id) this.batchRunItems.delete(run.run_id);
    }
    this.batchRuns = this.batchRuns.filter((r) => r.project_id !== id);
    this.files.delete(id);
    this.git.delete(id);
  }

  /* ── bundles de conhecimento (F3 — wikis OKF; F19 Fase 2 — nível Workspace) ──── */
  listKnowledgeBundles(projectId: string): KnowledgeBundle[] {
    return structuredClone(this.knowledgeBundles.filter((b) => b.project_id === projectId)).sort(
      (a, b) => a.name.localeCompare(b.name, 'pt-BR'),
    );
  }
  /** Paridade com o `JsonStore` (F19 Fase 2): wikis do Workspace ativo. */
  listWorkspaceKnowledgeBundles(): KnowledgeBundle[] {
    const active = this.activeWorkspaceId();
    return structuredClone(
      this.knowledgeBundles.filter((b) => !b.project_id && b.workspace_id === active),
    ).sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'));
  }
  getKnowledgeBundle(bundleId: string): KnowledgeBundle | undefined {
    return this.knowledgeBundles.find((b) => b.bundle_id === bundleId);
  }
  addKnowledgeBundle(bundle: KnowledgeBundle): KnowledgeBundle {
    this.knowledgeBundles.push(bundle);
    return structuredClone(bundle);
  }
  removeKnowledgeBundle(bundleId: string): void {
    this.knowledgeBundles = this.knowledgeBundles.filter((b) => b.bundle_id !== bundleId);
  }
  listWorkspaceFiles(projectId: string): WorkspaceFile[] {
    return structuredClone(this.files.get(projectId) ?? []);
  }
  /**
   * Cria (na árvore mock) a pasta da wiki e seu sumário. `relativeFolder` vazio = raiz do
   * projeto. Devolve os filhos da pasta alvo — a raiz não tem nó próprio na árvore.
   */
  /**
   * Chave sintética no mapa `files` para a árvore de conhecimento de um Workspace (F19
   * Fase 2). O mock não tem disco: a wiki de ambiente precisa de *alguma* árvore para o
   * `preview:web` exercitar registro e navegação, e reaproveitar o mapa de arquivos evita
   * uma segunda estrutura com as mesmas operações. O prefixo garante que ela nunca colida
   * com um `project_id`.
   */
  private static workspaceKnowledgeKey(workspaceId: string): string {
    return `ws-knowledge:${workspaceId}`;
  }

  /** Árvore de conhecimento do Workspace, criada vazia no primeiro uso. */
  workspaceKnowledgeTree(workspaceId: string): WorkspaceFile[] {
    const key = ProjectStore.workspaceKnowledgeKey(workspaceId);
    if (!this.files.has(key)) this.files.set(key, []);
    return structuredClone(this.files.get(key)!);
  }

  createWorkspaceKnowledgeSkeleton(workspaceId: string, relativeFolder: string, entryFile = 'index.md'): WorkspaceFile[] {
    const key = ProjectStore.workspaceKnowledgeKey(workspaceId);
    if (!this.files.has(key)) this.files.set(key, []);
    return this.createKnowledgeSkeleton(key, relativeFolder, entryFile);
  }

  createKnowledgeSkeleton(projectId: string, relativeFolder: string, entryFile = 'index.md'): WorkspaceFile[] {
    const parts = relativeFolder.split('/').filter(Boolean);
    const roots = this.files.get(projectId);
    if (!roots) throw new Error(`project ${projectId} not found`);
    let children = roots;
    let rel = '';
    for (const part of parts) {
      rel = rel ? `${rel}/${part}` : part;
      let next = children.find((n) => n.name === part);
      if (!next) {
        next = { file_id: uid('f'), name: part, relative_path: rel, kind: 'dir', size_bytes: null, children: [] };
        children.push(next);
      }
      if (next.kind !== 'dir') throw new Error(`"${rel}" não é uma pasta.`);
      children = next.children ??= [];
    }
    const hasEntry = children.some((n) => n.kind === 'file' && n.name.toLowerCase() === entryFile.toLowerCase());
    if (!hasEntry) {
      children.unshift({
        file_id: uid('f'),
        name: entryFile,
        relative_path: rel ? `${rel}/${entryFile}` : entryFile,
        kind: 'file',
        size_bytes: 72,
      });
    }
    return structuredClone(children);
  }

  /* ── sessions ───────────────────────────────────────────────────────────── */
  listSessions(): Session[] {
    return structuredClone(this.sessions.filter((x) => this.inActiveWorkspace(x.workspace_id))).sort(
      (a, b) => Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at),
    );
  }
  getSession(id: string): Session | null {
    return this.sessions.find((s) => s.session_id === id && this.inActiveWorkspace(s.workspace_id)) ?? null;
  }
  createSession(input: Partial<Session> & { title?: string }): Session {
    const now = iso();
    const project = input.project_id ? this.getProject(input.project_id) : undefined;
    const persona = input.persona_id ? this.getPersona(input.persona_id) : undefined;

    let provider = input.provider ?? project?.default_provider ?? 'local';
    let model = input.model ?? project?.default_model ?? 'llama3.1:8b';
    let policy = input.inference_policy ?? project?.default_inference_policy ?? 'local_only';
    let path = input.inference_path ?? pathForMode(policy);

    if (persona) {
      if (!input.model && persona.default_model) {
        model = persona.default_model;
        provider = persona.default_provider ?? provider;
        policy = modeForProvider(provider);
        path = pathForMode(policy);
      }
      // Teto de sigilo (F1 §7): interseção persona ∩ projeto; rota fora dela cai para o local.
      // F16: mesmo fail-closed do json-store — sem inventário aqui, `openai_compat` nunca passa.
      const allowed = effectiveAllowedPaths([persona.secrecy_ceiling, project?.secrecy_profile]);
      if (!allowed.includes(path)) {
        provider = 'local';
        model = 'qwen2.5:14b';
        policy = 'local_only';
        path = 'local_only';
      }
      persona.last_used_at = now;
    }

    const session: Session = {
      session_id: uid('ses'),
      title: input.title ?? (persona ? `Conversa com ${persona.name}` : 'Nova conversa'),
      project_id: input.project_id ?? null,
      workspace_id: project?.workspace_id ?? this.activeWorkspaceId(),
      sandbox_id: project?.sandbox_id ?? null,
      persona_id: persona?.persona_id ?? null,
      provider,
      model,
      inference_path: path,
      inference_policy: policy,
      enabled_workflow_ids: project?.default_workflow_ids ?? [],
      enabled_skill_ids: dedupe([...(project?.default_skill_ids ?? []), ...(persona?.enabled_skill_ids ?? [])]),
      enabled_tool_ids: dedupe([...(project?.default_tool_ids ?? []), ...(persona?.enabled_tool_ids ?? [])]),
      created_at: now,
      updated_at: now,
      last_activity_at: now,
      // Continuações (F5) herdam as políticas da sessão de origem via input.
      storage_policy: input.storage_policy ?? 'clear',
      redaction_policy: input.redaction_policy ?? 'off',
      continued_from_session_id: input.continued_from_session_id ?? null,
      continued_to_session_id: null,
    };
    this.sessions.unshift(session);
    this.messages.set(session.session_id, []);
    // Depois da sessão entrar no estado, para o evento nascer com `session_id` (F17 Fase 0).
    if (persona) {
      this.pushAudit('persona.use', `Conversa iniciada com a persona "${persona.name}"`, 'info', {
        session_id: session.session_id,
      });
    }
    return structuredClone(session);
  }
  updateSession(id: string, patch: Partial<Session>): Session {
    const s = this.sessions.find((x) => x.session_id === id);
    if (!s) throw new Error(`session ${id} not found`);
    if (patch.persona_id !== undefined && patch.persona_id !== s.persona_id) {
      // Uma conversa tem no máximo uma persona, do início ao fim (F1 §6.0).
      if ((this.messages.get(id) ?? []).length > 0) {
        throw new Error('A persona de uma conversa não pode mudar depois da primeira mensagem.');
      }
      const persona = patch.persona_id ? this.getPersona(patch.persona_id) : undefined;
      if (patch.persona_id && !persona) throw new Error('Persona não encontrada.');
      if (persona) {
        persona.last_used_at = iso();
        this.pushAudit('persona.use', `Conversa iniciada com a persona "${persona.name}"`, 'info', {
          session_id: id,
        });
      }
      // Recalcula skills/tools da thread: defaults do projeto + os da persona escolhida.
      const project = s.project_id ? this.getProject(s.project_id) : undefined;
      s.enabled_skill_ids = dedupe([...(project?.default_skill_ids ?? []), ...(persona?.enabled_skill_ids ?? [])]);
      s.enabled_tool_ids = dedupe([...(project?.default_tool_ids ?? []), ...(persona?.enabled_tool_ids ?? [])]);
    }
    Object.assign(s, patch, { updated_at: iso() });
    return structuredClone(s);
  }
  deleteSession(id: string): void {
    this.sessions = this.sessions.filter((s) => s.session_id !== id);
    this.messages.delete(id);
  }
  touchSession(id: string): void {
    const s = this.sessions.find((x) => x.session_id === id);
    if (s) s.last_activity_at = iso();
  }

  /* ── messages ───────────────────────────────────────────────────────────── */
  getMessages(sessionId: string): ChatMessage[] {
    const session = this.sessions.find((x) => x.session_id === sessionId);
    if (session && !this.inActiveWorkspace(session.workspace_id)) return [];
    return structuredClone(this.messages.get(sessionId) ?? []);
  }
  appendMessage(msg: ChatMessage): void {
    const list = this.messages.get(msg.session_id) ?? [];
    list.push(msg);
    this.messages.set(msg.session_id, list);
    this.touchSession(msg.session_id);
  }
  deleteMessagesFrom(sessionId: string, messageId: string): ChatMessage[] {
    const list = this.messages.get(sessionId) ?? [];
    const idx = list.findIndex((m) => m.message_id === messageId);
    if (idx < 0) throw new Error('Mensagem não encontrada.');
    const next = list.slice(0, idx);
    this.messages.set(sessionId, next);
    this.touchSession(sessionId);
    return structuredClone(next);
  }

  /* ── personas (F1 — interlocutores restritos) ─────────────────────────────────── */
  listPersonas(): Persona[] {
    return structuredClone(this.personas.filter((p) => this.inActiveWorkspace(p.workspace_id))).sort((a, b) =>
      a.name.localeCompare(b.name, 'pt-BR'),
    );
  }
  getPersona(id: string): Persona | undefined {
    return this.personas.find((p) => p.persona_id === id && this.inActiveWorkspace(p.workspace_id));
  }
  savePersona(input: SavePersonaInput): Persona {
    if (!input.name.trim()) throw new Error('Informe um nome para a persona.');
    if (!input.system_prompt.trim()) throw new Error('As instruções da persona não podem ficar vazias.');
    const existing = input.persona_id ? this.getPersona(input.persona_id) : undefined;
    const persona = Persona.parse({
      ...(existing ?? {}),
      ...input,
      persona_id: existing?.persona_id ?? uid('psn'),
      origin: existing?.origin ?? input.origin ?? 'local',
      last_used_at: existing?.last_used_at ?? null,
      created_at: existing?.created_at ?? iso(),
      updated_at: iso(),
    });
    if (existing) {
      Object.assign(existing, persona);
    } else {
      this.personas.unshift(persona);
    }
    return structuredClone(persona);
  }
  deletePersona(personaId: string): void {
    this.personas = this.personas.filter((p) => p.persona_id !== personaId);
  }
  importPersonas(json: string): Persona[] {
    const incoming = parsePersonasExport(json);
    const known = new Set(this.personas.map((p) => p.persona_id));
    for (const persona of incoming) {
      const id = known.has(persona.persona_id) ? uid('psn') : persona.persona_id;
      known.add(id);
      this.personas.unshift({ ...persona, persona_id: id, origin: 'imported', updated_at: iso() });
    }
    return this.listPersonas();
  }

  /* ── prompt templates (F2 — biblioteca de prompts) ─────────────────────────── */
  listPromptTemplates(): PromptTemplate[] {
    return structuredClone(this.promptTemplates.filter((t) => this.inActiveWorkspace(t.workspace_id))).sort(
      (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at),
    );
  }
  savePromptTemplate(input: SavePromptTemplateInput): PromptTemplate {
    if (!input.title.trim()) throw new Error('Informe um título para o template.');
    if (!input.body.trim()) throw new Error('O corpo do template não pode ficar vazio.');
    const existing = input.template_id
      ? this.promptTemplates.find((t) => t.template_id === input.template_id)
      : undefined;
    const tpl = PromptTemplate.parse({
      ...(existing ?? {}),
      ...input,
      template_id: existing?.template_id ?? uid('tpl'),
      origin: existing?.origin ?? input.origin ?? 'local',
      created_at: existing?.created_at ?? iso(),
      updated_at: iso(),
      usage_count: existing?.usage_count ?? 0,
    });
    if (existing) {
      Object.assign(existing, tpl);
    } else {
      this.promptTemplates.unshift(tpl);
    }
    return structuredClone(tpl);
  }
  deletePromptTemplate(templateId: string): void {
    this.promptTemplates = this.promptTemplates.filter((t) => t.template_id !== templateId);
  }
  markTemplateUsed(templateId: string): void {
    const tpl = this.promptTemplates.find((t) => t.template_id === templateId);
    if (tpl) tpl.usage_count += 1;
  }
  importPromptTemplates(json: string): PromptTemplate[] {
    const incoming = parsePromptTemplatesExport(json);
    const known = new Set(this.promptTemplates.map((t) => t.template_id));
    for (const tpl of incoming) {
      const id = known.has(tpl.template_id) ? uid('tpl') : tpl.template_id;
      known.add(id);
      this.promptTemplates.unshift({ ...tpl, template_id: id, origin: 'imported', updated_at: iso() });
    }
    return this.listPromptTemplates();
  }

  /* ── skills & audit ───────────────────────────────────────────────────────── */
  listSkillPackages(): SkillPackage[] {
    return structuredClone(this.skills);
  }
  installSkillPackage(source: SkillInstallSource): SkillPackage {
    const loc = source.location.trim();
    if (!loc) throw new Error('Informe a origem do pacote.');
    const base = (loc.replace(/[/\\]+$/, '').split(/[/\\]/).pop() ?? 'pacote').replace(/\.git$/i, '');
    const name = base.replace(/^@/, '').replace(/\//g, '-') || 'pacote';
    if (this.skills.some((s) => s.name === name)) {
      throw new Error(`Já existe um pacote "${name}".`);
    }
    const pkg: SkillPackage = {
      skill_package_id: `sk_${name}`,
      name,
      description: `Instalado via ${source.kind} (${loc}).`,
      version: '0.0.0',
      kind: 'skill',
      origin: source.kind === 'folder' ? 'local' : source.kind === 'git' ? 'repository' : 'manual',
      install_path: `~/.pleiades/skills/${name}`,
      enabled: true,
      hash: '',
      signature_status: 'unsigned',
      declared_permissions: [],
      installed_at: iso(),
      updated_at: iso(),
      source: { kind: source.kind, location: loc },
    };
    this.skills = [...this.skills, pkg].sort((a, b) => a.name.localeCompare(b.name));
    return structuredClone(pkg);
  }
  /**
   * Reinstalação por cima — no store de memória não há pasta para materializar, então isto
   * só exercita o contrato: grava a origem informada, carimba `updated_at` e mantém o
   * `enabled`. Como nenhum conteúdo é buscado, `changed` é sempre false: o preview no
   * navegador diz honestamente que nada mudou.
   */
  updateSkillPackage(
    packageId: string,
    source?: SkillInstallSource,
  ): { pkg: SkillPackage; changed: boolean } {
    const current = this.skills.find((s) => s.skill_package_id === packageId);
    if (!current) throw new Error('Pacote não encontrado.');
    const effective = source ?? current.source;
    if (!effective || !effective.location.trim()) {
      throw new Error('Esta skill não tem origem registrada; informe de onde atualizar.');
    }
    const updated: SkillPackage = {
      ...current,
      origin: effective.kind === 'folder' ? 'local' : effective.kind === 'git' ? 'repository' : 'manual',
      source: { kind: effective.kind, location: effective.location.trim() },
      updated_at: iso(),
    };
    this.skills = this.skills.map((s) => (s.skill_package_id === packageId ? updated : s));
    return { pkg: structuredClone(updated), changed: false };
  }
  setSkillPackageEnabled(packageId: string, enabled: boolean): SkillPackage[] {
    this.skills = this.skills.map((s) =>
      s.skill_package_id === packageId ? { ...s, enabled, updated_at: iso() } : s,
    );
    return structuredClone(this.skills);
  }
  removeSkillPackage(packageId: string): SkillPackage[] {
    this.skills = this.skills.filter((s) => s.skill_package_id !== packageId);
    return structuredClone(this.skills);
  }
  /** Mock store has no machine-global skills to import. */
  listImportableSkills(): ImportableSkill[] {
    return [];
  }
  importSkill(_name: string): SkillPackage[] {
    return structuredClone(this.skills);
  }
  /* ── ferramentas (F7 — mock em memória para o preview web) ────────────────── */
  listToolPackages(): ToolPackage[] {
    return structuredClone(this.tools);
  }
  installToolPackage(source: SkillInstallSource): ToolPackage {
    const loc = source.location.trim();
    if (!loc) throw new Error('Informe a origem do pacote.');
    const base = (source.kind === 'git' ? loc.replace(/\.git$/i, '') : loc)
      .replace(/[/\\]+$/, '')
      .split(/[/\\]/)
      .pop() ?? 'ferramenta';
    const name = base.toLowerCase().replace(/[^a-z0-9_]/g, '_') || 'ferramenta';
    if (this.tools.some((t) => t.name === name)) {
      throw new Error(`Já existe uma ferramenta "${name}".`);
    }
    const pkg = {
      ...this.tool(`tool_${name}`, name, base, '0.1.0', 'workspace_read', false, ['python3']),
      origin: (source.kind === 'folder' ? 'local' : source.kind === 'git' ? 'repository' : 'manual') as ToolPackage['origin'],
      hash: sha256Hex(`${source.kind}:${loc}`),
    };
    this.tools = [...this.tools, pkg].sort((a, b) => a.name.localeCompare(b.name));
    return structuredClone(pkg);
  }
  setToolPackageEnabled(toolId: string, enabled: boolean): ToolPackage[] {
    this.tools = this.tools.map((t) =>
      t.tool_package_id === toolId ? { ...t, enabled, updated_at: iso() } : t,
    );
    return structuredClone(this.tools);
  }
  removeToolPackage(toolId: string): ToolPackage[] {
    this.tools = this.tools.filter((t) => t.tool_package_id !== toolId);
    return structuredClone(this.tools);
  }
  /** Valores de configuração não-secretos gravados (mock em memória — espelha JsonStore). */
  getToolConfigValues(toolId: string): Record<string, string | number | boolean> {
    return { ...(this.toolConfigValues[toolId] ?? {}) };
  }
  setToolConfigValues(toolId: string, values: Record<string, string | number | boolean>): void {
    this.toolConfigValues[toolId] = { ...this.toolConfigValues[toolId], ...values };
  }
  /** Mock do cofre de segredos (no app real ele vive no main — toolSecrets.ts). */
  setToolSecretsMock(toolId: string, secrets: Record<string, string | null>): void {
    const current = (this.toolSecretsStore[toolId] ??= new Set<string>());
    for (const [field, value] of Object.entries(secrets)) {
      if (value?.trim()) current.add(field);
      else current.delete(field);
    }
  }
  toolSecretsSet(toolId: string, fields: string[]): Record<string, boolean> {
    const current = this.toolSecretsStore[toolId];
    return Object.fromEntries(fields.map((f) => [f, !!current?.has(f)]));
  }

  /** Mock: resultados fixos para exercitar a UI de diagnóstico sem depender da máquina. */
  checkToolRequirements(toolId: string): ToolRequirementsResult {
    if (toolId === 'tool_ocr_documento') {
      return {
        ok: false,
        issues: ['✗ tesseract não encontrado no PATH — instale via "brew install tesseract" (macOS) ou "apt install tesseract-ocr"'],
      };
    }
    return { ok: true, issues: [] };
  }

  /* ── fontes de dados (F4 — mock em memória; sem DuckDB no preview web) ──────── */
  listDataSources(projectId: string): DataSource[] {
    return structuredClone(this.dataSources.filter((d) => d.project_id === projectId));
  }
  getDataSource(sourceId: string): DataSource | undefined {
    return this.dataSources.find((d) => d.source_id === sourceId);
  }
  addDataSource(source: DataSource): DataSource {
    // Registro é mecânica interna (auto-registro por menção/aba Dados) — sem API manual na UI.
    const i = this.dataSources.findIndex((d) => d.source_id === source.source_id);
    if (i >= 0) this.dataSources[i] = structuredClone(source);
    else this.dataSources.push(structuredClone(source));
    return structuredClone(source);
  }

  /* ── rotinas em batch (F6 — mock em memória, mesma superfície do JsonStore) ── */
  listRoutines(): Routine[] {
    return structuredClone(this.routines.filter((r) => this.projectInActiveWorkspace(r.project_id))).sort(
      (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at),
    );
  }
  getRoutine(id: string): Routine | undefined {
    return this.routines.find((r) => r.routine_id === id && this.projectInActiveWorkspace(r.project_id));
  }
  saveRoutine(input: SaveRoutineInput, inferenceRoute: Routine['inference_route']): Routine {
    if (!input.name.trim()) throw new Error('Informe um nome para a rotina.');
    const existing = input.routine_id ? this.getRoutine(input.routine_id) : undefined;
    const routine = Routine.parse({
      ...(existing ?? {}),
      ...input,
      routine_id: existing?.routine_id ?? uid('rtn'),
      inference_route: input.inference_route ?? existing?.inference_route ?? inferenceRoute,
      last_run_at: existing?.last_run_at ?? null,
      created_at: existing?.created_at ?? iso(),
      updated_at: iso(),
    });
    if (existing) Object.assign(existing, routine);
    else this.routines.unshift(routine);
    return structuredClone(routine);
  }
  deleteRoutine(id: string): void {
    this.routines = this.routines.filter((r) => r.routine_id !== id);
  }
  touchRoutineRun(id: string): void {
    const r = this.routines.find((x) => x.routine_id === id);
    if (r) r.last_run_at = iso();
  }
  listBatchRuns(): BatchRun[] {
    return structuredClone(this.batchRuns.filter((r) => this.projectInActiveWorkspace(r.project_id))).sort(
      (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
    );
  }
  getBatchRun(runId: string): BatchRun | null {
    return structuredClone(
      this.batchRuns.find((r) => r.run_id === runId && this.projectInActiveWorkspace(r.project_id)) ?? null,
    );
  }
  createBatchRun(run: BatchRun, items: BatchRunItem[]): BatchRun {
    this.batchRuns.unshift(run);
    this.batchRunItems.set(run.run_id, items);
    return structuredClone(run);
  }
  updateBatchRun(runId: string, patch: Partial<BatchRun>): BatchRun {
    const run = this.batchRuns.find((r) => r.run_id === runId);
    if (!run) throw new Error('Execução não encontrada.');
    Object.assign(run, patch);
    return structuredClone(run);
  }
  listBatchRunItems(runId: string): BatchRunItem[] {
    return structuredClone(this.batchRunItems.get(runId) ?? []);
  }
  updateBatchRunItem(runId: string, itemId: string, patch: Partial<BatchRunItem>): void {
    const item = (this.batchRunItems.get(runId) ?? []).find((i) => i.item_id === itemId);
    if (!item) throw new Error('Item da execução não encontrado.');
    Object.assign(item, patch);
  }
  succeededItemRefs(routineId: string): Set<string> {
    const refs = new Set<string>();
    for (const run of this.batchRuns) {
      if (run.routine_id !== routineId) continue;
      for (const item of this.batchRunItems.get(run.run_id) ?? []) {
        if (item.status === 'succeeded') refs.add(item.input_ref);
      }
    }
    return refs;
  }

  /** Paridade com o `JsonStore` (F17 Fase 0) — o `preview:web` filtra igual ao app real. */
  listAuditEvents(scope?: { project_id?: string }): AuditEvent[] {
    const all = structuredClone(this.audit.filter((e) => this.inActiveWorkspace(e.workspace_id))).sort(
      (a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp),
    );
    const projectId = scope?.project_id;
    if (!projectId) return all;
    const sessionIds = new Set(
      this.sessions.filter((s) => s.project_id === projectId).map((s) => s.session_id),
    );
    return all.filter((e) => e.project_id === projectId || (e.session_id !== null && sessionIds.has(e.session_id)));
  }
  pushAudit(
    kind: string,
    summary: string,
    severity: AuditEvent['severity'] = 'info',
    scope: AuditScope = {},
  ): void {
    const sessionId = scope.session_id ?? null;
    const session = sessionId ? this.sessions.find((s) => s.session_id === sessionId) : undefined;
    const projectId = scope.project_id ?? session?.project_id ?? null;
    const workspaceId =
      session?.workspace_id ??
      (projectId ? (this.projects.find((p) => p.project_id === projectId)?.workspace_id ?? null) : null);
    this.audit.unshift({
      event_id: uid('aud'),
      kind,
      summary,
      severity,
      timestamp: iso(),
      workspace_id: workspaceId,
      project_id: projectId,
      session_id: sessionId,
    });
  }

  /* ── seed ─────────────────────────────────────────────────────────────────── */
  private seed(): void {
    const marola: Project = {
      project_id: 'proj_marola',
      workspace_id: WORKSPACE_DEFAULT_ID,
      sandbox_id: 'sb_marola',
      name: 'Operação Marola — Análise Documental',
      root_path: '~/Casos/operacao-marola',
      default_provider: 'local',
      default_model: 'qwen2.5:14b',
      secrecy_profile: 'local_strict',
      default_inference_policy: 'local_only',
      default_workflow_ids: ['sk_redator'],
      default_skill_ids: ['sk_entidades'],
      default_tool_ids: ['tool_hash_arquivo'],
      read_policy: 'project',
      write_policy: 'approval',
      command_policy: 'safe_auto',
      network_policy: 'blocked',
      git_policy: 'manual',
      permission_profile: 'trusted_workspace',
      allowed_tools: ['ler', 'buscar', 'aplicar_patch', 'rodar_comando'],
      archived: false,
    };
    const acervo: Project = {
      project_id: 'proj_acervo',
      workspace_id: WORKSPACE_DEFAULT_ID,
      sandbox_id: 'sb_acervo',
      name: 'Acervo Regulatório — Pareceres',
      root_path: '~/Trabalho/acervo-regulatorio',
      default_provider: 'pleiades_server',
      default_model: 'PLEIADES-Forense-70B',
      secrecy_profile: 'institutional_internal',
      default_inference_policy: 'pleiades_server_allowed',
      default_workflow_ids: [],
      default_skill_ids: ['sk_entidades'],
      default_tool_ids: [],
      read_policy: 'project',
      write_policy: 'approval',
      command_policy: 'approval',
      network_policy: 'blocked',
      git_policy: 'auto_on_approval',
      permission_profile: 'conservative',
      allowed_tools: ['ler', 'buscar'],
      archived: false,
    };
    this.projects = [marola, acervo];

    this.git.set('proj_marola', {
      project_id: 'proj_marola',
      is_git_repo: true,
      repo_root: '~/Casos/operacao-marola',
      current_branch: 'analise/2026-06',
      remotes: [{ name: 'origin', url: 'git@gitlab.interno:pericia/operacao-marola.git' }],
      working_tree_status: { staged: 0, unstaged: 2, untracked: 1 },
      auto_commit_enabled: false,
      commit_policy: 'manual',
      last_commit_hash: 'a1c9f2e',
      last_commit_at: iso(-6 * HOUR),
      ahead: 0,
      behind: 3,
    });
    this.git.set('proj_acervo', {
      project_id: 'proj_acervo',
      is_git_repo: true,
      repo_root: '~/Trabalho/acervo-regulatorio',
      current_branch: 'main',
      remotes: [{ name: 'origin', url: 'https://gitlab.interno/regulatorio/acervo.git' }],
      working_tree_status: { staged: 0, unstaged: 0, untracked: 0 },
      auto_commit_enabled: true,
      commit_policy: 'auto_on_approval',
      last_commit_hash: 'f30bb71',
      last_commit_at: iso(-2 * DAY),
      ahead: 1,
      behind: 0,
    });

    this.files.set('proj_marola', [
      {
        file_id: 'f_docs',
        name: 'documentos',
        relative_path: 'documentos',
        kind: 'dir',
        size_bytes: null,
        children: [
          { file_id: 'f_exemplo', name: 'exemplo.docx', relative_path: 'documentos/exemplo.docx', kind: 'file', size_bytes: 184320 },
          { file_id: 'f_contrato', name: 'contrato-2024.pdf', relative_path: 'documentos/contrato-2024.pdf', kind: 'file', size_bytes: 932011 },
          { file_id: 'f_oficio', name: 'oficio-1187.pdf', relative_path: 'documentos/oficio-1187.pdf', kind: 'file', size_bytes: 220114 },
        ],
      },
      {
        file_id: 'f_dados',
        name: 'dados',
        relative_path: 'dados',
        kind: 'dir',
        size_bytes: null,
        children: [
          { file_id: 'f_empresas', name: 'empresas.csv', relative_path: 'dados/empresas.csv', kind: 'file', size_bytes: 4096 },
        ],
      },
      {
        file_id: 'f_docs_dir',
        name: 'docs',
        relative_path: 'docs',
        kind: 'dir',
        size_bytes: null,
        children: [
          {
            file_id: 'f_wiki_dir',
            name: 'wiki',
            relative_path: 'docs/wiki',
            kind: 'dir',
            size_bytes: null,
            children: [
              { file_id: 'f_wiki_index', name: 'index.md', relative_path: 'docs/wiki/index.md', kind: 'file', size_bytes: 1180 },
              { file_id: 'f_wiki_log', name: 'log.md', relative_path: 'docs/wiki/log.md', kind: 'file', size_bytes: 420 },
              {
                file_id: 'f_wiki_normas',
                name: 'normas',
                relative_path: 'docs/wiki/normas',
                kind: 'dir',
                size_bytes: null,
                children: [
                  { file_id: 'f_wiki_n1', name: 'lei-9605-crimes-ambientais.md', relative_path: 'docs/wiki/normas/lei-9605-crimes-ambientais.md', kind: 'file', size_bytes: 2140 },
                  { file_id: 'f_wiki_n2', name: 'conama-420-solo.md', relative_path: 'docs/wiki/normas/conama-420-solo.md', kind: 'file', size_bytes: 1830 },
                ],
              },
            ],
          },
        ],
      },
      { file_id: 'f_relatorio', name: 'relatorio.md', relative_path: 'relatorio.md', kind: 'file', size_bytes: 12880 },
      { file_id: 'f_agents', name: 'AGENTS.md', relative_path: 'AGENTS.md', kind: 'file', size_bytes: 2103 },
    ]);
    this.files.set('proj_acervo', [
      { file_id: 'f_pareceres', name: 'pareceres', relative_path: 'pareceres', kind: 'dir', size_bytes: null, children: [
        { file_id: 'f_p1', name: 'parecer-077.md', relative_path: 'pareceres/parecer-077.md', kind: 'file', size_bytes: 8800 },
      ] },
      { file_id: 'f_indice', name: 'indice.md', relative_path: 'indice.md', kind: 'file', size_bytes: 3400 },
    ]);

    this.skills = [
      this.skill('sk_entidades', 'extrair-entidades', '1.4.0', 'skill', ['ler-arquivo', 'gravar-arquivo'], 'valid'),
      this.skill('sk_redator', 'redator-pericial', '0.9.2', 'workflow', ['ler-arquivo', 'aplicar-patch'], 'valid'),
      this.skill('sk_escritorio', 'ferramentas-escritorio', '2.1.0', 'tool_bundle', ['subprocesso:python', 'gravar-arquivo'], 'unsigned'),
      this.skill('sk_ocr', 'ocr-documentos', '1.0.0', 'tool_bundle', ['subprocesso:python', 'rede:none'], 'unknown'),
    ];

    // F7 — ferramentas mock: uma saudável e uma com requisito faltando, para a UI de diagnóstico.
    this.tools = [
      this.tool('tool_hash_arquivo', 'hash_arquivo', 'Hash de arquivo', '1.0.0', 'workspace_read', false, ['python3']),
      this.tool('tool_ocr_documento', 'ocr_documento', 'OCR de documento', '1.2.0', 'workspace_read', false, ['python3', 'tesseract']),
      // Exercita a UI de configuração (F7): campos comuns + secret, com um required faltando.
      this.tool('tool_send_email', 'send_email', 'Enviar e-mail', '1.3.0', 'workspace_read', true, ['python3'], {
        smtp_host: { type: 'string', description: 'Servidor SMTP', default: 'smtp.gmail.com', required: true, secret: false },
        smtp_port: { type: 'integer', description: 'Porta (587 = STARTTLS)', default: 587, required: false, secret: false },
        smtp_user: { type: 'string', description: 'Usuário/remetente', required: true, secret: false },
        smtp_password: { type: 'string', description: 'Senha (para Gmail, senha de app)', required: true, secret: true },
        from_name: { type: 'string', description: 'Nome do remetente', default: 'Pleiades Desktop', required: false, secret: false },
      }),
    ];

    // Seed standalone chats + project chats.
    const s1 = this.seedSession('Extrair empresas de exemplo.docx', 'proj_marola', 'local', 'qwen2.5:14b', 'local_only', 'local_only', -8 * MIN);
    const s2 = this.seedSession('Comparar cláusulas do contrato', 'proj_marola', 'local', 'qwen2.5:14b', 'local_only', 'local_only', -3 * HOUR);
    this.seedSession('Resumo do parecer 077', 'proj_acervo', 'pleiades_server', 'PLEIADES-Forense-70B', 'pleiades_server', 'pleiades_server_allowed', -1 * DAY);
    this.seedSession('Rascunho de e-mail ao cartório', null, 'local', 'llama3.1:8b', 'local_only', 'local_only', -26 * HOUR);
    this.seedSession('Glossário de termos técnicos', null, 'pi_authenticated_provider', 'Claude Opus 4.8', 'pi_provider', 'pi_authenticated_providers_allowed', -4 * DAY);

    this.appendMessage(this.msg(s1, 'user', 'Quais empresas aparecem no documento exemplo.docx? Pode listar com CNPJ?'));
    // Tool calls persistidos com a mensagem (Anexo de Método §5.1): o preview demonstra a
    // seção "Ferramentas executadas" sem precisar de um turno agêntico real.
    const seedAssistant = this.msg(
      s1,
      'assistant',
      'Localizei **7 empresas** citadas em `documentos/exemplo.docx`. Antes de gerar o CSV, confirme se quer incluir também o endereço completo de cada uma — isso exige ler as páginas 4 a 9, onde estão os qualificativos.\n\nPosso seguir só com nome + CNPJ, ou com nome + CNPJ + endereço.',
    );
    seedAssistant.tool_calls = [
      {
        tool_call_id: 'tc_seed_1',
        session_id: s1,
        tool_name: 'extrair_texto_documento',
        arguments_payload: { arquivo: 'documentos/exemplo.docx', paginas: '1-3' },
        payload_storage_policy: 'clear',
        status: 'succeeded',
        requires_approval: false,
        approval_decision: null,
        started_at: iso(-8 * MIN),
        finished_at: iso(-8 * MIN + 9000),
        error_payload: null,
        log_lines: [],
      },
      {
        tool_call_id: 'tc_seed_2',
        session_id: s1,
        tool_name: 'validar_identificadores',
        arguments_payload: { tipo: 'cnpj', valores: ['11.222.333/0001-81', '12.ABC.345/01DE-35'] },
        payload_storage_policy: 'clear',
        status: 'succeeded',
        requires_approval: false,
        approval_decision: null,
        started_at: iso(-7 * MIN),
        finished_at: iso(-7 * MIN + 1200),
        error_payload: null,
        log_lines: [],
      },
    ];
    seedAssistant.tool_call_ids = seedAssistant.tool_calls.map((t) => t.tool_call_id);
    this.appendMessage(seedAssistant);
    this.appendMessage(this.msg(s2, 'user', 'Compare as cláusulas de rescisão do contrato-2024.pdf com o modelo padrão.'));
    // F3 — turno com fontes da wiki: o preview demonstra o bloco 📚 Fontes e, a partir
    // dele, o leitor Markdown embutido (as páginas citadas abrem dentro do app).
    const seedWikiAnswer = this.msg(
      s2,
      'assistant',
      'A cláusula 12 do contrato prevê rescisão unilateral sem aviso prévio, o que diverge do modelo padrão registrado na wiki do projeto (aviso de 30 dias).\n\nAs demais cláusulas de rescisão estão alinhadas.',
    );
    // Inclui dois `index.md` de propósito: é a convenção OKF (um por subpasta) e exercita
    // a desambiguação dos rótulos dos chips do bloco 📚.
    seedWikiAnswer.bundle_sources = [
      'docs/wiki/index.md',
      'docs/wiki/normas/index.md',
      'docs/wiki/normas/conama-420-solo.md',
    ];
    this.appendMessage(seedWikiAnswer);

    this.promptTemplates = [
      PromptTemplate.parse({
        template_id: 'tpl_classificacao',
        title: 'Classificar documento recebido',
        description: 'Classifica um documento em categorias periciais e extrai metadados básicos.',
        area: 'Triagem',
        tags: ['classificação', 'documentos'],
        body: 'Você é um analista de triagem documental. Classifique o arquivo {{arquivo}} em uma das categorias: {{categorias}}.\n\nRetorne em Markdown:\n- **Categoria**\n- **Justificativa** (1 frase)\n- **Entidades citadas** (pessoas, empresas, CNPJs)\n- **Datas relevantes**',
        fields: [
          { name: 'arquivo', label: 'Documento a classificar', type: 'file', required: true },
          { name: 'categorias', label: 'Categorias possíveis', type: 'text', required: true, default_value: 'ofício, contrato, laudo, mídia, outros' },
        ],
        created_at: iso(-12 * DAY),
        updated_at: iso(-2 * DAY),
        usage_count: 14,
      }),
      PromptTemplate.parse({
        template_id: 'tpl_resumo_formal',
        title: 'Resumo executivo formal',
        description: 'Gera resumo executivo em tom formal para encaminhamento a gestores.',
        area: 'Redação',
        tags: ['resumo', 'redação'],
        body: 'Redija um resumo executivo formal, em até {{limite}} parágrafos, do texto abaixo. Destaque decisões, prazos e pendências.\n\n=== TEXTO\n{{texto}}',
        fields: [
          { name: 'limite', label: 'Máximo de parágrafos', type: 'select', required: true, options: ['2', '3', '5'], default_value: '3' },
          { name: 'texto', label: 'Texto a resumir', type: 'multiline', required: true, placeholder: 'Cole aqui o texto…' },
        ],
        created_at: iso(-30 * DAY),
        updated_at: iso(-10 * DAY),
        usage_count: 31,
      }),
    ];

    // F6 — rotina de exemplo ligada ao template de classificação (preview:web).
    this.routines = [
      Routine.parse({
        routine_id: 'rtn_triagem',
        name: 'Triagem da pasta de entrada',
        description: 'Classifica cada documento recebido nas categorias periciais padrão.',
        project_id: 'proj_marola',
        action: {
          kind: 'prompt_template',
          template_id: 'tpl_classificacao',
          input_mapping: { arquivo: '$item.file', categorias: 'ofício, contrato, laudo, mídia, outros' },
        },
        model: null,
        inference_route: 'local_only',
        created_at: iso(-8 * DAY),
        updated_at: iso(-2 * DAY),
        last_run_at: null,
      }),
    ];

    this.personas = [
      Persona.parse({
        persona_id: 'psn_dci',
        name: 'Classificador DCI',
        description: 'Classifica mensagens e documentos apreendidos nas categorias DCI, com justificativa e entidades.',
        icon: '🗂️',
        color: 'green',
        system_prompt:
          'Você é um classificador de documentos de inteligência (DCI). Para cada texto recebido:\n\n' +
          '1. Classifique em UMA categoria: `financeiro`, `operacional`, `comunicação pessoal`, `logística`, `outros`.\n' +
          '2. Justifique em uma frase.\n' +
          '3. Liste entidades citadas (pessoas, empresas, CNPJ/CPF, locais, datas).\n\n' +
          'Responda sempre em tabela Markdown. Não especule além do texto; marque incertezas com "(?)".',
        starter_questions: [
          'Classifique a mensagem que vou colar a seguir',
          'Quais categorias DCI você usa e o que significa cada uma?',
          'Monte um lote de classificação para várias mensagens',
        ],
        default_provider: 'local',
        default_model: 'qwen2.5:14b',
        secrecy_ceiling: 'local_strict',
        enabled_skill_ids: ['sk_entidades'],
        created_at: iso(-15 * DAY),
        updated_at: iso(-3 * DAY),
        last_used_at: iso(-1 * DAY),
      }),
      Persona.parse({
        persona_id: 'psn_redator',
        name: 'Redator de Laudos',
        description: 'Redige seções de laudo pericial em linguagem técnica formal, seguindo a estrutura institucional.',
        icon: '📝',
        color: 'blue',
        system_prompt:
          'Você é um redator de laudos periciais. Escreva em norma culta, voz impessoal e terminologia técnica.\n\n' +
          '- Estruture em: Objetivo, Material examinado, Exames realizados, Resultados, Conclusão.\n' +
          '- Nunca afirme além do que os exames sustentam; use "indica", "é compatível com".\n' +
          '- Numere parágrafos no formato institucional (1., 1.1., …).',
        starter_questions: [
          'Rascunhe a seção de Conclusão a partir dos resultados que vou descrever',
          'Revise este parágrafo para o padrão de laudo',
        ],
        secrecy_ceiling: 'institutional_internal',
        created_at: iso(-40 * DAY),
        updated_at: iso(-6 * DAY),
      }),
      // F4 — personas de sistema (também semeadas no store real): "Analista de Dados"
      // (local_strict) e "Analista de Dados Públicos" (pode usar nuvem).
      ...buildSystemPersonas(iso(-30 * DAY)),
    ];

    // F3 — wiki OKF de exemplo já registrada (preview:web) para exercitar a aba Conhecimento.
    this.knowledgeBundles = [
      KnowledgeBundle.parse({
        bundle_id: 'kb_marola_wiki',
        project_id: 'proj_marola',
        name: 'Legislação Ambiental',
        root_path: '~/Casos/operacao-marola/docs/wiki',
        root_relative_path: 'docs/wiki',
        doc_count: 4,
        registered_at: iso(-3 * DAY),
      }),
      // F19 Fase 2 — uma wiki de NÍVEL WORKSPACE no seed, para o `preview:web` exercitar o
      // caminho de dois níveis (seletor agrupado do "salvar aprendizado", catálogo do turno).
      // Sem ela, a revisão de design só veria o caso de um nível, que é o que já existia.
      KnowledgeBundle.parse({
        bundle_id: 'kb_ws_procedimentos',
        project_id: null,
        workspace_id: WORKSPACE_DEFAULT_ID,
        name: 'Procedimentos do ambiente',
        root_path: '~/.pleiades/workspaces/default/knowledge/procedimentos',
        root_relative_path: 'procedimentos',
        doc_count: 3,
        registered_at: iso(-6 * DAY),
      }),
    ];

    // F4 — uma fonte de dados de exemplo para exercitar a aba "Dados" e os artefatos na :5181.
    this.dataSources = [
      {
        source_id: 'src_autos_ibama',
        project_id: 'proj_marola',
        relative_path: 'dados/autos_ibama.csv',
        format: 'csv',
        view_name: 'autos_ibama',
        registered_at: iso(-5 * DAY),
        last_refreshed_at: iso(-2 * DAY),
        row_count: 102384,
      },
    ];

    this.pushAudit('node.register', 'Nodo registrado no PLEIADES Server (node_id: nd_7f3a)', 'notice');
    this.pushAudit('model.inventory', 'Inventário Ollama atualizado: 6 modelos detectados', 'info');
    this.pushAudit('whitelist.local', 'Modelo qwen2.5:14b compartilhado localmente', 'info');
    this.pushAudit('permission.grant', 'Escrita aprovada por sessão em ~/Casos/operacao-marola', 'notice');
    this.pushAudit('tool.exec', 'Ferramenta "extrair-entidades" executada (s1)', 'info');
    this.pushAudit('git.commit', 'Commit a1c9f2e em operacao-marola', 'info');
  }

  private skill(
    id: string,
    name: string,
    version: string,
    kind: SkillPackage['kind'],
    perms: string[],
    sig: SkillPackage['signature_status'],
  ): SkillPackage {
    return {
      skill_package_id: id,
      name,
      version,
      kind,
      origin: 'global',
      install_path: `~/.pleiades/skills/${name}`,
      enabled: true,
      hash: Math.random().toString(16).slice(2, 14),
      signature_status: sig,
      declared_permissions: perms,
      installed_at: iso(-20 * DAY),
      updated_at: iso(-2 * DAY),
    };
  }

  private tool(
    id: string,
    name: string,
    title: string,
    version: string,
    filesystem: ToolManifest['permissions']['filesystem'],
    network: boolean,
    binaries: string[],
    config: ToolManifest['config'] = {},
  ): ToolPackage {
    const manifest: ToolManifest = {
      name,
      title,
      description: `Ferramenta pericial de exemplo (${title.toLowerCase()}).`,
      version,
      parameters: {
        type: 'object',
        properties: { arquivo: { type: 'string', description: 'Caminho relativo ao workspace' } },
        required: ['arquivo'],
      },
      execution: {
        kind: 'subprocess',
        command: ['python3', 'run.py'],
        timeout_seconds: 120,
        output: 'json',
        path_arguments: ['arquivo'],
      },
      permissions: { filesystem, network, runs_external_binary: binaries.length > 0 },
      requirements: { binaries, python_packages: [] },
      config,
    };
    return {
      tool_package_id: id,
      name,
      title,
      description: manifest.description,
      version,
      manifest,
      origin: 'local',
      install_path: `~/.pleiades/pi-home/agent/tools/${name}`,
      enabled: true,
      hash: '',
      signature_status: 'unsigned',
      installed_at: iso(-10 * DAY),
      updated_at: iso(-1 * DAY),
    };
  }

  private seedSession(
    title: string,
    projectId: string | null,
    provider: Session['provider'],
    model: string,
    path: Session['inference_path'],
    policy: Session['inference_policy'],
    when: number,
  ): string {
    const project = projectId ? this.getProject(projectId) : undefined;
    const s: Session = {
      session_id: uid('ses'),
      title,
      project_id: projectId,
      workspace_id: project?.workspace_id ?? this.activeWorkspaceId(),
      sandbox_id: project?.sandbox_id ?? null,
      persona_id: null,
      provider,
      model,
      inference_path: path,
      inference_policy: policy,
      enabled_workflow_ids: project?.default_workflow_ids ?? [],
      enabled_skill_ids: project?.default_skill_ids ?? [],
      enabled_tool_ids: project?.default_tool_ids ?? [],
      created_at: iso(when),
      updated_at: iso(when),
      last_activity_at: iso(when),
      storage_policy: 'clear',
      redaction_policy: 'off',
      continued_from_session_id: null,
      continued_to_session_id: null,
    };
    this.sessions.push(s);
    this.messages.set(s.session_id, []);
    return s.session_id;
  }

  private msg(sessionId: string, role: ChatMessage['role'], content: string): ChatMessage {
    return {
      message_id: uid('msg'),
      session_id: sessionId,
      role,
      content,
      mentions: [],
      streaming: false,
      created_at: iso(),
      tool_call_ids: [],
      diff_proposal_id: null,
    };
  }
}

export { buildMethodAnnex, methodAnnexFilename, type MethodAnnexInput } from './method-annex';
export {
  PROJECT_SCOPED_COLLECTIONS,
  globalReferences,
  projectSubgraph,
  type PortableKnowledgeBundle,
  type PortableProject,
  type ProjectGlobalReferences,
  type ProjectScopedCollection,
  type ProjectSubgraph,
  type ProjectSubgraphSource,
  type SubgraphBatchRun,
  type SubgraphSession,
} from './project-subgraph';

// `resource-bundle` e `zip` NÃO são reexportados aqui de propósito: dependem de
// node:fs/os/zlib e este índice é importado também pelo renderer (via o mock de
// `shared/backend.ts`), cujo bundle não pode arrastar módulos de Node. O processo main
// os importa pelo subpath `@pleiades/project-store/resource-bundle`, como já faz com
// `json-store`, `fs-workspace` e `git`.

/**
 * `project-bundle.ts` NÃO é reexportado aqui de propósito: é node-only (fs/os/zlib) e este
 * índice é importado pelo renderer. Quem precisa dele usa o subpath
 * `@pleiades/project-store/project-bundle`, como já acontece com `resource-bundle`.
 */
