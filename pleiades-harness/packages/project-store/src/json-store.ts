/**
 * Persistent JSON-backed store (node-only). Replaces the in-memory mock with durable state
 * under the per-user data dir (~/.pleiades on macOS/Linux, %APPDATA%/Pleiades on Windows),
 * so projects, sessions and messages survive restarts (RF-020). Content is stored in clear by
 * default (§15.2); SQLite via better-sqlite3 is the production target (§9.4) and can replace
 * this class behind the same surface.
 *
 * Imported only by the Electron main process.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import type {
  AuditEvent,
  ChatMessage,
  CreateProjectInput,
  InferencePath,
  InferenceMode,
  ModelProvider,
  Project,
  SecrecyProfile,
  Session,
  SkillPackage,
} from '@pleiades/contracts';

const iso = (): string => new Date().toISOString();
let seq = 0;
const uid = (p: string): string => `${p}_${Date.now().toString(36)}${(seq++).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

export function dataDir(): string {
  if (process.platform === 'win32') {
    return path.join(process.env.APPDATA ?? path.join(os.homedir(), 'AppData', 'Roaming'), 'Pleiades');
  }
  return path.join(os.homedir(), '.pleiades');
}

interface Persisted {
  version: 1;
  projects: Project[];
  sessions: Session[];
  messages: Record<string, ChatMessage[]>;
  audit: AuditEvent[];
}

const DEFAULT_PI_MODEL = 'openai-codex/gpt-5.5';

function inferenceForSecrecy(profile: SecrecyProfile): { provider: ModelProvider; model: string; mode: InferenceMode; path: InferencePath } {
  switch (profile) {
    case 'institutional_internal':
      return { provider: 'pleiades_server', model: 'PLEIADES-Forense-70B', mode: 'pleiades_server_allowed', path: 'pleiades_server' };
    case 'pi_subscriptions_allowed':
      return { provider: 'pi_authenticated_provider', model: DEFAULT_PI_MODEL, mode: 'pi_authenticated_providers_allowed', path: 'pi_provider' };
    default:
      return { provider: 'local', model: '', mode: 'local_only', path: 'local_only' };
  }
}

function pathForMode(mode: InferenceMode): InferencePath {
  switch (mode) {
    case 'pleiades_server_allowed':
      return 'pleiades_server';
    case 'openshift_ai_allowed':
      return 'openshift_ai';
    case 'pi_authenticated_providers_allowed':
      return 'pi_provider';
    default:
      return 'local_only';
  }
}

export class JsonStore {
  private file: string;
  private skillsDir: string;
  private state: Persisted;
  private defaultModel: string;

  constructor(defaultModel = '') {
    const dir = dataDir();
    fs.mkdirSync(dir, { recursive: true });
    this.skillsDir = path.join(dir, 'skills');
    fs.mkdirSync(this.skillsDir, { recursive: true });
    this.file = path.join(dir, 'store.json');
    this.defaultModel = defaultModel;
    this.state = this.load();
  }

  setDefaultModel(model: string): void {
    this.defaultModel = model;
  }

  private load(): Persisted {
    try {
      const raw = fs.readFileSync(this.file, 'utf8');
      const parsed = JSON.parse(raw) as Persisted;
      if (parsed && parsed.version === 1) return normalizePersisted(parsed);
    } catch {
      /* first run / corrupt → fresh */
    }
    return { version: 1, projects: [], sessions: [], messages: {}, audit: [] };
  }

  private persist(): void {
    fs.writeFileSync(this.file, JSON.stringify(this.state, null, 2), 'utf8');
  }

  /* ── projects ───────────────────────────────────────────────────────────── */
  listProjects(): Project[] {
    return structuredClone(this.state.projects);
  }
  getProject(id: string): Project | undefined {
    return this.state.projects.find((p) => p.project_id === id);
  }
  createProject(input: CreateProjectInput): Project {
    const inf = inferenceForSecrecy(input.secrecy_profile);
    const project: Project = {
      project_id: uid('proj'),
      workspace_id: uid('ws'),
      name: input.name,
      root_path: input.root_path,
      default_provider: inf.provider,
      default_model: inf.model || this.defaultModel,
      secrecy_profile: input.secrecy_profile,
      default_inference_policy: inf.mode,
      default_workflow_ids: [],
      default_skill_ids: [],
      default_tool_ids: [],
      read_policy: 'workspace',
      write_policy: 'approval',
      command_policy: input.permission_profile === 'trusted_workspace' ? 'safe_auto' : 'approval',
      network_policy: 'blocked',
      git_policy: input.git_policy,
      permission_profile: input.permission_profile,
      allowed_tools: ['ler', 'buscar', 'aplicar_patch', 'rodar_comando'],
    };
    this.state.projects.push(project);
    this.pushAudit('project.create', `Projeto "${project.name}" adicionado (${input.secrecy_profile})`, 'notice');
    this.persist();
    return structuredClone(project);
  }
  updateProject(id: string, patch: Partial<Project>): Project {
    const p = this.state.projects.find((x) => x.project_id === id);
    if (!p) throw new Error(`project ${id} not found`);
    Object.assign(p, patch);
    this.persist();
    return structuredClone(p);
  }

  /* ── sessions ───────────────────────────────────────────────────────────── */
  listSessions(): Session[] {
    return structuredClone(this.state.sessions).sort(
      (a, b) => Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at),
    );
  }
  getSession(id: string): Session | null {
    return this.state.sessions.find((s) => s.session_id === id) ?? null;
  }
  createSession(input: Partial<Session> & { title?: string }): Session {
    const now = iso();
    const project = input.project_id ? this.getProject(input.project_id) : undefined;
    const session: Session = {
      session_id: uid('ses'),
      title: input.title ?? 'Nova conversa',
      project_id: input.project_id ?? null,
      workspace_id: project?.workspace_id ?? null,
      provider: input.provider ?? project?.default_provider ?? 'local',
      model: input.model ?? project?.default_model ?? this.defaultModel,
      inference_path: input.inference_path ?? pathForMode(input.inference_policy ?? project?.default_inference_policy ?? 'local_only'),
      inference_policy: input.inference_policy ?? project?.default_inference_policy ?? 'local_only',
      enabled_workflow_ids: project?.default_workflow_ids ?? [],
      enabled_skill_ids: project?.default_skill_ids ?? [],
      enabled_tool_ids: project?.default_tool_ids ?? [],
      created_at: now,
      updated_at: now,
      last_activity_at: now,
      storage_policy: 'clear',
      redaction_policy: 'off',
    };
    this.state.sessions.unshift(session);
    this.state.messages[session.session_id] = [];
    this.persist();
    return structuredClone(session);
  }
  updateSession(id: string, patch: Partial<Session>): Session {
    const s = this.state.sessions.find((x) => x.session_id === id);
    if (!s) throw new Error(`session ${id} not found`);
    Object.assign(s, patch, { updated_at: iso() });
    this.persist();
    return structuredClone(s);
  }
  deleteSession(id: string): void {
    this.state.sessions = this.state.sessions.filter((s) => s.session_id !== id);
    delete this.state.messages[id];
    this.persist();
  }

  /* ── messages ───────────────────────────────────────────────────────────── */
  getMessages(sessionId: string): ChatMessage[] {
    return structuredClone(this.state.messages[sessionId] ?? []);
  }
  appendMessage(msg: ChatMessage): void {
    (this.state.messages[msg.session_id] ??= []).push(msg);
    const s = this.state.sessions.find((x) => x.session_id === msg.session_id);
    if (s) s.last_activity_at = iso();
    this.persist();
  }

  /* ── skills (discovered from ~/.pleiades/skills) & audit ──────────────────── */
  listSkillPackages(): SkillPackage[] {
    try {
      const entries = fs.readdirSync(this.skillsDir, { withFileTypes: true });
      return entries
        .filter((e) => e.isDirectory())
        .map((e) => readSkillManifest(path.join(this.skillsDir, e.name), e.name));
    } catch {
      return [];
    }
  }
  listAuditEvents(): AuditEvent[] {
    return structuredClone(this.state.audit).sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
  }
  pushAudit(kind: string, summary: string, severity: AuditEvent['severity'] = 'info'): void {
    this.state.audit.unshift({ event_id: uid('aud'), kind, summary, severity, timestamp: iso() });
    if (this.state.audit.length > 500) this.state.audit.length = 500;
    this.persist();
  }
}

