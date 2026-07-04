/**
 * @pleiades/contracts — shared, versioned data contracts for the PLEIADES Harness.
 *
 * Spec: docs/desktop-harness-requirements-v3b.md §14. Contracts are runtime-independent
 * and modeled with zod (parallel to pydantic on the Python server). The HarnessEvent
 * contract (§14.8) is the central testability boundary between Pi and PLEIADES.
 */
import { z } from 'zod';

export const CONTRACTS_VERSION = '0.1.0';

/* ────────────────────────────────────────────────────────────────────────────
 * Inference paths & policy (§10A, RF-006, RF-017)
 * ──────────────────────────────────────────────────────────────────────────── */

/** The four initial inference paths, with distinct streaming/offline/governance traits. */
export const InferencePath = z.enum([
  'local_only', // Pi → Ollama direct. Streams. Offline. Not centrally governed.
  'pleiades_server', // App → PLEIADES Server → node. No streaming in MVP. Governed.
  'openshift_ai', // App → Red Hat OpenShift AI. Treated as remote institutional.
  'pi_provider', // Pi → external provider via /login. Streams. External.
]);
export type InferencePath = z.infer<typeof InferencePath>;

/** Per-project / per-thread inference policy mode (RF-017). */
export const InferenceMode = z.enum([
  'local_only',
  'pleiades_server_allowed',
  'openshift_ai_allowed',
  'pi_authenticated_providers_allowed',
]);
export type InferenceMode = z.infer<typeof InferenceMode>;

/** Project secrecy/inference profile (§15.6). */
export const SecrecyProfile = z.enum([
  'local_strict', // only local_only; file content never leaves the machine.
  'institutional_internal', // PLEIADES Server and/or OpenShift AI.
  'pi_subscriptions_allowed', // Pi authenticated providers (external).
  'mixed_controlled', // combines destinations with confirmation before non-local content.
]);
export type SecrecyProfile = z.infer<typeof SecrecyProfile>;

/** Permission profile (§15.5) — anti-fatigue grouping of permission gates. */
export const PermissionProfile = z.enum([
  'conservative', // default — every write/command/network/secret/external send asks.
  'trusted_workspace', // workspace read/write + safe commands auto; network/secrets ask.
  'free_read', // read/search auto; any write/command/send asks.
]);
export type PermissionProfile = z.infer<typeof PermissionProfile>;

export const StoragePolicy = z.enum(['clear', 'redacted', 'encrypted_content']);
export type StoragePolicy = z.infer<typeof StoragePolicy>;

export const InferencePolicy = z.object({
  inference_policy_id: z.string(),
  scope: z.enum(['project', 'session']),
  mode: InferenceMode,
  allowed_providers: z.array(z.string()),
  allowed_model_patterns: z.array(z.string()),
  requires_confirmation_for_non_local_content: z.boolean(),
  source: z.enum(['local_user', 'project_default', 'central_policy']),
});
export type InferencePolicy = z.infer<typeof InferencePolicy>;

/* ────────────────────────────────────────────────────────────────────────────
 * Models (§14.6)
 * ──────────────────────────────────────────────────────────────────────────── */

export const ModelProvider = z.enum([
  'local',
  'pleiades_server',
  'openshift_ai',
  'pi_authenticated_provider',
  'future_provider',
]);
export type ModelProvider = z.infer<typeof ModelProvider>;

export const ModelRuntime = z.enum([
  'ollama',
  'pleiades',
  'openshift_ai',
  'lm_studio',
  'llama_cpp',
  'vllm',
]);
export type ModelRuntime = z.infer<typeof ModelRuntime>;

export const ModelEndpoint = z.object({
  model_id: z.string(),
  display_name: z.string(),
  provider: ModelProvider,
  runtime: ModelRuntime,
  inference_path: InferencePath,
  supports_streaming: z.boolean(),
  available: z.boolean(),
  /** Dual whitelist (RF-003): local sharing + central approval. */
  shared_locally: z.boolean().default(false),
  approved_centrally: z.boolean().default(false),
  blocked_reason: z.string().nullable().default(null),
  context_window: z.number().int().positive().nullable().default(null),
  capabilities: z.array(z.string()).default([]),
  size_label: z.string().optional(),
});
export type ModelEndpoint = z.infer<typeof ModelEndpoint>;

/* ────────────────────────────────────────────────────────────────────────────
 * Sessions, projects, packages (§14.1–14.4)
 * ──────────────────────────────────────────────────────────────────────────── */

export const Session = z.object({
  session_id: z.string(),
  title: z.string(),
  project_id: z.string().nullable().default(null),
  workspace_id: z.string().nullable().default(null),
  provider: ModelProvider,
  model: z.string(),
  inference_path: InferencePath,
  inference_policy: InferenceMode,
  enabled_workflow_ids: z.array(z.string()).default([]),
  enabled_skill_ids: z.array(z.string()).default([]),
  enabled_tool_ids: z.array(z.string()).default([]),
  created_at: z.string(),
  updated_at: z.string(),
  last_activity_at: z.string(),
  storage_policy: StoragePolicy.default('clear'),
  redaction_policy: z.enum(['off', 'on']).default('off'),
});
export type Session = z.infer<typeof Session>;

export const GitProjectState = z.object({
  project_id: z.string(),
  is_git_repo: z.boolean(),
  repo_root: z.string().nullable(),
  current_branch: z.string().nullable(),
  remotes: z.array(z.object({ name: z.string(), url: z.string() })),
  working_tree_status: z.object({
    staged: z.number().int().nonnegative(),
    unstaged: z.number().int().nonnegative(),
    untracked: z.number().int().nonnegative(),
  }),
  auto_commit_enabled: z.boolean(),
  commit_policy: z.enum(['manual', 'auto_on_approval']),
  last_commit_hash: z.string().nullable(),
  last_commit_at: z.string().nullable(),
});
export type GitProjectState = z.infer<typeof GitProjectState>;

export const Project = z.object({
  project_id: z.string(),
  workspace_id: z.string(),
  name: z.string(),
  root_path: z.string(),
  default_provider: ModelProvider,
  default_model: z.string(),
  secrecy_profile: SecrecyProfile,
  default_inference_policy: InferenceMode,
  default_workflow_ids: z.array(z.string()).default([]),
  default_skill_ids: z.array(z.string()).default([]),
  default_tool_ids: z.array(z.string()).default([]),
  read_policy: z.enum(['workspace', 'denied']).default('workspace'),
  write_policy: z.enum(['approval', 'auto', 'denied']).default('approval'),
  command_policy: z.enum(['approval', 'safe_auto', 'denied']).default('approval'),
  network_policy: z.enum(['blocked', 'allowlist']).default('blocked'),
  git_policy: z.enum(['manual', 'auto_on_approval', 'off']).default('manual'),
  permission_profile: PermissionProfile,
  allowed_tools: z.array(z.string()).default([]),
});
export type Project = z.infer<typeof Project>;

export const SkillKind = z.enum(['workflow', 'skill', 'tool_bundle']);
export type SkillKind = z.infer<typeof SkillKind>;

export const SkillPackage = z.object({
  skill_package_id: z.string(),
  name: z.string(),
  description: z.string().optional(),
  version: z.string(),
  kind: SkillKind,
  origin: z.enum(['local', 'global', 'pleiades_server', 'repository', 'manual', 'unknown']),
  install_path: z.string(),
  enabled: z.boolean(),
  hash: z.string(),
  signature_status: z.enum(['unsigned', 'valid', 'invalid', 'unknown']),
  declared_permissions: z.array(z.string()),
  installed_at: z.string(),
  updated_at: z.string(),
});
export type SkillPackage = z.infer<typeof SkillPackage>;

/** Where a package is being installed from (RF-015; piloto não restringe origem). */
export const SkillInstallSource = z.object({
  kind: z.enum(['folder', 'git', 'npm']),
  /** Folder path, Git clone URL, or npm package spec (name[@version]). */
  location: z.string(),
});
export type SkillInstallSource = z.infer<typeof SkillInstallSource>;

export interface SkillInstallResult {
  ok: boolean;
  error?: string;
  /** The package that was just installed (when ok). */
  pkg?: SkillPackage;
  /** Refreshed global package list after the install. */
  packages: SkillPackage[];
}

/** A skill found in the machine's global ~/.agents/skills, available to import into the isolated Pi. */
export const ImportableSkill = z.object({
  name: z.string(),
  source_path: z.string(),
  description: z.string(),
});
export type ImportableSkill = z.infer<typeof ImportableSkill>;