function normalizePersisted(state: Persisted): Persisted {
  for (const project of state.projects) {
    if (project.secrecy_profile === 'pi_subscriptions_allowed') {
      project.default_provider = 'pi_authenticated_provider';
      project.default_inference_policy = 'pi_authenticated_providers_allowed';
      if (!project.default_model) project.default_model = DEFAULT_PI_MODEL;
    }
  }

  const projects = new Map(state.projects.map((p) => [p.project_id, p]));
  for (const session of state.sessions) {
    const project = session.project_id ? projects.get(session.project_id) : undefined;
    if (
      session.provider === 'pi_authenticated_provider' ||
      session.inference_policy === 'pi_authenticated_providers_allowed' ||
      project?.secrecy_profile === 'pi_subscriptions_allowed'
    ) {
      session.provider = 'pi_authenticated_provider';
      session.inference_policy = 'pi_authenticated_providers_allowed';
      session.inference_path = 'pi_provider';
      if (!session.model) session.model = project?.default_model || DEFAULT_PI_MODEL;
    }
  }
  return state;
}

function readSkillManifest(dir: string, name: string): SkillPackage {
  let version = '0.0.0';
  let declared: string[] = [];
  try {
    const pkg = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8')) as {
      version?: string;
      pleiades?: { permissions?: string[]; kind?: string };
    };
    version = pkg.version ?? version;
    declared = pkg.pleiades?.permissions ?? [];
  } catch {
    /* no manifest */
  }
  return {
    skill_package_id: `sk_${name}`,
    name,
    version,
    kind: 'skill',
    origin: 'global',
    install_path: dir,
    enabled: true,
    hash: '',
    signature_status: 'unsigned',
    declared_permissions: declared,
    installed_at: iso(),
    updated_at: iso(),
  };
}