export const ThreadPackageSelection = z.object({
  session_id: z.string(),
  package_id: z.string(),
  kind: z.enum(['workflow', 'skill', 'tool']),
  enabled: z.boolean(),
  source: z.enum(['project_default', 'thread_override', 'policy_required']),
});
export type ThreadPackageSelection = z.infer<typeof ThreadPackageSelection>;

/* ────────────────────────────────────────────────────────────────────────────
 * Tool calls & permission gates (§14.5, RF-013)
 * ──────────────────────────────────────────────────────────────────────────── */

export const ToolCallStatus = z.enum([
  'pending_approval',
  'running',
  'succeeded',
  'failed',
  'denied',
]);
export type ToolCallStatus = z.infer<typeof ToolCallStatus>;

export const ToolCall = z.object({
  tool_call_id: z.string(),
  session_id: z.string(),
  tool_name: z.string(),
  arguments_payload: z.record(z.unknown()),
  payload_storage_policy: StoragePolicy,
  status: ToolCallStatus,
  requires_approval: z.boolean(),
  approval_decision: z.enum(['approved', 'denied']).nullable().default(null),
  started_at: z.string().nullable().default(null),
  finished_at: z.string().nullable().default(null),
  error_payload: z.string().nullable().default(null),
  log_lines: z.array(z.string()).default([]),
});
export type ToolCall = z.infer<typeof ToolCall>;

export const PermissionRequest = z.object({
  request_id: z.string(),
  session_id: z.string(),
  kind: z.enum(['write', 'command', 'network', 'secret', 'server_send', 'export', 'git_push']),
  summary: z.string(),
  destination: z.string().nullable(),
  affected_paths: z.array(z.string()).default([]),
  reason: z.string(),
  command: z.string().nullable().default(null),
});
export type PermissionRequest = z.infer<typeof PermissionRequest>;

export const ApprovalScope = z.enum(['once', 'session', 'rule', 'workspace']);
export type ApprovalScope = z.infer<typeof ApprovalScope>;

/* ────────────────────────────────────────────────────────────────────────────
 * Diff / patch approval (§13A)
 * ──────────────────────────────────────────────────────────────────────────── */

export const DiffLine = z.object({
  type: z.enum(['context', 'add', 'remove']),
  text: z.string(),
  oldLine: z.number().int().nullable().default(null),
  newLine: z.number().int().nullable().default(null),
});
export type DiffLine = z.infer<typeof DiffLine>;

export const FileDiff = z.object({
  file_id: z.string(),
  path: z.string(),
  change: z.enum(['modify', 'create', 'delete']),
  additions: z.number().int().nonnegative(),
  deletions: z.number().int().nonnegative(),
  lines: z.array(DiffLine),
  decision: z.enum(['pending', 'approved', 'rejected']).default('pending'),
});
export type FileDiff = z.infer<typeof FileDiff>;

export const DiffProposal = z.object({
  proposal_id: z.string(),
  session_id: z.string(),
  summary: z.string(),
  files: z.array(FileDiff),
});
export type DiffProposal = z.infer<typeof DiffProposal>;

/* ────────────────────────────────────────────────────────────────────────────
 * Messages & @-mentions (RF-011, §12A.2A)
 * ──────────────────────────────────────────────────────────────────────────── */

export const FileMention = z.object({
  file_id: z.string(),
  label: z.string(), // e.g. "@exemplo.docx"
  relative_path: z.string(),
  hash: z.string().nullable().default(null),
  size_bytes: z.number().int().nonnegative().nullable().default(null),
});
export type FileMention = z.infer<typeof FileMention>;

export const ChatMessage = z.object({
  message_id: z.string(),
  session_id: z.string(),
  role: z.enum(['user', 'assistant', 'system']),
  content: z.string(),
  mentions: z.array(FileMention).default([]),
  inference_path: InferencePath.optional(),
  model: z.string().optional(),
  streaming: z.boolean().default(false),
  created_at: z.string(),
  /** When the assistant finished producing this turn; created_at → completed_at = duração. */
  completed_at: z.string().nullable().optional(),
  /** Embedded structured artifacts attached to an assistant turn. */
  tool_call_ids: z.array(z.string()).default([]),
  diff_proposal_id: z.string().nullable().default(null),
});
export type ChatMessage = z.infer<typeof ChatMessage>;

/* ────────────────────────────────────────────────────────────────────────────
 * HarnessEvent — versioned Pi↔PLEIADES boundary (§14.8)
 * ──────────────────────────────────────────────────────────────────────────── */

export const HarnessEventType = z.enum([
  'token',
  'tool_call_start',
  'tool_call_end',
  'message',
  'error',
  'permission_request',
  'diff_proposal',
  'done',
]);
export type HarnessEventType = z.infer<typeof HarnessEventType>;

export const HarnessEvent = z.object({
  event_id: z.string(),
  session_id: z.string(),
  type: HarnessEventType,
  payload: z.unknown(),
  payload_storage_policy: StoragePolicy.default('clear'),
  timestamp: z.string(),
});
export type HarnessEvent = z.infer<typeof HarnessEvent>;

/* ────────────────────────────────────────────────────────────────────────────
 * System / node status (RF-001, RF-002, RF-019, §12.4)
 * ──────────────────────────────────────────────────────────────────────────── */

export const ServiceStatus = z.enum([
  'active',
  'degraded',
  'disconnected',
  'blocked',
  'unavailable',
  'registering',
  'unconfigured',
]);
export type ServiceStatus = z.infer<typeof ServiceStatus>;

export const SystemStatus = z.object({
  node: z.object({
    state: ServiceStatus,
    node_id: z.string().nullable(),
    detail: z.string(),
  }),
  server: z.object({ state: ServiceStatus, url: z.string().nullable(), detail: z.string() }),
  openshift_ai: z.object({ state: ServiceStatus, detail: z.string() }),
  ollama: z.object({ state: ServiceStatus, secure: z.boolean(), detail: z.string() }),
  pi: z.object({ state: ServiceStatus, detail: z.string() }),
  offline: z.boolean(),
});
export type SystemStatus = z.infer<typeof SystemStatus>;

export const AuditEvent = z.object({
  event_id: z.string(),
  kind: z.string(),
  summary: z.string(),
  timestamp: z.string(),
  severity: z.enum(['info', 'notice', 'warning']),
});
export type AuditEvent = z.infer<typeof AuditEvent>;

export const WorkspaceFile = z.object({
  file_id: z.string(),
  name: z.string(),
  relative_path: z.string(),
  kind: z.enum(['file', 'dir', 'more']),
  size_bytes: z.number().int().nonnegative().nullable().default(null),
  children: z.lazy((): z.ZodTypeAny => z.array(WorkspaceFile)).optional(),
});
export type WorkspaceFile = {
  file_id: string;
  name: string;
  relative_path: string;
  /** 'more' é um nó sintético indicando itens omitidos pelo limite por pasta. */
  kind: 'file' | 'dir' | 'more';
  size_bytes: number | null;
  children?: WorkspaceFile[];
};

/* ────────────────────────────────────────────────────────────────────────────
 * Prompt templates — biblioteca de prompts (F2, RF-016)
 * Spec: docs/feature-f2-biblioteca-de-prompts.md
 * ──────────────────────────────────────────────────────────────────────────── */

export const PromptFieldType = z.enum([
  'text', // uma linha
  'multiline', // textarea
  'date', // date picker → ISO 8601 (yyyy-mm-dd)
  'select', // lista fechada (options)
  'workspace_file', // arquivo do projeto atual → vira menção @ (FileMention)
]);
export type PromptFieldType = z.infer<typeof PromptFieldType>;

export const PromptField = z.object({
  /** Identificador usado em {{name}} no corpo (slug: [a-z0-9_]+). */
  name: z.string().regex(/^[a-z0-9_]+$/),
  label: z.string(),
  type: PromptFieldType.default('text'),
  required: z.boolean().default(true),
  placeholder: z.string().optional(),
  default_value: z.string().optional(),
  /** Apenas para type='select'. */
  options: z.array(z.string()).optional(),
  help: z.string().optional(),
});
export type PromptField = z.infer<typeof PromptField>;

export const PromptTemplate = z.object({
  template_id: z.string(),
  title: z.string(),
  description: z.string().default(''),
  /** Agrupador principal (estilo LeIA Hub); tags complementam. */
  area: z.string().default(''),
  tags: z.array(z.string()).default([]),
  /** Markdown com placeholders {{campo}}. */
  body: z.string(),
  fields: z.array(PromptField).default([]),
  /** Vínculos opcionais — aplicados ao usar o template (persona chega com F1). */
  persona_id: z.string().nullable().default(null),
  preferred_model: z.string().nullable().default(null),
  origin: z.enum(['local', 'imported']).default('local'),
  created_at: z.string(),
  updated_at: z.string(),
  usage_count: z.number().int().nonnegative().default(0),
});
export type PromptTemplate = z.infer<typeof PromptTemplate>;

/** Patch de criação/edição: título e corpo são obrigatórios; o resto tem default. */
export type SavePromptTemplateInput = Partial<PromptTemplate> & { title: string; body: string };

const PLACEHOLDER_RE = /\{\{\s*([a-z0-9_]+)\s*\}\}/g;

/** Nomes de placeholder {{campo}} presentes no corpo, na ordem, sem duplicatas. */
export function extractPlaceholders(body: string): string[] {
  const seen = new Set<string>();
  for (const m of body.matchAll(PLACEHOLDER_RE)) {
    if (m[1]) seen.add(m[1]);
  }
  return [...seen];
}

/** Substitui {{campo}} pelos valores dados; placeholders sem valor viram string vazia. */
export function renderPromptBody(body: string, values: Record<string, string>): string {
  return body.replace(PLACEHOLDER_RE, (_all, name: string) => values[name] ?? '');
}

/** Formato do arquivo de exportação/importação de templates (compartilhamento por JSON). */
export const PROMPT_TEMPLATE_EXPORT_FORMAT = 'pleiades-prompt-templates';

export const PromptTemplateExport = z.object({
  format: z.literal(PROMPT_TEMPLATE_EXPORT_FORMAT),
  version: z.literal(1),
  templates: z.array(PromptTemplate),
});
export type PromptTemplateExport = z.infer<typeof PromptTemplateExport>;

export function serializePromptTemplates(templates: PromptTemplate[]): string {
  const payload: PromptTemplateExport = { format: PROMPT_TEMPLATE_EXPORT_FORMAT, version: 1, templates };
  return JSON.stringify(payload, null, 2);
}

/** Valida um JSON de exportação; lança Error com mensagem acionável (pt-BR) se inválido. */
export function parsePromptTemplatesExport(json: string): PromptTemplate[] {
  let raw: unknown;
  try {
    raw = JSON.parse(json);
  } catch {
    throw new Error('O arquivo não é um JSON válido.');
  }
  const parsed = PromptTemplateExport.safeParse(raw);
  if (!parsed.success) {
    throw new Error('O arquivo não é uma exportação de templates do PLEIADES (formato pleiades-prompt-templates v1).');
  }
  return parsed.data.templates;
}

/* ────────────────────────────────────────────────────────────────────────────
 * Client API surface — implemented by IPC bridge (Electron) and in-renderer mock.
 * ──────────────────────────────────────────────────────────────────────────── */

export interface SendMessageInput {
  session_id: string;
  content: string;
  mentions: FileMention[];
}

export interface CreateProjectInput {
  name: string;
  root_path: string;
  secrecy_profile: SecrecyProfile;
  permission_profile: PermissionProfile;
  git_policy: 'manual' | 'auto_on_approval' | 'off';
}

/**
 * Curated set of Pi providers the harness lets the user authenticate with an API key.
 * `id` must match the provider id Pi uses in its auth.json (verified against pi-ai's
 * env-api-keys table). OAuth-only subscriptions are out of scope here (handled separately).
 */
export const PROVIDER_KEY_OPTIONS = [
  { id: 'anthropic', label: 'Anthropic (Claude)' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'google', label: 'Google (Gemini)' },
  { id: 'openrouter', label: 'OpenRouter' },
  { id: 'xai', label: 'xAI (Grok)' },
  { id: 'groq', label: 'Groq' },
  { id: 'mistral', label: 'Mistral' },
  { id: 'deepseek', label: 'DeepSeek' },
  { id: 'together', label: 'Together AI' },
  { id: 'fireworks', label: 'Fireworks' },
  { id: 'cerebras', label: 'Cerebras' },
] as const;
export type ProviderKeyId = (typeof PROVIDER_KEY_OPTIONS)[number]['id'];
export const PROVIDER_KEY_IDS = PROVIDER_KEY_OPTIONS.map((p) => p.id) as readonly ProviderKeyId[];

/** UI-editable runtime settings (a safe subset of the harness settings — no secrets). */
export interface AppSettings {
  /** Max seconds to wait for a Pi turn before aborting. Higher for slow CPUs/GPUs. */
  piTimeoutSeconds: number;
  /** Whether an OpenRouter API key is configured for Pi (status only — kept for back-compat). */
  openRouterKeyConfigured: boolean;
  /** Per-provider flag: whether an API key is configured (status only — keys never exposed). */
  providerKeysConfigured: Record<string, boolean>;
}

export interface PleiadesClient {
  getSystemStatus(): Promise<SystemStatus>;
  listModels(): Promise<ModelEndpoint[]>;
  refreshModels(): Promise<ModelEndpoint[]>;

  /** Read the UI-editable runtime settings. */
  getSettings(): Promise<AppSettings>;
  /** Persist a partial settings patch; returns the merged result. Status-only fields are ignored. */
  saveSettings(patch: Partial<AppSettings>): Promise<AppSettings>;
  /** Write-only: set (non-empty) or clear (null/empty) the OpenRouter API key for Pi. Returns the merged settings. */
  setOpenRouterKey(key: string | null): Promise<AppSettings>;
  /** Write-only: set or clear the API key for any supported provider. Returns the merged settings. */
  setProviderKey(providerId: string, key: string | null): Promise<AppSettings>;

  listProjects(): Promise<Project[]>;
  createProject(input: CreateProjectInput): Promise<Project>;
  getGitState(projectId: string): Promise<GitProjectState | null>;
  listWorkspaceFiles(projectId: string): Promise<WorkspaceFile[]>;

  listSessions(): Promise<Session[]>;
  getSession(sessionId: string): Promise<Session | null>;
  createSession(input: Partial<Session> & { title?: string }): Promise<Session>;
  updateSession(sessionId: string, patch: Partial<Session>): Promise<Session>;
  deleteSession(sessionId: string): Promise<void>;

  getMessages(sessionId: string): Promise<ChatMessage[]>;
  sendMessage(input: SendMessageInput): Promise<void>;

  /** Biblioteca de prompts (F2). Exportação é client-side via serializePromptTemplates. */
  listPromptTemplates(): Promise<PromptTemplate[]>;
  /** Cria (sem template_id) ou atualiza (com template_id) um template. */
  savePromptTemplate(input: SavePromptTemplateInput): Promise<PromptTemplate>;
  deletePromptTemplate(templateId: string): Promise<void>;
  /** Incrementa usage_count; a renderização do corpo é feita no renderer. */
  markTemplateUsed(templateId: string): Promise<void>;
  /** Importa um JSON de exportação (valida formato); retorna a lista atualizada. */
  importPromptTemplates(json: string): Promise<PromptTemplate[]>;

  listSkillPackages(): Promise<SkillPackage[]>;
  /** Install a global skill/workflow/tool package from a folder, Git repo or npm (RF-015). */
  installSkillPackage(source: SkillInstallSource): Promise<SkillInstallResult>;
  /** Enable/disable an installed package; returns the refreshed list. */
  setSkillPackageEnabled(packageId: string, enabled: boolean): Promise<SkillPackage[]>;
  /** Remove an installed package from the managed directory; returns the refreshed list. */
  removeSkillPackage(packageId: string): Promise<SkillPackage[]>;
  /** Skills in the machine's global ~/.agents/skills not yet imported into the isolated Pi. */
  listImportableSkills(): Promise<ImportableSkill[]>;
  /** Copy a global skill into the isolated Pi dir; returns the refreshed installed list. */
  importSkill(name: string): Promise<SkillPackage[]>;
  listAuditEvents(): Promise<AuditEvent[]>;

  /** Approve/deny a pending permission gate (RF-013). */
  resolvePermission(requestId: string, decision: 'approved' | 'denied', scope: ApprovalScope): Promise<void>;
  /** Resolve a diff proposal — per-file or all (§13A). */
  resolveDiff(proposalId: string, decisions: Record<string, 'approved' | 'rejected'>): Promise<void>;

  /** Subscribe to streamed harness events; returns an unsubscribe fn. */
  onHarnessEvent(cb: (event: HarnessEvent) => void): () => void;
}
