/**
 * Persistent JSON-backed store (node-only). Replaces the in-memory mock with durable state
 * under the per-user data dir (~/.pleiades on macOS/Linux, %APPDATA%/Pleiades on Windows),
 * so projects, sessions and messages survive restarts (RF-020). Content is stored in clear by
 * default (§15.2); SQLite via better-sqlite3 is the production target (§9.4) and can replace
 * this class behind the same surface.
 *
 * Imported only by the Electron main process.
 */
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { loadSettings, saveSettings } from './settings';
import {
  type AuditEvent,
  type AuditScope,
  type ChatMessage,
  type CreateProjectInput,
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
  type KnowledgeBundle,
  effectiveAllowedPaths,
  normalizeInferenceMode,
  normalizeInferencePath,
  pathForMode,
  parsePersonasExport,
  parsePromptTemplatesExport,
  type SecrecyProfile,
  type Session,
  type Workspace,
  type WorkspaceDeletionCheck,
  WORKSPACE_DEFAULT_ID,
  workspaceSlug,
  type ImportableSkill,
  type SkillInstallSource,
  type SkillPackage,
  type ToolManifest,
  type ToolPackage,
  type ToolRegistryEntry,
  effectiveToolConfig,
  missingToolConfig,
  parseToolManifest,
  Routine,
  type BatchRun,
  type BatchRunItem,
  type SaveRoutineInput,
} from '@pleiades/contracts';

const iso = (): string => new Date().toISOString();
let seq = 0;
const uid = (p: string): string => `${p}_${Date.now().toString(36)}${(seq++).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

export function dataDir(): string {
  // Override explícito — mesma convenção de env de `loadSettings` (PLEIADES_API_URL etc.).
  // Existe para que testes escrevam num diretório temporário em vez do ~/.pleiades real.
  const override = process.env.PLEIADES_DATA_DIR;
  if (override) return override;
  if (process.platform === 'win32') {
    return path.join(process.env.APPDATA ?? path.join(os.homedir(), 'AppData', 'Roaming'), 'Pleiades');
  }
  return path.join(os.homedir(), '.pleiades');
}

/**
 * Global, machine-wide skills dir shared across agent tools (each a dir with a SKILL.md).
 * The embedded Pi does NOT read this — it is only offered as an explicit *import source*
 * so the harness stays independent of the host machine's pre-existing skills.
 */
export function agentsSkillsDir(): string {
  return path.join(os.homedir(), '.agents', 'skills');
}

/**
 * Isolated skills dir of the embedded Pi: `<PI_CODING_AGENT_DIR>/skills`.
 * Must stay in sync with `piConfigDir()` in apps/desktop/src/main/piRuntime.ts
 * (~/.pleiades/pi-home/agent). The embedded Pi loads user skills from exactly here, so
 * skills the harness installs land where Pi actually reads them — and nothing leaks in
 * from the machine's global skills.
 */
/**
 * Rejeição vinda do `validate` da instalação (hoje: scanner de manifesto, F8).
 * Existe para o store distinguir "pacote recusado por política" — cuja mensagem já é
 * acionável — de "falha ao materializar a origem", que ganha prefixo genérico.
 */
export class PackageRejected extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'PackageRejected';
  }
}

/**
 * Raiz dos recursos de um Workspace: `~/.pleiades/workspaces/<id>/` (F19 §7.2).
 *
 * Skills e ferramentas são instaladas **fisicamente por Workspace**, e é o diretório que
 * define a que ambiente elas pertencem — não um campo. Duas versões da mesma capacidade em
 * Workspaces diferentes são duas pastas, e é isso que torna a divergência de versão livre
 * (§7.1), dispensando o registry versionado que a arquitetura original exigia.
 *
 * O `PI_CODING_AGENT_DIR` NÃO é particionado: é onde vive o `auth.json` do Pi, e um por
 * Workspace faria o usuário reautenticar em cada ambiente.
 */
export function workspaceResourcesDir(workspaceId: string, base = dataDir()): string {
  return path.join(base, 'workspaces', workspaceId);
}

export function embeddedPiSkillsDir(workspaceId: string, base = dataDir()): string {
  return path.join(workspaceResourcesDir(workspaceId, base), 'skills');
}

/** Irmão de `skills/`; cada subpasta é uma ferramenta instalada com seu `tool.json` (F7). */
export function embeddedPiToolsDir(workspaceId: string, base = dataDir()): string {
  return path.join(workspaceResourcesDir(workspaceId, base), 'tools');
}

/**
 * Terceiro irmão de `skills/` e `tools/` (F19 Fase 2 §3): as wikis OKF que pertencem ao
 * ambiente, e não a um caso. Cada subpasta é um bundle, e o nome dela é o
 * `root_relative_path` do registro — mesma relação que uma pasta de skill tem com o pacote.
 *
 * Mora aqui, e não dentro de um projeto "sede", porque um projeto pode ser excluído,
 * arquivado ou movido, e levaria junto o conhecimento de todo o ambiente.
 */
export function workspaceKnowledgeDir(workspaceId: string, base = dataDir()): string {
  return path.join(workspaceResourcesDir(workspaceId, base), 'knowledge');
}

/**
 * Raízes anteriores à F19, quando skills e ferramentas eram globais. Existem apenas para a
 * migração do §7.6 — que **move** o conteúdo para o `Default`. Mover, e não copiar: uma
 * árvore órfã aqui continuaria sendo encontrada pela descoberta automática do Pi, que é
 * exatamente o vazamento entre Workspaces que o §7.3 fecha.
 */
export function legacyPiSkillsDir(base = dataDir()): string {
  return path.join(base, 'pi-home', 'agent', 'skills');
}
export function legacyPiToolsDir(base = dataDir()): string {
  return path.join(base, 'pi-home', 'agent', 'tools');
}

/**
 * O caminho está dentro de uma pasta gerenciada de skills/ferramentas de ALGUM Workspace?
 *
 * Usado pelo gate de "abrir pasta no gerenciador de arquivos" do main. Mora aqui, e não lá,
 * porque é o layout do §7.2 que decide — e o layout é conhecimento deste módulo. Antes da
 * F19 o gate comparava com duas constantes globais; com a partição, seriam N, e uma lista
 * montada no chamador envelheceria a cada Workspace criado.
 *
 * Aceita `<data>/workspaces/<qualquer>/{skills,tools}/…` e as raízes legadas, que ainda
 * podem existir quando a migração do §7.6 não conseguiu mover tudo.
 */
export function isManagedResourcePath(target: string): boolean {
  const resolved = path.resolve(target);
  const inside = (root: string): boolean => {
    const rel = path.relative(path.resolve(root), resolved);
    return !!rel && !rel.startsWith('..') && !path.isAbsolute(rel);
  };
  if (inside(legacyPiSkillsDir()) || inside(legacyPiToolsDir())) return true;

  const root = path.join(dataDir(), 'workspaces');
  const rel = path.relative(path.resolve(root), resolved);
  if (!rel || rel.startsWith('..') || path.isAbsolute(rel)) return false;
  // `<workspace>/<skills|tools>/<pacote>[/…]` — exige o pacote, para o gate não liberar a
  // própria pasta `skills/` nem a raiz do Workspace.
  const parts = rel.split(path.sep);
  return parts.length >= 3 && (parts[1] === 'skills' || parts[1] === 'tools');
}

/** Per-package metadata the disk scan can't recover (enable state, install origin). */
interface SkillOverride {
  enabled?: boolean;
  origin?: SkillPackage['origin'];
  installed_at?: string;
  /**
   * Origem concreta da instalação (pasta, URL do repo, spec npm). O `origin` acima só
   * guarda o *tipo*; sem isto não dá para reinstalar por cima na atualização. Ausente
   * nas skills instaladas antes desta gravação — a UI pede a origem uma vez.
   */
  source?: { kind: SkillInstallSource['kind']; location: string };
  /** SHA-256 do conteúdo na instalação/atualização — usado para dizer "nada mudou". */
  hash?: string;
  /** Quando a pasta foi substituída por uma atualização (distinto de `installed_at`). */
  updated_at?: string;
}

/** Per-tool metadata the disk scan can't recover (mirror of SkillOverride — F7). */
interface ToolOverride {
  enabled?: boolean;
  origin?: ToolPackage['origin'];
  installed_at?: string;
  /** SHA-256 do conteúdo do pacote no momento da instalação (F7 Fase 3 — selo de origem). */
  hash?: string;
  /** Valores de configuração não-secretos gravados pelo usuário (schema no manifesto). */
  config?: Record<string, string | number | boolean>;
}

interface Persisted {
  /**
   * 1 → 2: introdução de Workspaces (F19 Fase 1a).
   * 2 → 3: overrides de skill/ferramenta aninhados por Workspace (Fase 1c).
   *
   * `load` aceita todas e normaliza as antigas; a migração vive em `normalizePersisted`,
   * como toda a linhagem anterior.
   */
  version: 3;
  workspaces: Workspace[];
  projects: Project[];
  sessions: Session[];
  messages: Record<string, ChatMessage[]>;
  audit: AuditEvent[];
  /**
   * Aninhados por Workspace: `overrides[workspace_id][package_id]`.
   *
   * O id de um pacote deriva do nome da pasta (`sk_<pasta>`) e, com instalação por Workspace
   * (F19 §7.4), é único DENTRO do Workspace — `sk_impeccable` no Cyber e no Dev são a mesma
   * capacidade em versões possivelmente diferentes. Num mapa plano os dois compartilhariam
   * estado de habilitação, hash e origem: desabilitar num ambiente desabilitaria no outro.
   */
  skillOverrides?: Record<string, Record<string, SkillOverride>>;
  toolOverrides?: Record<string, Record<string, ToolOverride>>;
  promptTemplates?: PromptTemplate[];
  personas?: Persona[];
  dataSources?: DataSource[];
  knowledgeBundles?: KnowledgeBundle[];
  routines?: Routine[];
  batchRuns?: BatchRun[];
  batchRunItems?: Record<string, BatchRunItem[]>;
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

/** Os dois mapas de override, para operações que tratam skill e ferramenta igual. */
function kindBuckets(state: Persisted): [Record<string, Record<string, unknown>>][] {
  return [
    [(state.skillOverrides ??= {}) as Record<string, Record<string, unknown>>],
    [(state.toolOverrides ??= {}) as Record<string, Record<string, unknown>>],
  ];
}

export class JsonStore {
  private file: string;
  /**
   * Raiz de dados FIXADA na construção. `dataDir()` deriva de `$HOME`/env, e resolver de
   * novo a cada acesso faria a instância seguir uma troca de `$HOME` no meio da vida — que
   * é o que os testes fazem, e nesse caso a instância passaria a escrever no `~/.pleiades`
   * real do usuário. O que varia por Workspace é o SEGMENTO, não a raiz.
   */
  private readonly dataRoot: string;
  private state: Persisted;
  private defaultModel: string;

  constructor(defaultModel = '') {
    const dir = dataDir();
    fs.mkdirSync(dir, { recursive: true });
    this.dataRoot = dir;
    this.file = path.join(dir, 'store.json');
    this.defaultModel = defaultModel;
    this.state = this.load();
    this.ensureDefaultWorkspace();
    this.migrateLegacyResourceDirs();
    this.ensureSystemPersonas();
  }

  /**
   * Diretórios de recursos do Workspace ATIVO (F19 §7.2).
   *
   * Eram campos fixados no construtor; viraram getters porque o alvo agora depende do
   * ambiente ativo, que muda em tempo de execução. Todos os ~15 pontos de uso continuam
   * escrevendo `this.skillsDir` — a troca de campo por getter é o que fez a partição caber
   * sem reescrever instalação, atualização e remoção.
   */
  /**
   * Overrides do Workspace ativo. Todo acesso a `state.skillOverrides` passa por aqui — o
   * mapa aninhado nunca é indexado direto, para não haver um segundo lugar decidindo a que
   * ambiente um override pertence.
   */
  private skillOv(): Record<string, SkillOverride> {
    const all = (this.state.skillOverrides ??= {});
    return (all[this.activeWorkspaceId()] ??= {});
  }
  private toolOv(): Record<string, ToolOverride> {
    const all = (this.state.toolOverrides ??= {});
    return (all[this.activeWorkspaceId()] ??= {});
  }

  private get skillsDir(): string {
    const dir = embeddedPiSkillsDir(this.activeWorkspaceId(), this.dataRoot);
    fs.mkdirSync(dir, { recursive: true });
    return dir;
  }
  private get toolsDir(): string {
    const dir = embeddedPiToolsDir(this.activeWorkspaceId(), this.dataRoot);
    fs.mkdirSync(dir, { recursive: true });
    return dir;
  }

  /**
   * Migração do §7.6: leva o que estava nas raízes globais para o `Default`.
   *
   * Move pasta a pasta, e não a árvore inteira, para que uma falha isolada (arquivo em uso,
   * permissão) custe uma skill e não a migração. O que falhar fica onde está e é tentado de
   * novo no próximo startup — nunca aborta o boot, porque ficar sem app é pior que ficar com
   * uma skill no lugar antigo.
   *
   * Idempotente: sem as raízes antigas, não faz nada.
   */
  private migrateLegacyResourceDirs(): void {
    const moves: [string, string][] = [
      [legacyPiSkillsDir(this.dataRoot), embeddedPiSkillsDir(WORKSPACE_DEFAULT_ID, this.dataRoot)],
      [legacyPiToolsDir(this.dataRoot), embeddedPiToolsDir(WORKSPACE_DEFAULT_ID, this.dataRoot)],
    ];
    for (const [from, to] of moves) {
      let entries: fs.Dirent[];
      try {
        entries = fs.readdirSync(from, { withFileTypes: true });
      } catch {
        continue; // raiz antiga não existe — instalação nova ou já migrada
      }
      fs.mkdirSync(to, { recursive: true });
      let moved = 0;
      for (const entry of entries) {
        if (!entry.isDirectory()) continue;
        const dest = path.join(to, entry.name);
        if (fs.existsSync(dest)) continue; // já migrada; a do destino é a boa
        try {
          fs.renameSync(path.join(from, entry.name), dest);
          moved++;
        } catch {
          /* fica onde está; nova tentativa no próximo startup */
        }
      }
      // Só remove a raiz antiga quando ela ficou vazia — sobrou algo, sobrou por um motivo.
      try {
        if (fs.readdirSync(from).length === 0) fs.rmdirSync(from);
      } catch {
        /* best-effort */
      }
      if (moved > 0) {
        this.pushAudit(
          'workspace.resources.migrate',
          `${moved} ${moved === 1 ? 'pacote movido' : 'pacotes movidos'} para o workspace Default.`,
          'notice',
        );
      }
    }
  }

  /**
   * Garante o Workspace reservado (F19 §3 da arquitetura). Idempotente; roda a cada startup,
   * como `ensureSystemPersonas`. Vem ANTES dela porque toda a migração do §5 carimba
   * `WORKSPACE_DEFAULT_ID`, e um store sem esse registro ficaria com órfãos apontando para
   * um Workspace que não existe.
   *
   * Também reafirma `builtin` e desfaz `archived`: são invariantes do `Default`, e um arquivo
   * editado à mão ou restaurado de backup não deve conseguir violá-los.
   */
  private ensureDefaultWorkspace(): void {
    const list = (this.state.workspaces ??= []);
    const existing = list.find((w) => w.workspace_id === WORKSPACE_DEFAULT_ID);
    if (existing) {
      existing.builtin = true;
      existing.archived = false;
      return;
    }
    const now = iso();
    list.unshift({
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
    this.persist();
  }

  /**
   * Workspace ativo (F19 §6.2). Costura única: todo carimbo de escrita e todo filtro de
   * leitura passa por aqui.
   *
   * Lido de `settings.json`, com queda para o `Default` quando aponta para um Workspace
   * inexistente ou arquivado — é o caminho de um store restaurado de backup, e falhar ali
   * deixaria o app sem ambiente nenhum. A queda é silenciosa de propósito: não é erro do
   * usuário, e o seletor mostra onde ele está.
   */
  activeWorkspaceId(): string {
    const saved = loadSettings(this.dataRoot).activeWorkspaceId;
    if (!saved) return WORKSPACE_DEFAULT_ID;
    const ws = (this.state.workspaces ?? []).find((w) => w.workspace_id === saved);
    return ws && !ws.archived ? ws.workspace_id : WORKSPACE_DEFAULT_ID;
  }

  /** Troca o ativo. Rejeita id desconhecido ou arquivado — a UI nunca deve chegar aqui. */
  setActiveWorkspace(id: string): Workspace {
    const ws = (this.state.workspaces ?? []).find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    if (ws.archived) throw new Error('Workspace arquivado: desarquive antes de ativá-lo.');
    saveSettings({ activeWorkspaceId: id }, this.dataRoot);
    return structuredClone(ws);
  }

  /**
   * Cria um Workspace. A composição do `start_from` (mínimo vs. duplicar) é da Fase 1c —
   * aqui nasce apenas o registro, que é o que o filtro precisa para existir e ser testado.
   */
  updateWorkspace(id: string, patch: Partial<Workspace>): Workspace {
    const ws = (this.state.workspaces ?? []).find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    // Identidade, `builtin` e `archived` não vêm por patch: o primeiro quebraria referências,
    // e os outros dois têm caminhos próprios com invariantes (ver `setWorkspaceArchived`).
    const { workspace_id: _id, builtin: _b, archived: _a, created_at: _c, ...allowed } = patch;
    if (allowed.name !== undefined) {
      if (!allowed.name.trim()) throw new Error('Informe um nome para o workspace.');
      ws.slug = this.uniqueWorkspaceSlug(allowed.name, id);
    }
    Object.assign(ws, allowed, { updated_at: iso() });
    this.persist();
    return structuredClone(ws);
  }

  /**
   * Arquivar é reversível e não destrói nada (§30.1 da arquitetura): o Workspace sai do
   * seletor e suas rotinas não disparam, mas todo o conteúdo permanece.
   */
  setWorkspaceArchived(id: string, archived: boolean): Workspace {
    const ws = (this.state.workspaces ?? []).find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    if (ws.builtin && archived) throw new Error('O workspace Default não pode ser arquivado.');
    // Arquivar o ativo deixaria o app num ambiente que ele mesmo esconde: a troca vem antes.
    if (archived && id === this.activeWorkspaceId()) {
      throw new Error('Este workspace está ativo: troque de workspace antes de arquivá-lo.');
    }
    ws.archived = archived;
    ws.updated_at = iso();
    this.pushAudit(
      archived ? 'workspace.archive' : 'workspace.unarchive',
      `Workspace "${ws.name}" ${archived ? 'arquivado' : 'desarquivado'}.`,
      'notice',
    );
    this.persist();
    return structuredClone(ws);
  }

  /**
   * Vistoria da exclusão — **não escreve nada** (§9.4). Mesma disciplina de
   * `inspectProjectMove` e do preview de pacote: o usuário vê o estrago antes de autorizá-lo,
   * com números concretos e a lista do que NÃO será tocado.
   */
  inspectWorkspaceDeletion(id: string): WorkspaceDeletionCheck {
    const ws = (this.state.workspaces ?? []).find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');

    const projects = this.state.projects.filter((p) => p.workspace_id === id);
    const projectIds = new Set(projects.map((p) => p.project_id));
    const countDirs = (root: string): number => {
      try {
        return fs.readdirSync(root, { withFileTypes: true }).filter((e) => e.isDirectory() && !e.name.startsWith('.')).length;
      } catch {
        return 0;
      }
    };
    return {
      workspace_id: id,
      name: ws.name,
      projects: projects.length,
      sessions: this.state.sessions.filter((x) => x.workspace_id === id).length,
      routines: (this.state.routines ?? []).filter((r) => projectIds.has(r.project_id)).length,
      batch_runs: (this.state.batchRuns ?? []).filter((r) => projectIds.has(r.project_id)).length,
      skill_packages: countDirs(embeddedPiSkillsDir(id, this.dataRoot)),
      tool_packages: countDirs(embeddedPiToolsDir(id, this.dataRoot)),
      /**
       * F19 Fase 2 §7 — as wikis do ambiente são o ÚNICO conteúdo de usuário que a exclusão
       * de Workspace destrói: as pastas de projeto sobrevivem, estas não. Contadas pelo
       * registro, e não pelo disco, porque é o registro que diz o que o app criou ali.
       */
      knowledge_bundles: (this.state.knowledgeBundles ?? []).filter(
        (b) => !b.project_id && b.workspace_id === id,
      ).length,
      // O que o diálogo precisa afirmar que sobrevive: a pasta do projeto é do usuário.
      untouched_root_paths: projects.map((p) => p.root_path),
    };
  }

  /**
   * Exclusão em cascata (§6.5). Estende a de `deleteProject` um nível acima.
   *
   * NÃO cascateia a auditoria: a trilha sobrevive ao que ela audita — mesma regra do
   * `deleteProject`, e o próprio `workspace.delete` faz parte dela. Também não toca nas
   * pastas de projeto no disco (são do usuário) nem nos recursos de outros Workspaces.
   */
  deleteWorkspace(id: string): void {
    const ws = (this.state.workspaces ?? []).find((w) => w.workspace_id === id);
    if (!ws) throw new Error('Workspace não encontrado.');
    if (ws.builtin) throw new Error('O workspace Default não pode ser excluído.');
    if (id === this.activeWorkspaceId()) {
      throw new Error('Este workspace está ativo: troque de workspace antes de excluí-lo.');
    }

    const projectIds = new Set(this.state.projects.filter((p) => p.workspace_id === id).map((p) => p.project_id));
    for (const session of this.state.sessions.filter((x) => x.workspace_id === id)) {
      delete this.state.messages[session.session_id];
    }
    this.state.sessions = this.state.sessions.filter((x) => x.workspace_id !== id);
    this.state.projects = this.state.projects.filter((p) => p.workspace_id !== id);
    this.state.personas = (this.state.personas ?? []).filter((p) => p.workspace_id !== id);
    this.state.promptTemplates = (this.state.promptTemplates ?? []).filter((t) => t.workspace_id !== id);
    // Dois níveis (F19 Fase 2 §7): as wikis dos projetos deste Workspace, e as do próprio
    // Workspace. As pastas destas últimas somem com o `workspaceResourcesDir` abaixo — são o
    // único conteúdo do usuário que a exclusão de Workspace destrói, e a vistoria avisa.
    this.state.knowledgeBundles = (this.state.knowledgeBundles ?? []).filter(
      (b) => !(b.project_id && projectIds.has(b.project_id)) && b.workspace_id !== id,
    );
    this.state.dataSources = (this.state.dataSources ?? []).filter((d) => !projectIds.has(d.project_id));
    this.state.routines = (this.state.routines ?? []).filter((r) => !projectIds.has(r.project_id));
    for (const run of this.state.batchRuns ?? []) {
      if (projectIds.has(run.project_id)) delete this.state.batchRunItems?.[run.run_id];
    }
    this.state.batchRuns = (this.state.batchRuns ?? []).filter((r) => !projectIds.has(r.project_id));

    // Skills e ferramentas do ambiente somem de verdade — é o outro lado da instalação
    // física do §7.1, e por isso a vistoria conta os pacotes antes de perguntar.
    fs.rmSync(workspaceResourcesDir(id, this.dataRoot), { recursive: true, force: true });
    delete (this.state.skillOverrides ?? {})[id];
    delete (this.state.toolOverrides ?? {})[id];

    this.state.workspaces = (this.state.workspaces ?? []).filter((w) => w.workspace_id !== id);
    this.pushAudit('workspace.delete', `Workspace "${ws.name}" excluído.`, 'notice');
    this.persist();
  }

  private uniqueWorkspaceSlug(name: string, exceptId?: string): string {
    const list = this.state.workspaces ?? [];
    const base = workspaceSlug(name);
    let slug = base;
    for (let n = 2; list.some((w) => w.slug === slug && w.workspace_id !== exceptId); n++) slug = `${base}-${n}`;
    return slug;
  }

  createWorkspace(input: { name: string; description?: string; icon?: string; color?: string }): Workspace {
    if (!input.name.trim()) throw new Error('Informe um nome para o workspace.');
    const now = iso();
    const list = (this.state.workspaces ??= []);
    const ws: Workspace = {
      workspace_id: uid('ws'),
      slug: this.uniqueWorkspaceSlug(input.name),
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
    list.push(ws);
    this.pushAudit('workspace.create', `Workspace "${ws.name}" criado.`, 'notice');
    this.persist();
    return structuredClone(ws);
  }

  /**
   * Composição do §29.2 — copia CONFIGURAÇÃO e RECURSOS LOCAIS da origem, e não seus
   * projetos, conversas, arquivos, memória ou auditoria. Duplicar um ambiente é reaproveitar
   * o ferramental; o trabalho feito nele pertence a onde foi feito.
   *
   * `minimal` não precisa de código: um Workspace recém-criado já é o piso funcional (§29.1)
   * — personas de sistema (que valem em todos) e os padrões da instalação.
   */
  duplicateWorkspace(sourceId: string, input: { name: string; description?: string; icon?: string; color?: string }): Workspace {
    const source = (this.state.workspaces ?? []).find((w) => w.workspace_id === sourceId);
    if (!source) throw new Error('Workspace de origem não encontrado.');

    const created = this.createWorkspace({
      icon: source.icon,
      color: source.color,
      ...input,
    });
    created.active_persona_id = source.active_persona_id;

    // Recursos locais: personas e prompts do usuário (as de sistema têm workspace nulo e já
    // valem em todos — copiá-las criaria duplicatas sem dono).
    for (const persona of this.state.personas ?? []) {
      if (persona.workspace_id !== sourceId) continue;
      (this.state.personas ??= []).push({
        ...structuredClone(persona),
        persona_id: uid('psn'),
        workspace_id: created.workspace_id,
      });
    }
    for (const template of this.state.promptTemplates ?? []) {
      if (template.workspace_id !== sourceId) continue;
      (this.state.promptTemplates ??= []).push({
        ...structuredClone(template),
        template_id: uid('tpl'),
        workspace_id: created.workspace_id,
        usage_count: 0,
      });
    }

    // Wikis do ambiente (F19 Fase 2 §7): a pasta vai junto na cópia física logo abaixo; aqui
    // só os registros, com `bundle_id` novo. Reaproveitar o id ligaria as duas cópias — mesma
    // razão de personas e prompts acima.
    for (const bundle of this.state.knowledgeBundles ?? []) {
      if (bundle.project_id || bundle.workspace_id !== sourceId) continue;
      (this.state.knowledgeBundles ??= []).push({
        ...structuredClone(bundle),
        bundle_id: uid('kb'),
        workspace_id: created.workspace_id,
        root_path: path.join(
          workspaceKnowledgeDir(created.workspace_id, this.dataRoot),
          bundle.root_relative_path,
        ),
      });
    }

    // Skills, ferramentas e conhecimento: cópia física, que é o que a instalação por
    // Workspace exige (§7.1) e o que a wiki de ambiente herda dela (Fase 2 §3).
    const resourceDir: Record<'skills' | 'tools' | 'knowledge', (ws: string) => string> = {
      skills: (ws) => embeddedPiSkillsDir(ws, this.dataRoot),
      tools: (ws) => embeddedPiToolsDir(ws, this.dataRoot),
      knowledge: (ws) => workspaceKnowledgeDir(ws, this.dataRoot),
    };
    for (const kind of ['skills', 'tools', 'knowledge'] as const) {
      try {
        fs.cpSync(resourceDir[kind](sourceId), resourceDir[kind](created.workspace_id), { recursive: true });
      } catch {
        /* origem sem recursos daquele tipo */
      }
    }
    const bucket = kindBuckets(this.state);
    for (const [all] of bucket) {
      const fromOv = all[sourceId];
      if (fromOv) all[created.workspace_id] = structuredClone(fromOv);
    }

    const stored = (this.state.workspaces ?? []).find((w) => w.workspace_id === created.workspace_id)!;
    stored.active_persona_id = source.active_persona_id;
    this.persist();
    return structuredClone(stored);
  }

  /* ── isolamento (F19 §6) ─────────────────────────────────────────────────────
   * Os predicados abaixo são o ÚNICO ponto onde o boundary é aplicado. Ver §6.1: o
   * renderer não é o único consumidor do store — o backend do main resolve aqui o que o
   * agente vai enxergar, antes de spawnar o Pi. Filtrar na UI deixaria a tela certa e o
   * agente com o Workspace inteiro.
   */

  /** `null` no registro = vale em todos (personas de sistema, eventos de máquina). */
  private inActiveWorkspace(workspaceId: string | null | undefined): boolean {
    return workspaceId == null || workspaceId === this.activeWorkspaceId();
  }

  /**
   * Herança via projeto (§3.2): rotinas e execuções em lote não guardam Workspace próprio,
   * porque `project_id` é obrigatório nelas e um campo repetido poderia divergir do projeto.
   * Projeto inexistente → fora: registro órfão não deve reaparecer em ambiente nenhum.
   */
  private projectInActiveWorkspace(projectId: string): boolean {
    const project = this.state.projects.find((p) => p.project_id === projectId);
    return !!project && this.inActiveWorkspace(project.workspace_id);
  }

  /**
   * Pares NÃO-FILTRADOS, para checagem de identidade e integridade referencial (§13.1.1).
   *
   * NÃO EXPOR no `PleiadesClient`. Existem porque `project_id`, `session_id`, `persona_id`,
   * `template_id` e `routine_id` são únicos na INSTALAÇÃO, não por Workspace: a importação
   * de projeto (F17) precisa descobrir que um id já existe *em outro* Workspace, senão
   * conclui "é novo" e adota — dois registros com o mesmo id, referenciados por sessões,
   * rotinas, fontes de dados, wikis e auditoria.
   *
   * Se você veio até aqui para "consertar" um filtro que parece estar escondendo algo: o
   * filtro está certo. Use estes apenas para responder "existe em algum lugar?".
   */
  findProjectAnyWorkspace(id: string): Project | undefined {
    return structuredClone(this.state.projects.find((p) => p.project_id === id));
  }
  findSessionAnyWorkspace(id: string): Session | undefined {
    return structuredClone(this.state.sessions.find((x) => x.session_id === id));
  }
  getMessagesAnyWorkspace(sessionId: string): ChatMessage[] {
    return structuredClone(this.state.messages[sessionId] ?? []);
  }

  /** Reancora atomicamente um projeto e todo estado que carrega Workspace próprio. */
  moveProjectToWorkspace(projectId: string, workspaceId: string): void {
    if (!this.state.workspaces.some((w) => w.workspace_id === workspaceId && !w.archived)) {
      throw new Error(`Workspace de destino não encontrado ou arquivado: ${workspaceId}`);
    }
    const project = this.state.projects.find((p) => p.project_id === projectId);
    if (!project) return;
    project.workspace_id = workspaceId;
    for (const session of this.state.sessions) {
      if (session.project_id === projectId) session.workspace_id = workspaceId;
    }
    for (const event of this.state.audit) {
      if (event.project_id === projectId) event.workspace_id = workspaceId;
    }
    this.persist();
  }
  findPersonaAnyWorkspace(id: string): Persona | undefined {
    return structuredClone((this.state.personas ?? []).find((p) => p.persona_id === id));
  }
  findPromptTemplateAnyWorkspace(id: string): PromptTemplate | undefined {
    return structuredClone((this.state.promptTemplates ?? []).find((t) => t.template_id === id));
  }
  findRoutineAnyWorkspace(id: string): Routine | undefined {
    return structuredClone((this.state.routines ?? []).find((r) => r.routine_id === id));
  }

  /* ── workspaces ─────────────────────────────────────────────────────────── */
  listWorkspaces(includeArchived = false): Workspace[] {
    const all = structuredClone(this.state.workspaces ?? []);
    return includeArchived ? all : all.filter((w) => !w.archived);
  }
  getWorkspace(id: string): Workspace | undefined {
    return structuredClone((this.state.workspaces ?? []).find((w) => w.workspace_id === id));
  }

  /** Semeia/atualiza as personas de sistema (F4). Idempotente; roda a cada startup. */
  private ensureSystemPersonas(): void {
    const list = (this.state.personas ??= []);
    for (const persona of buildSystemPersonas(iso())) {
      const idx = list.findIndex((p) => p.persona_id === persona.persona_id);
      if (idx >= 0) {
        const previous = list[idx]!;
        // Preserva created_at/last_used_at; atualiza o resto (o prompt pode evoluir entre versões).
        list[idx] = { ...persona, created_at: previous.created_at, last_used_at: previous.last_used_at };
      } else {
        list.unshift(persona);
      }
    }
    this.persist();
  }

  setDefaultModel(model: string): void {
    this.defaultModel = model;
  }

  private load(): Persisted {
    try {
      const raw = fs.readFileSync(this.file, 'utf8');
      const parsed = JSON.parse(raw) as Persisted;
      // A versão 1 é lida e migrada aqui mesmo; nada de arquivo de migração à parte, porque
      // o conserto retroativo sempre morou em `normalizePersisted` (ver rename da F19 Fase 0).
      const version = (parsed as { version?: number } | null)?.version;
      if (parsed && typeof version === 'number' && version >= 1 && version <= 3) {
        return normalizePersisted(parsed, version);
      }
    } catch {
      /* first run / corrupt → fresh */
    }
    return { version: 3, workspaces: [], projects: [], sessions: [], messages: {}, audit: [], skillOverrides: {} };
  }

  /**
   * Escrita atômica: grava num temporário irmão e renomeia por cima. `rename(2)` é atômico
   * dentro do mesmo sistema de arquivos, então um leitor concorrente — outra instância do
   * app, um cliente de sync, ou o próprio usuário inspecionando o arquivo — vê sempre o
   * estado anterior ou o novo, nunca um JSON truncado no meio. Um `writeFileSync` direto
   * trunca antes de escrever, e uma queda no meio custa o store inteiro.
   *
   * Mesmo padrão do staging de ferramentas (F7). Pré-condição da F17 e do `.pleiades/meta/`,
   * onde o arquivo pode estar numa pasta sincronizada.
   */
  private persist(): void {
    const tmp = `${this.file}.tmp-${process.pid.toString(36)}${(seq++).toString(36)}`;
    try {
      fs.writeFileSync(tmp, JSON.stringify(this.state, null, 2), 'utf8');
      fs.renameSync(tmp, this.file);
    } catch (err) {
      try {
        fs.rmSync(tmp, { force: true });
      } catch {
        /* o temporário órfão não deve mascarar o erro real da escrita */
      }
      throw err;
    }
  }

  /* ── projects ───────────────────────────────────────────────────────────── */
  listProjects(): Project[] {
    return structuredClone(this.state.projects.filter((p) => this.inActiveWorkspace(p.workspace_id)));
  }
  /** Filtrado: id de outro Workspace devolve `undefined`. Para identidade, ver `findProjectAnyWorkspace`. */
  getProject(id: string): Project | undefined {
    return this.state.projects.find((p) => p.project_id === id && this.inActiveWorkspace(p.workspace_id));
  }
  createProject(input: CreateProjectInput): Project {
    const inf = inferenceForSecrecy(input.secrecy_profile);
    const project: Project = {
      project_id: uid('proj'),
      workspace_id: this.activeWorkspaceId(),
      sandbox_id: uid('sb'),
      name: input.name,
      root_path: input.root_path,
      default_provider: inf.provider,
      default_model: inf.model || this.defaultModel,
      secrecy_profile: input.secrecy_profile,
      default_inference_policy: inf.mode,
      default_workflow_ids: [],
      default_skill_ids: [],
      default_tool_ids: [],
      read_policy: 'project',
      write_policy: 'approval',
      command_policy: input.permission_profile === 'trusted_workspace' ? 'safe_auto' : 'approval',
      network_policy: 'blocked',
      git_policy: input.git_policy,
      permission_profile: input.permission_profile,
      allowed_tools: ['ler', 'buscar', 'aplicar_patch', 'rodar_comando'],
      archived: false,
    };
    this.state.projects.push(project);
    this.pushAudit('project.create', `Projeto "${project.name}" adicionado (${input.secrecy_profile})`, 'notice', {
      project_id: project.project_id,
    });
    // `pushAudit` já persiste o estado completo, inclusive o projeto inserido acima.
    // Persistir de novo duplicaria JSON.stringify + escrita atômica do store inteiro.
    return structuredClone(project);
  }
  updateProject(id: string, patch: Partial<Project>): Project {
    const p = this.state.projects.find((x) => x.project_id === id);
    if (!p) throw new Error(`project ${id} not found`);
    Object.assign(p, patch);
    this.persist();
    return structuredClone(p);
  }

  /* ── adoção (F17 Fase 1) ──────────────────────────────────────────────────
   * `create*` gera id novo; adotar é o oposto: a entidade chega com identidade própria e
   * precisa entrar preservando-a. É o que permite reimportar um pacote sobre o mesmo
   * projeto em vez de duplicá-lo — e o que a adoção de pasta do `.pleiades/meta/` vai usar.
   * Substituem por id quando já existe: a decisão de sobrescrever é de quem chama.
   */
  adoptProject(project: Project): Project {
    const copy = structuredClone(project);
    const idx = this.state.projects.findIndex((p) => p.project_id === copy.project_id);
    if (idx >= 0) this.state.projects[idx] = copy;
    else this.state.projects.push(copy);
    this.persist();
    return structuredClone(copy);
  }
  adoptSession(session: Session, messages: ChatMessage[]): Session {
    // Clona: guardar o array do chamador por referência faria o estado do store e o objeto
    // de quem importou mutarem juntos — e uma mensagem nova aqui apareceria "já presente"
    // no pacote lido, escondendo divergência que a resolução de conflito precisa enxergar.
    const copy = structuredClone(session);
    const idx = this.state.sessions.findIndex((s) => s.session_id === copy.session_id);
    if (idx >= 0) this.state.sessions[idx] = copy;
    else this.state.sessions.unshift(copy);
    this.state.messages[copy.session_id] = structuredClone(messages);
    this.persist();
    return structuredClone(copy);
  }
  adoptRoutine(routine: Routine): Routine {
    const copy = structuredClone(routine);
    const list = (this.state.routines ??= []);
    const idx = list.findIndex((r) => r.routine_id === copy.routine_id);
    if (idx >= 0) list[idx] = copy;
    else list.unshift(copy);
    this.persist();
    return structuredClone(copy);
  }
  adoptAuditEvents(events: AuditEvent[]): void {
    // União por `event_id`, nunca substituição: perder evento de auditoria por importação
    // seria o pior default possível (F17 §9).
    const known = new Set(this.state.audit.map((e) => e.event_id));
    const novos = events.filter((e) => !known.has(e.event_id));
    if (novos.length === 0) return;
    this.state.audit = [...novos, ...this.state.audit].sort(
      (a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp),
    );
    if (this.state.audit.length > 500) this.state.audit.length = 500;
    this.persist();
  }
  /**
   * Remove o projeto e **todo** o subgrafo que pertence a ele. A lista precisa cobrir cada
   * entidade com `project_id`: sessões/mensagens, bundles de conhecimento (F3), fontes de
   * dados (F4) e rotinas com seus runs e itens (F6). Até 2026-08 as quatro últimas ficavam
   * para trás, apontando para um projeto inexistente.
   *
   * A auditoria **não** é cascateada de propósito: a trilha sobrevive ao que ela audita, e
   * o próprio `project.delete` faz parte dela.
   */
  deleteProject(id: string): void {
    const project = this.state.projects.find((x) => x.project_id === id);
    const orphanedSessions = this.state.sessions.filter((s) => s.project_id === id);
    for (const s of orphanedSessions) delete this.state.messages[s.session_id];
    this.state.sessions = this.state.sessions.filter((s) => s.project_id !== id);
    this.state.projects = this.state.projects.filter((p) => p.project_id !== id);
    this.state.knowledgeBundles = (this.state.knowledgeBundles ?? []).filter((b) => b.project_id !== id);
    this.state.dataSources = (this.state.dataSources ?? []).filter((s) => s.project_id !== id);
    this.state.routines = (this.state.routines ?? []).filter((r) => r.project_id !== id);
    for (const run of this.state.batchRuns ?? []) {
      if (run.project_id === id) delete this.state.batchRunItems?.[run.run_id];
    }
    this.state.batchRuns = (this.state.batchRuns ?? []).filter((r) => r.project_id !== id);
    if (project) this.pushAudit('project.delete', `Projeto "${project.name}" excluído.`, 'notice', { project_id: id });
    this.persist();
  }

  /* ── sessions ───────────────────────────────────────────────────────────── */
  listSessions(): Session[] {
    return structuredClone(this.state.sessions.filter((x) => this.inActiveWorkspace(x.workspace_id))).sort(
      (a, b) => Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at),
    );
  }
  getSession(id: string): Session | null {
    return this.state.sessions.find((s) => s.session_id === id && this.inActiveWorkspace(s.workspace_id)) ?? null;
  }
  createSession(input: Partial<Session> & { title?: string }): Session {
    const now = iso();
    const project = input.project_id ? this.getProject(input.project_id) : undefined;
    const persona = input.persona_id ? this.getPersona(input.persona_id) : undefined;

    let provider = input.provider ?? project?.default_provider ?? 'local';
    let model = input.model ?? project?.default_model ?? this.defaultModel;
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
      // F16: aqui só há a rota — o inventário de modelos (e portanto a custódia declarada de um
      // provedor OpenAI-compat) não alcança o store. `effectiveAllowedPaths` nunca devolve
      // `openai_compat`, então o efeito é FAIL-CLOSED: uma persona cujo padrão aponte para um
      // provedor configurado cai para o local até a Fase 2 injetar o resolvedor de zona.
      const allowed = effectiveAllowedPaths([persona.secrecy_ceiling, project?.secrecy_profile]);
      if (!allowed.includes(path)) {
        provider = 'local';
        model = this.defaultModel;
        policy = 'local_only';
        path = 'local_only';
      }
      persona.last_used_at = now;
    }

    const session: Session = {
      session_id: uid('ses'),
      title: input.title ?? (persona ? `Conversa com ${persona.name}` : 'Nova conversa'),
      project_id: input.project_id ?? null,
      // Herda do projeto quando há um; a avulsa recebe o ativo. Nunca aceita workspace do
      // chamador: seria a porta lateral para escrever fora do boundary (F19 §6.4).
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
    this.state.sessions.unshift(session);
    this.state.messages[session.session_id] = [];
    // Emitido depois da sessão entrar no estado, e não junto de `last_used_at`, para o evento
    // já nascer com `session_id` — de onde `pushAudit` deriva o projeto.
    if (persona) {
      this.pushAudit('persona.use', `Conversa iniciada com a persona "${persona.name}"`, 'info', {
        session_id: session.session_id,
      });
    }
    this.persist();
    return structuredClone(session);
  }
  updateSession(id: string, patch: Partial<Session>): Session {
    const s = this.state.sessions.find((x) => x.session_id === id);
    if (!s) throw new Error(`session ${id} not found`);
    if (patch.persona_id !== undefined && patch.persona_id !== s.persona_id) {
      // Uma conversa tem no máximo uma persona, do início ao fim (F1 §6.0).
      if ((this.state.messages[id] ?? []).length > 0) {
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
    this.persist();
    return structuredClone(s);
  }
  deleteSession(id: string): void {
    this.state.sessions = this.state.sessions.filter((s) => s.session_id !== id);
    delete this.state.messages[id];
    this.persist();
  }

  /* ── messages ───────────────────────────────────────────────────────────── */
  /** Filtrado pela sessão: mensagem é conteúdo de conversa, e conversa pertence a um Workspace. */
  getMessages(sessionId: string): ChatMessage[] {
    const session = this.state.sessions.find((x) => x.session_id === sessionId);
    if (session && !this.inActiveWorkspace(session.workspace_id)) return [];
    return structuredClone(this.state.messages[sessionId] ?? []);
  }
  appendMessage(msg: ChatMessage): void {
    (this.state.messages[msg.session_id] ??= []).push(msg);
    const s = this.state.sessions.find((x) => x.session_id === msg.session_id);
    if (s) s.last_activity_at = iso();
    this.persist();
  }
  deleteMessagesFrom(sessionId: string, messageId: string): ChatMessage[] {
    const list = this.state.messages[sessionId] ?? [];
    const idx = list.findIndex((m) => m.message_id === messageId);
    if (idx < 0) throw new Error('Mensagem não encontrada.');
    const next = list.slice(0, idx);
    this.state.messages[sessionId] = next;
    const s = this.state.sessions.find((x) => x.session_id === sessionId);
    if (s) s.last_activity_at = iso();
    this.persist();
    return structuredClone(next);
  }

  /* ── personas (F1 — interlocutores restritos) ─────────────────────────────────── */
  listPersonas(): Persona[] {
    // `workspace_id: null` = persona de sistema, visível em todos os Workspaces.
    return structuredClone((this.state.personas ?? []).filter((p) => this.inActiveWorkspace(p.workspace_id))).sort(
      (a, b) => a.name.localeCompare(b.name, 'pt-BR'),
    );
  }
  getPersona(id: string): Persona | undefined {
    return (this.state.personas ?? []).find((p) => p.persona_id === id && this.inActiveWorkspace(p.workspace_id));
  }
  savePersona(input: SavePersonaInput): Persona {
    if (!input.name.trim()) throw new Error('Informe um nome para a persona.');
    if (!input.system_prompt.trim()) throw new Error('As instruções da persona não podem ficar vazias.');
    const list = (this.state.personas ??= []);
    const existing = input.persona_id ? list.find((p) => p.persona_id === input.persona_id) : undefined;
    if (existing?.origin === 'system') throw new Error('Persona do sistema não pode ser editada.');
    // Persona.parse normaliza defaults e valida enums (teto de sigilo, origem etc.).
    // origin 'system' nunca vem do usuário — só o seed cria personas de sistema.
    const persona = Persona.parse({
      ...(existing ?? {}),
      ...input,
      persona_id: existing?.persona_id ?? uid('psn'),
      // Persona do usuário pertence ao Workspace ativo; a de sistema fica com `null` (vale
      // em todos) e é semeada por `ensureSystemPersonas`, que não passa por aqui.
      workspace_id: existing?.workspace_id ?? this.activeWorkspaceId(),
      origin: existing?.origin ?? (input.origin === 'system' ? 'local' : input.origin) ?? 'local',
      last_used_at: existing?.last_used_at ?? null,
      created_at: existing?.created_at ?? iso(),
      updated_at: iso(),
    });
    if (existing) {
      Object.assign(existing, persona);
    } else {
      list.unshift(persona);
    }
    this.persist();
    return structuredClone(persona);
  }
  deletePersona(personaId: string): void {
    const target = (this.state.personas ?? []).find((p) => p.persona_id === personaId);
    if (target?.origin === 'system') throw new Error('Persona do sistema não pode ser removida.');
    this.state.personas = (this.state.personas ?? []).filter((p) => p.persona_id !== personaId);
    this.persist();
  }
  /** Importa um JSON de exportação; ids em conflito ganham id novo. Retorna a lista completa. */
  importPersonas(json: string): Persona[] {
    const incoming = parsePersonasExport(json);
    const list = (this.state.personas ??= []);
    const known = new Set(list.map((p) => p.persona_id));
    for (const persona of incoming) {
      const id = known.has(persona.persona_id) ? uid('psn') : persona.persona_id;
      known.add(id);
      list.unshift({ ...persona, persona_id: id, origin: 'imported', updated_at: iso() });
    }
    this.persist();
    return this.listPersonas();
  }

  /* ── fontes de dados (F4 — metadados; as views vivem no DuckDB do projeto) ──── */
  listDataSources(projectId: string): DataSource[] {
    return structuredClone((this.state.dataSources ?? []).filter((d) => d.project_id === projectId));
  }
  getDataSource(sourceId: string): DataSource | undefined {
    return (this.state.dataSources ?? []).find((d) => d.source_id === sourceId);
  }
  addDataSource(source: DataSource): DataSource {
    const list = (this.state.dataSources ??= []);
    const idx = list.findIndex((d) => d.source_id === source.source_id);
    if (idx >= 0) list[idx] = source;
    else list.push(source);
    this.persist();
    return structuredClone(source);
  }
  updateDataSource(source: DataSource): DataSource {
    return this.addDataSource(source);
  }
  removeDataSourceRecord(sourceId: string): void {
    this.state.dataSources = (this.state.dataSources ?? []).filter((d) => d.source_id !== sourceId);
    this.persist();
  }

  /* ── bundles de conhecimento (F3 — wikis OKF; F19 Fase 2 — nível Workspace) ──── */
  listKnowledgeBundles(projectId: string): KnowledgeBundle[] {
    return structuredClone(
      (this.state.knowledgeBundles ?? []).filter((b) => b.project_id === projectId),
    ).sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'));
  }
  /**
   * Wikis do Workspace ativo (F19 Fase 2). Sem parâmetro, pela mesma regra do §6.2 da Fase 1:
   * o ativo é estado ambiente do processo, não argumento de ~90 assinaturas.
   */
  listWorkspaceKnowledgeBundles(): KnowledgeBundle[] {
    const active = this.activeWorkspaceId();
    return structuredClone(
      (this.state.knowledgeBundles ?? []).filter((b) => !b.project_id && b.workspace_id === active),
    ).sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'));
  }
  getKnowledgeBundle(bundleId: string): KnowledgeBundle | undefined {
    return (this.state.knowledgeBundles ?? []).find((b) => b.bundle_id === bundleId);
  }
  addKnowledgeBundle(bundle: KnowledgeBundle): KnowledgeBundle {
    // Idempotente por id, como `addDataSource` — senão reimportar um pacote duplicaria a wiki.
    const list = (this.state.knowledgeBundles ??= []);
    const idx = list.findIndex((b) => b.bundle_id === bundle.bundle_id);
    if (idx >= 0) list[idx] = bundle;
    else list.push(bundle);
    this.persist();
    return structuredClone(bundle);
  }
  removeKnowledgeBundle(bundleId: string): void {
    this.state.knowledgeBundles = (this.state.knowledgeBundles ?? []).filter(
      (b) => b.bundle_id !== bundleId,
    );
    this.persist();
  }

  /* ── prompt templates (F2 — biblioteca de prompts) ─────────────────────────── */
  listPromptTemplates(): PromptTemplate[] {
    return structuredClone((this.state.promptTemplates ?? []).filter((t) => this.inActiveWorkspace(t.workspace_id))).sort(
      (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at),
    );
  }
  savePromptTemplate(input: SavePromptTemplateInput): PromptTemplate {
    if (!input.title.trim()) throw new Error('Informe um título para o template.');
    if (!input.body.trim()) throw new Error('O corpo do template não pode ficar vazio.');
    const list = (this.state.promptTemplates ??= []);
    const existing = input.template_id ? list.find((t) => t.template_id === input.template_id) : undefined;
    // PromptTemplate.parse normaliza defaults e valida os campos (nomes de placeholder etc.).
    const tpl = PromptTemplate.parse({
      ...(existing ?? {}),
      ...input,
      template_id: existing?.template_id ?? uid('tpl'),
      workspace_id: existing?.workspace_id ?? this.activeWorkspaceId(),
      origin: existing?.origin ?? input.origin ?? 'local',
      created_at: existing?.created_at ?? iso(),
      updated_at: iso(),
      usage_count: existing?.usage_count ?? 0,
    });
    if (existing) {
      Object.assign(existing, tpl);
    } else {
      list.unshift(tpl);
    }
    this.persist();
    return structuredClone(tpl);
  }
  deletePromptTemplate(templateId: string): void {
    const list = this.state.promptTemplates ?? [];
    this.state.promptTemplates = list.filter((t) => t.template_id !== templateId);
    this.persist();
  }
  markTemplateUsed(templateId: string): void {
    const tpl = (this.state.promptTemplates ?? []).find((t) => t.template_id === templateId);
    if (!tpl) return;
    tpl.usage_count += 1; // uso não altera updated_at (marcador de mudança de conteúdo)
    this.persist();
  }
  /** Importa um JSON de exportação; ids em conflito ganham id novo. Retorna a lista completa. */
  importPromptTemplates(json: string): PromptTemplate[] {
    const incoming = parsePromptTemplatesExport(json);
    const list = (this.state.promptTemplates ??= []);
    const known = new Set(list.map((t) => t.template_id));
    for (const tpl of incoming) {
      const id = known.has(tpl.template_id) ? uid('tpl') : tpl.template_id;
      known.add(id);
      list.unshift({ ...tpl, template_id: id, origin: 'imported', updated_at: iso() });
    }
    this.persist();
    return this.listPromptTemplates();
  }

  /* ── skills (isolated in the embedded Pi's agentDir/skills) & audit ─────────── */
  listSkillPackages(): SkillPackage[] {
    // Only the embedded Pi's isolated skills dir is scanned, so the harness never
    // surfaces (or runs) skills from the machine's global ~/.agents/skills. To bring a
    // global skill in, the user imports it explicitly (listImportableSkills/importSkill).
    const byName = new Map<string, SkillPackage>();
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(this.skillsDir, { withFileTypes: true });
    } catch {
      entries = [];
    }
    for (const e of entries) {
      // Pastas com ponto na frente são internas da atualização (`.staging-`, `.replacing-`);
      // nome de skill nunca começa com ponto (ver `sanitizeSkillDirName`).
      if (!e.isDirectory() || e.name.startsWith('.') || byName.has(e.name)) continue;
      byName.set(e.name, readSkillManifest(path.join(this.skillsDir, e.name), e.name));
    }
    const overrides = this.skillOv();
    return [...byName.values()]
      .map((pkg) => {
        const ov = overrides[pkg.skill_package_id];
        if (!ov) return pkg;
        return {
          ...pkg,
          enabled: ov.enabled ?? pkg.enabled,
          origin: ov.origin ?? pkg.origin,
          installed_at: ov.installed_at ?? pkg.installed_at,
          updated_at: ov.updated_at ?? ov.installed_at ?? pkg.updated_at,
          hash: ov.hash ?? pkg.hash,
          source: ov.source,
        };
      })
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  /**
   * Install a package into the managed dir (~/.pleiades/skills) from a folder, Git repo or npm.
   *
   * `validate` roda com o pacote já materializado mas **antes** de ser registrado: lançar
   * ali desfaz a instalação por inteiro (é o gancho do scanner de manifesto, F8).
   */
  installSkillPackage(source: SkillInstallSource, validate?: (dir: string) => void): SkillPackage {
    const location = source.location.trim();
    if (!location) throw new Error('Informe a origem do pacote.');

    const destName = sanitizeSkillDirName(skillDirNameFor(source));
    const dest = path.join(this.skillsDir, destName);
    if (fs.existsSync(dest)) {
      throw new Error(`Já existe um pacote instalado em "${destName}". Remova-o antes de reinstalar.`);
    }

    const origin: SkillPackage['origin'] =
      source.kind === 'folder' ? 'local' : source.kind === 'git' ? 'repository' : 'manual';

    let commit: string | undefined;
    try {
      commit = materializeInstallSource(source, dest).commit;
    } catch (err) {
      fs.rmSync(dest, { recursive: true, force: true });
      throw new Error(installErrorMessage(source.kind, err));
    }

    try {
      validate?.(dest);
    } catch (err) {
      // Rejeitado na validação: nada fica no disco nem no estado.
      fs.rmSync(dest, { recursive: true, force: true });
      throw err;
    }

    const pkg = readSkillManifest(dest, destName);
    const hash = hashPackageDir(dest);
    const now = iso();
    const overrides = this.skillOv();
    // A origem concreta fica gravada aqui — é o que torna a atualização um clique só.
    const recordedSource: SkillInstallSource = { kind: source.kind, location, ...(commit ? { commit } : {}) };
    overrides[pkg.skill_package_id] = {
      enabled: true,
      origin,
      installed_at: now,
      updated_at: now,
      hash,
      source: recordedSource,
    };
    this.persist();
    // `installed_at` vem do override, não do manifesto: `readSkillManifest` carimba a hora
    // da leitura, e devolver aquele valor faria o retorno divergir por milissegundos do que
    // `listSkillPackages()` mostra logo em seguida.
    return {
      ...pkg,
      origin,
      enabled: true,
      hash,
      installed_at: now,
      updated_at: now,
      source: recordedSource,
    };
  }

  /**
   * Reinstala uma skill por cima da instalação existente (pasta, Git ou npm).
   *
   * Três garantias que a diferenciam de `installSkillPackage`:
   * — **a pasta não muda de nome**: `sk_<pasta>` é o id referenciado por
   *   `persona.enabled_skill_ids` e `session.enabled_skill_ids`, então renomear na
   *   atualização romperia os vínculos. O nome derivado da origem é ignorado de propósito;
   * — **staging antes da troca**: materializa e valida numa pasta temporária dentro do dir
   *   gerenciado (mesmo filesystem → rename barato) e só derruba a instalação atual depois
   *   que a nova passou. Origem quebrada ou rejeitada pela F8 deixa a skill velha intacta;
   * — **o estado sobrevive**: `enabled` e `installed_at` são preservados; só `updated_at`,
   *   `hash` e a origem gravada mudam.
   *
   * `source` é opcional: sem ele, usa a origem gravada na instalação. Skills instaladas
   * antes desta gravação não têm nenhuma — aí o chamador precisa informar (a UI pergunta).
   */
  updateSkillPackage(
    packageId: string,
    source?: SkillInstallSource,
    validate?: (dir: string) => void,
  ): { pkg: SkillPackage; changed: boolean } {
    const current = this.listSkillPackages().find((p) => p.skill_package_id === packageId);
    if (!current) throw new Error('Pacote não encontrado.');

    const previous = this.skillOv()[packageId];
    const effective: SkillInstallSource | undefined = source ?? previous?.source;
    if (!effective || !effective.location.trim()) {
      throw new Error('Esta skill não tem origem registrada; informe de onde atualizar.');
    }
    const location = effective.location.trim();

    // A pasta atual precisa estar sob o dir gerenciado — mesma regra da remoção.
    const target = path.resolve(current.install_path);
    const root = path.resolve(this.skillsDir);
    const rel = path.relative(root, target);
    if (rel === '' || rel.startsWith('..') || path.isAbsolute(rel)) {
      throw new Error('Pacote fora do diretório gerenciado; atualize manualmente.');
    }
    const destName = path.basename(target);

    fs.mkdirSync(this.skillsDir, { recursive: true });
    const staging = fs.mkdtempSync(path.join(this.skillsDir, '.staging-'));
    const previousHash = previous?.hash ?? '';
    let hash: string;
    let commit: string | undefined;
    try {
      commit = materializeInstallSource({ kind: effective.kind, location }, staging).commit;
      if (!hasSkillManifest(staging)) {
        throw new Error('A origem não contém um SKILL.md (nem um package.json legado).');
      }
      validate?.(staging);
      hash = hashPackageDir(staging);
      // Troca em dois passos: a instalação atual sai de cena antes do rename, e só é
      // apagada quando a nova já está no lugar. Se o rename final falhar, ela volta.
      const backup = path.join(this.skillsDir, `.replacing-${destName}-${Date.now()}`);
      fs.renameSync(target, backup);
      try {
        fs.renameSync(staging, target);
      } catch (err) {
        fs.renameSync(backup, target);
        throw err;
      }
      fs.rmSync(backup, { recursive: true, force: true });
    } catch (err) {
      fs.rmSync(staging, { recursive: true, force: true });
      throw err instanceof PackageRejected ? err : new Error(installErrorMessage(effective.kind, err));
    }

    const origin: SkillPackage['origin'] =
      effective.kind === 'folder' ? 'local' : effective.kind === 'git' ? 'repository' : 'manual';
    const pkg = readSkillManifest(target, destName);
    const now = iso();
    const overrides = this.skillOv();
    // A origem é reescrita inteira, e não mesclada: o commit gravado tem de descrever o que
    // está instalado *agora*. Manter o commit anterior quando a origem nova não deu nenhum
    // (mudou para pasta/npm, ou o `git` falhou) faria a verificação mentir depois.
    const recordedSource: SkillInstallSource = {
      kind: effective.kind,
      location,
      ...(commit ? { commit } : {}),
    };
    overrides[packageId] = {
      ...previous,
      enabled: previous?.enabled ?? true,
      origin,
      installed_at: previous?.installed_at ?? now,
      updated_at: now,
      hash,
      source: recordedSource,
    };
    this.persist();
    return {
      pkg: {
        ...pkg,
        origin,
        enabled: overrides[packageId].enabled ?? true,
        installed_at: overrides[packageId].installed_at ?? now,
        updated_at: now,
        hash,
        source: recordedSource,
      },
      // Sem hash anterior (instalação antiga) não dá para afirmar que nada mudou.
      changed: previousHash === '' || previousHash !== hash,
    };
  }

  setSkillPackageEnabled(packageId: string, enabled: boolean): SkillPackage[] {
    const overrides = this.skillOv();
    overrides[packageId] = { ...overrides[packageId], enabled };
    this.persist();
    return this.listSkillPackages();
  }

  /**
   * Leva uma skill já instalada para outro Workspace, copiando a pasta (F19 §7.5).
   *
   * Existe porque instalar age só no Workspace ativo — o caso comum é uma capacidade
   * específica de um assunto, e perguntar "em quais ambientes?" a cada instalação
   * penalizaria o comum para atender o raro. Copiar daqui evita rebaixar o caso raro a
   * "reinstale da origem", que nem sempre é possível (pasta temporária, repo privado).
   *
   * Não sobrescreve: existindo lá, o chamador decide — é onde a divergência de versão fica
   * visível em vez de silenciosa.
   */
  copySkillPackageToWorkspace(packageId: string, targetWorkspaceId: string): void {
    this.copyPackageToWorkspace(packageId, targetWorkspaceId, 'skill');
  }
  copyToolPackageToWorkspace(packageId: string, targetWorkspaceId: string): void {
    this.copyPackageToWorkspace(packageId, targetWorkspaceId, 'tool');
  }

  private copyPackageToWorkspace(packageId: string, targetWorkspaceId: string, kind: 'skill' | 'tool'): void {
    const label = kind === 'skill' ? 'Pacote' : 'Ferramenta';
    if (targetWorkspaceId === this.activeWorkspaceId()) {
      throw new Error(`${label} já está neste workspace.`);
    }
    const target = (this.state.workspaces ?? []).find((w) => w.workspace_id === targetWorkspaceId);
    if (!target) throw new Error('Workspace de destino não encontrado.');

    const pkg =
      kind === 'skill'
        ? this.listSkillPackages().find((p) => p.skill_package_id === packageId)
        : this.listToolPackages().find((p) => p.tool_package_id === packageId);
    if (!pkg) throw new Error(`${label} não encontrado neste workspace.`);

    const destRoot =
      kind === 'skill'
        ? embeddedPiSkillsDir(targetWorkspaceId, this.dataRoot)
        : embeddedPiToolsDir(targetWorkspaceId, this.dataRoot);
    const folder = path.basename(pkg.install_path);
    const dest = path.join(destRoot, folder);
    if (fs.existsSync(dest)) {
      throw new Error(`Já existe "${folder}" no workspace "${target.name}".`);
    }
    fs.mkdirSync(destRoot, { recursive: true });
    fs.cpSync(pkg.install_path, dest, { recursive: true });

    // O estado de habilitação e a origem gravada acompanham a cópia: chegar desabilitada, ou
    // sem origem, obrigaria o usuário a reconfigurar o que ele acabou de mandar copiar.
    const bucket = kind === 'skill' ? (this.state.skillOverrides ??= {}) : (this.state.toolOverrides ??= {});
    const source = (bucket[this.activeWorkspaceId()] ?? {})[packageId];
    if (source) ((bucket[targetWorkspaceId] ??= {}) as Record<string, unknown>)[packageId] = structuredClone(source);

    this.pushAudit(
      kind === 'skill' ? 'skill.copy' : 'tool.copy',
      `"${pkg.name}" copiado para o workspace "${target.name}".`,
      'notice',
    );
    this.persist();
  }

  /**
   * Em quais Workspaces esta capacidade existe, e em que versão (F19 §7.5).
   *
   * Lê o disco de cada Workspace em vez do store, porque a instalação É o diretório: um
   * índice paralelo poderia divergir do que está lá.
   */
  listPackagePresence(packageId: string, kind: 'skill' | 'tool'): { workspace_id: string; version: string }[] {
    const out: { workspace_id: string; version: string }[] = [];
    for (const ws of this.state.workspaces ?? []) {
      const root =
        kind === 'skill'
          ? embeddedPiSkillsDir(ws.workspace_id, this.dataRoot)
          : embeddedPiToolsDir(ws.workspace_id, this.dataRoot);
      let entries: fs.Dirent[];
      try {
        entries = fs.readdirSync(root, { withFileTypes: true });
      } catch {
        continue;
      }
      for (const entry of entries) {
        if (!entry.isDirectory() || entry.name.startsWith('.')) continue;
        const dir = path.join(root, entry.name);
        const pkg =
          kind === 'skill' ? readSkillManifest(dir, entry.name) : readToolPackage(dir, entry.name);
        const id = kind === 'skill'
          ? (pkg as SkillPackage | null)?.skill_package_id
          : (pkg as ToolPackage | null)?.tool_package_id;
        if (id === packageId && pkg) out.push({ workspace_id: ws.workspace_id, version: pkg.version });
      }
    }
    return out;
  }

  removeSkillPackage(packageId: string): SkillPackage[] {
    const pkg = this.listSkillPackages().find((p) => p.skill_package_id === packageId);
    if (!pkg) throw new Error('Pacote não encontrado.');

    const target = path.resolve(pkg.install_path);
    const root = path.resolve(this.skillsDir);
    const rel = path.relative(root, target);
    const managed = rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel);
    if (!managed) throw new Error('Pacote fora do diretório gerenciado; remova manualmente.');

    fs.rmSync(target, { recursive: true, force: true });
    delete this.skillOv()[packageId];
    this.persist();
    return this.listSkillPackages();
  }

  /**
   * Skills present in the machine's global ~/.agents/skills that are NOT yet in the
   * embedded Pi's isolated dir — i.e. candidates the user may choose to import.
   */
  listImportableSkills(): ImportableSkill[] {
    const installed = new Set(
      (() => {
        try {
          return fs.readdirSync(this.skillsDir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
        } catch {
          return [];
        }
      })(),
    );
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(agentsSkillsDir(), { withFileTypes: true });
    } catch {
      return [];
    }
    return entries
      .filter((e) => e.isDirectory() && !installed.has(e.name))
      .map((e) => {
        const dir = path.join(agentsSkillsDir(), e.name);
        const manifest = readSkillManifest(dir, e.name);
        return { name: e.name, source_path: dir, description: manifest.description ?? '' };
      })
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  /** Copy a skill from the global ~/.agents/skills into the embedded Pi's isolated dir. */
  importSkill(name: string): SkillPackage[] {
    const safe = sanitizeSkillDirName(name);
    const src = path.join(agentsSkillsDir(), safe);
    if (!safe || !fs.existsSync(src) || !fs.statSync(src).isDirectory()) {
      throw new Error('Skill não encontrada em ~/.agents/skills.');
    }
    const dest = path.join(this.skillsDir, safe);
    if (fs.existsSync(dest)) throw new Error(`Já existe uma skill "${safe}" instalada.`);

    fs.cpSync(src, dest, { recursive: true });
    const pkg = readSkillManifest(dest, safe);
    const now = iso();
    const overrides = this.skillOv();
    // A pasta de origem é estável (`~/.agents/skills/<nome>`) e é onde o instalador da
    // skill grava as versões novas, então vale como origem gravada: reimportar depois é
    // um clique no botão de atualizar, sem ter que reinformar de onde veio.
    overrides[pkg.skill_package_id] = {
      enabled: true,
      origin: 'local',
      installed_at: now,
      updated_at: now,
      hash: hashPackageDir(dest),
      source: { kind: 'folder', location: src },
    };
    this.persist();
    return this.listSkillPackages();
  }
  /**
   * Nomes de pasta já ocupados no dir gerenciado de skills. Usado pela importação de
   * bundle (F9) para derivar um nome livre na resolução "duplicar".
   */
  skillDirNames(): string[] {
    try {
      return fs.readdirSync(this.skillsDir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
    } catch {
      return [];
    }
  }

  /**
   * Instala uma skill a partir de uma pasta, com nome de destino **explícito** (F9 §4).
   * Difere de `installSkillPackage` só nisso: lá o nome é derivado da origem; aqui quem
   * chama já resolveu o conflito e decidiu o nome (`overwrite` reinstala por cima,
   * `duplicate` passa um nome livre). O caminho de materialização é o mesmo.
   */
  installSkillPackageFromDir(
    srcDir: string,
    destName: string,
    options: { overwrite?: boolean; validate?: (dir: string) => void } = {},
  ): SkillPackage {
    const safe = sanitizeSkillDirName(destName);
    const dest = path.join(this.skillsDir, safe);
    if (fs.existsSync(dest)) {
      if (!options.overwrite) throw new Error(`Já existe uma skill em "${safe}".`);
      fs.rmSync(dest, { recursive: true, force: true });
    }

    try {
      materializeInstallSource({ kind: 'folder', location: srcDir }, dest);
    } catch (err) {
      fs.rmSync(dest, { recursive: true, force: true });
      throw new Error(installErrorMessage('folder', err));
    }

    try {
      options.validate?.(dest);
    } catch (err) {
      fs.rmSync(dest, { recursive: true, force: true });
      throw err;
    }

    const pkg = readSkillManifest(dest, safe);
    const overrides = this.skillOv();
    overrides[pkg.skill_package_id] = { enabled: true, origin: 'local', installed_at: iso() };
    this.persist();
    return { ...pkg, origin: 'local', enabled: true };
  }

  /* ── ferramentas (F7 — isoladas em agentDir/tools, espelhando o fluxo de skills) ── */

  listToolPackages(): ToolPackage[] {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(this.toolsDir, { withFileTypes: true });
    } catch {
      entries = [];
    }
    const overrides = this.toolOv();
    return entries
      .filter((e) => e.isDirectory())
      .map((e) => {
        const pkg = readToolPackage(path.join(this.toolsDir, e.name), e.name);
        const ov = overrides[pkg.tool_package_id];
        if (!ov) return pkg;
        return {
          ...pkg,
          enabled: pkg.enabled && (ov.enabled ?? true),
          origin: ov.origin ?? pkg.origin,
          installed_at: ov.installed_at ?? pkg.installed_at,
          hash: ov.hash ?? pkg.hash,
        };
      })
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  /**
   * Instala uma ferramenta por pasta, Git ou npm (F7 Fase 3 — feature-f7 §7).
   * `validate` roda no staging, antes do rename atômico — ver `installSkillPackage`.
   */
  installToolPackage(source: SkillInstallSource, validate?: (dir: string) => void): ToolPackage {
    const location = source.location.trim();
    if (!location) throw new Error('Informe a origem do pacote.');

    const destName = sanitizeSkillDirName(skillDirNameFor(source));
    const dest = path.join(this.toolsDir, destName);
    if (fs.existsSync(dest)) {
      throw new Error(`Já existe uma ferramenta instalada em "${destName}". Remova-a antes de reinstalar.`);
    }

    // Materializa em staging DENTRO do dir gerenciado (mesmo filesystem → rename atômico)
    // e valida o manifesto ANTES de mover: pacote quebrado nunca vira instalação.
    fs.mkdirSync(this.toolsDir, { recursive: true });
    const staging = fs.mkdtempSync(path.join(this.toolsDir, '.staging-'));
    try {
      materializeInstallSource(source, staging);
      let manifestJson: string;
      try {
        manifestJson = fs.readFileSync(path.join(staging, 'tool.json'), 'utf8');
      } catch {
        throw new Error('O pacote não contém um tool.json (manifesto obrigatório de ferramenta).');
      }
      parseToolManifest(manifestJson);
      validate?.(staging);
      fs.renameSync(staging, dest);
    } catch (err) {
      fs.rmSync(staging, { recursive: true, force: true });
      // Rejeição da validação (F8) já vem com mensagem própria e acionável; só as falhas
      // de materialização ganham o prefixo genérico de origem.
      throw err instanceof PackageRejected ? err : new Error(installErrorMessage(source.kind, err));
    }

    const origin: ToolPackage['origin'] =
      source.kind === 'folder' ? 'local' : source.kind === 'git' ? 'repository' : 'manual';
    const hash = hashPackageDir(dest);
    const pkg = readToolPackage(dest, destName);
    const overrides = this.toolOv();
    overrides[pkg.tool_package_id] = { enabled: true, origin, installed_at: iso(), hash };
    this.persist();
    return { ...pkg, origin, enabled: true, hash };
  }

  setToolPackageEnabled(toolId: string, enabled: boolean): ToolPackage[] {
    const overrides = this.toolOv();
    overrides[toolId] = { ...overrides[toolId], enabled };
    this.persist();
    return this.listToolPackages();
  }

  removeToolPackage(toolId: string): ToolPackage[] {
    const pkg = this.listToolPackages().find((p) => p.tool_package_id === toolId);
    if (!pkg) throw new Error('Ferramenta não encontrada.');

    const target = path.resolve(pkg.install_path);
    const root = path.resolve(this.toolsDir);
    const rel = path.relative(root, target);
    const managed = rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel);
    if (!managed) throw new Error('Ferramenta fora do diretório gerenciado; remova manualmente.');

    fs.rmSync(target, { recursive: true, force: true });
    delete this.toolOv()[toolId];
    this.persist();
    return this.listToolPackages();
  }

  /** Nomes de pasta já ocupados no dir gerenciado de ferramentas (ver `skillDirNames`). */
  toolDirNames(): string[] {
    try {
      return fs.readdirSync(this.toolsDir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
    } catch {
      return [];
    }
  }

  /**
   * Instala uma ferramenta a partir de uma pasta, com nome de destino explícito (F9 §4).
   * Mantém a garantia da F7: o `tool.json` é validado em staging **antes** de virar
   * instalação, então um pacote quebrado dentro de um bundle não deixa resto no dir
   * gerenciado — e, com `overwrite`, a instalação existente só cai depois que a nova
   * passou na validação.
   */
  installToolPackageFromDir(
    srcDir: string,
    destName: string,
    options: { overwrite?: boolean; validate?: (dir: string) => void } = {},
  ): ToolPackage {
    const safe = sanitizeSkillDirName(destName);
    const dest = path.join(this.toolsDir, safe);
    if (fs.existsSync(dest) && !options.overwrite) {
      throw new Error(`Já existe uma ferramenta em "${safe}".`);
    }

    fs.mkdirSync(this.toolsDir, { recursive: true });
    const staging = fs.mkdtempSync(path.join(this.toolsDir, '.staging-'));
    try {
      materializeInstallSource({ kind: 'folder', location: srcDir }, staging);
      let manifestJson: string;
      try {
        manifestJson = fs.readFileSync(path.join(staging, 'tool.json'), 'utf8');
      } catch {
        throw new Error('O pacote não contém um tool.json (manifesto obrigatório de ferramenta).');
      }
      parseToolManifest(manifestJson);
      options.validate?.(staging);
      fs.rmSync(dest, { recursive: true, force: true });
      fs.renameSync(staging, dest);
    } catch (err) {
      fs.rmSync(staging, { recursive: true, force: true });
      throw err instanceof PackageRejected ? err : new Error(installErrorMessage('folder', err));
    }

    const hash = hashPackageDir(dest);
    const pkg = readToolPackage(dest, safe);
    const overrides = this.toolOv();
    overrides[pkg.tool_package_id] = { enabled: true, origin: 'local', installed_at: iso(), hash };
    this.persist();
    return { ...pkg, origin: 'local', enabled: true, hash };
  }

  /** Valores de configuração não-secretos gravados para a ferramenta (sem defaults). */
  getToolConfigValues(toolId: string): Record<string, string | number | boolean> {
    return { ...(this.toolOv()[toolId]?.config ?? {}) };
  }

  /** Grava valores de configuração não-secretos (merge por campo; segredos ficam no main). */
  setToolConfigValues(toolId: string, values: Record<string, string | number | boolean>): void {
    const overrides = this.toolOv();
    overrides[toolId] = { ...overrides[toolId], config: { ...overrides[toolId]?.config, ...values } };
    this.persist();
  }

  /**
   * Ferramentas visíveis para um turno da sessão: habilitadas globalmente E na thread
   * (`session.enabled_tool_ids`, semeado do projeto/persona na criação). Entradas com
   * `kind: 'http'` (reservado) ficam fora do registro do shim.
   *
   * `secretsSetFor` (injetado pelo main, que é quem guarda o cofre) informa quais campos
   * secret têm valor; ferramenta com config `required` faltante fica FORA do turno — a UI
   * mostra "requer configuração" e o registro nunca oferece ao modelo uma tool quebrada.
   */
  resolveSessionTools(
    session: Session,
    systemEntries: ToolRegistryEntry[] = [],
    secretsSetFor: (toolId: string, fields: string[]) => Record<string, boolean> = () => ({}),
    managedEnvironmentFor: (manifest: ToolManifest) => Record<string, string> | null = () => ({}),
  ): ToolRegistryEntry[] {
    const userTools = this.listToolPackages()
      .filter((pkg) => pkg.enabled && session.enabled_tool_ids.includes(pkg.tool_package_id))
      // Pacote só-applet (F13) não tem face tool: fica fora do registro do shim.
      .filter((pkg) => pkg.manifest.execution?.kind === 'subprocess')
      .map((pkg) => {
        const schema = pkg.manifest.config;
        const secretKeys = Object.keys(schema).filter((f) => schema[f]!.secret);
        const config = effectiveToolConfig(schema, this.getToolConfigValues(pkg.tool_package_id));
        const missing = missingToolConfig(schema, config, secretsSetFor(pkg.tool_package_id, secretKeys));
        if (missing.length > 0) return null;
        const environment = managedEnvironmentFor(pkg.manifest);
        if (environment === null) return null;
        return {
          tool_package_id: pkg.tool_package_id,
          name: pkg.manifest.name,
          title: pkg.manifest.title,
          description: pkg.manifest.description,
          parameters: pkg.manifest.parameters,
          execution: pkg.manifest.execution!,
          permissions: pkg.manifest.permissions,
          tool_dir: pkg.install_path,
          config,
          secret_config_keys: secretKeys,
          ...(Object.keys(environment).length > 0 ? { environment } : {}),
        };
      })
      .filter((entry): entry is NonNullable<typeof entry> => entry !== null);
    // F4 — ferramentas do sistema (não são pacotes em disco): o chamador decide quais entram
    // (habilitadas pela persona ou auto-incluídas quando o projeto tem fontes de dados).
    return [...userTools, ...systemEntries];
  }

  /* ── rotinas em batch (F6) ──────────────────────────────────────────────────── */
  listRoutines(): Routine[] {
    return structuredClone((this.state.routines ?? []).filter((r) => this.projectInActiveWorkspace(r.project_id))).sort(
      (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at),
    );
  }
  getRoutine(id: string): Routine | undefined {
    return (this.state.routines ?? []).find((r) => r.routine_id === id && this.projectInActiveWorkspace(r.project_id));
  }
  saveRoutine(input: SaveRoutineInput, inferenceRoute: Routine['inference_route']): Routine {
    if (!input.name.trim()) throw new Error('Informe um nome para a rotina.');
    const list = (this.state.routines ??= []);
    const existing = input.routine_id ? list.find((r) => r.routine_id === input.routine_id) : undefined;
    // Rota travada na criação (spec §5.2): edição preserva a rota gravada, a menos que o
    // patch a troque explicitamente — ato auditado pelo chamador.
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
    else list.unshift(routine);
    this.persist();
    return structuredClone(routine);
  }
  deleteRoutine(id: string): void {
    this.state.routines = (this.state.routines ?? []).filter((r) => r.routine_id !== id);
    this.persist();
  }
  touchRoutineRun(id: string): void {
    const r = (this.state.routines ?? []).find((x) => x.routine_id === id);
    if (r) r.last_run_at = iso();
    this.persist();
  }

  listBatchRuns(): BatchRun[] {
    return structuredClone((this.state.batchRuns ?? []).filter((r) => this.projectInActiveWorkspace(r.project_id))).sort(
      (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
    );
  }
  getBatchRun(runId: string): BatchRun | null {
    return structuredClone(
      (this.state.batchRuns ?? []).find((r) => r.run_id === runId && this.projectInActiveWorkspace(r.project_id)) ?? null,
    );
  }
  createBatchRun(run: BatchRun, items: BatchRunItem[]): BatchRun {
    (this.state.batchRuns ??= []).unshift(run);
    (this.state.batchRunItems ??= {})[run.run_id] = items;
    this.persist();
    return structuredClone(run);
  }
  updateBatchRun(runId: string, patch: Partial<BatchRun>): BatchRun {
    const run = (this.state.batchRuns ?? []).find((r) => r.run_id === runId);
    if (!run) throw new Error('Execução não encontrada.');
    Object.assign(run, patch);
    this.persist();
    return structuredClone(run);
  }
  listBatchRunItems(runId: string): BatchRunItem[] {
    return structuredClone(this.state.batchRunItems?.[runId] ?? []);
  }
  updateBatchRunItem(runId: string, itemId: string, patch: Partial<BatchRunItem>): void {
    const item = (this.state.batchRunItems?.[runId] ?? []).find((i) => i.item_id === itemId);
    if (!item) throw new Error('Item da execução não encontrado.');
    Object.assign(item, patch);
    this.persist();
  }
  /** Arquivos já processados com sucesso por runs anteriores da rotina (idempotência). */
  succeededItemRefs(routineId: string): Set<string> {
    const refs = new Set<string>();
    for (const run of this.state.batchRuns ?? []) {
      if (run.routine_id !== routineId) continue;
      for (const item of this.state.batchRunItems?.[run.run_id] ?? []) {
        if (item.status === 'succeeded') refs.add(item.input_ref);
      }
    }
    return refs;
  }

  /**
   * `scope.project_id` filtra a trilha de um caso — inclusive os eventos que só carregam
   * `session_id`, resolvidos pela sessão correspondente, porque quem audita um projeto quer
   * o que aconteceu nas conversas dele. Sem filtro, devolve tudo (comportamento anterior).
   */
  listAuditEvents(scope?: { project_id?: string }): AuditEvent[] {
    // O log é fisicamente global e append-only (§17 da arquitetura); o Workspace filtra a
    // LEITURA. Eventos de máquina (`workspace_id: null`) aparecem em todos.
    const all = structuredClone(this.state.audit.filter((e) => this.inActiveWorkspace(e.workspace_id))).sort(
      (a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp),
    );
    const projectId = scope?.project_id;
    if (!projectId) return all;
    const sessionIds = new Set(
      this.state.sessions.filter((s) => s.project_id === projectId).map((s) => s.session_id),
    );
    return all.filter((e) => e.project_id === projectId || (e.session_id !== null && sessionIds.has(e.session_id)));
  }
  pushAudit(
    kind: string,
    summary: string,
    severity: AuditEvent['severity'] = 'info',
    scope: AuditScope = {},
  ): void {
    // Um evento com session_id mas sem project_id é comum e legítimo (a sessão pode ser
    // avulsa); quando a sessão tem projeto, herda-o, para o filtro não depender da ordem
    // em que o chamador soube das duas coisas.
    const sessionId = scope.session_id ?? null;
    const session = sessionId ? this.state.sessions.find((s) => s.session_id === sessionId) : undefined;
    const projectId = scope.project_id ?? session?.project_id ?? null;
    /**
     * Workspace do evento (F19). Resolvido a partir da sessão, senão do projeto; `null` só
     * quando o evento não pertence a nenhum dos dois — registro de nodo, inventário de
     * modelos, atualização do runtime. Mesma leitura que `project_id: null` já tinha.
     */
    const workspaceId =
      session?.workspace_id ??
      (projectId
        ? (this.state.projects.find((p) => p.project_id === projectId)?.workspace_id ?? null)
        : null);
    this.state.audit.unshift({
      event_id: uid('aud'),
      kind,
      summary,
      severity,
      timestamp: iso(),
      project_id: projectId,
      session_id: sessionId,
      workspace_id: workspaceId,
    });
    if (this.state.audit.length > 500) this.state.audit.length = 500;
    this.persist();
  }
}

/**
 * Renomeia uma chave preservando o valor, quando o registro ainda está no nome antigo.
 * Só age se o nome novo ainda não existir — reexecutar é inofensivo.
 */
function renameKey(record: Record<string, unknown>, from: string, to: string): void {
  if (record[to] === undefined && record[from] !== undefined) {
    record[to] = record[from];
  }
  delete record[from];
}

function normalizePersisted(state: Persisted, fromVersion: number): Persisted {
  /**
   * `workspace_id` → `sandbox_id` (docs/workspaces-and-packs.md §1.1). O campo antigo era o
   * sandbox de arquivos do projeto, 1:1 com ele; o nome foi liberado para o Workspace, que
   * AGRUPA projetos. O VALOR é preservado: ele é opaco e nada o exibe, então renomear a
   * chave basta — os ids `ws_*` de instalações antigas convivem com os `sb_*` novos.
   *
   * SÓ RODA NA VERSÃO 1, e o gate é o ponto mais delicado do arquivo. A partir da versão 2
   * `workspace_id` existe de novo, com o significado NOVO; renomear de novo o devoraria —
   * o ambiente cairia dentro de `sandbox_id` e o registro voltaria ao `Default` a cada
   * reabertura do app. Rodar isto incondicionalmente é um bug silencioso de perda de dado,
   * e foi assim que ele apareceu em teste antes de chegar ao usuário.
   */
  if (fromVersion < 2) {
    for (const project of state.projects) {
      renameKey(project as unknown as Record<string, unknown>, 'workspace_id', 'sandbox_id');
      // `read_policy: 'workspace'` significava "pode ler a pasta do projeto" (§1.1).
      if ((project.read_policy as string) === 'workspace') project.read_policy = 'project';
    }
    for (const session of state.sessions) {
      renameKey(session as unknown as Record<string, unknown>, 'workspace_id', 'sandbox_id');
    }
  }

  /**
   * Migração de Workspaces (F19 §5). Roda DEPOIS do rename acima, e a ordem é o ponto: sem
   * ele, o `workspace_id` legado — que era o sandbox do projeto, 1:1 com ele — seria lido
   * aqui como se fosse o ambiente, e cada projeto acabaria num Workspace só seu.
   *
   * Semanticamente neutra: tudo que existia vai para o `Default`, e o usuário reencontra
   * exatamente o que tinha (critérios do §12.1). Idempotente — só age no que está ausente.
   */
  state.workspaces ??= [];
  for (const project of state.projects) {
    project.workspace_id ??= WORKSPACE_DEFAULT_ID;
  }
  for (const session of state.sessions) {
    // Inclusive as avulsas (`project_id: null`), que antes eram globais por definição.
    session.workspace_id ??= WORKSPACE_DEFAULT_ID;
  }
  for (const template of state.promptTemplates ?? []) {
    template.workspace_id ??= WORKSPACE_DEFAULT_ID;
  }
  for (const persona of state.personas ?? []) {
    // As de sistema valem em todos os Workspaces; as do usuário vão para o Default. Note o
    // `undefined` explícito: `null` é valor legítimo aqui, então `??=` sozinho não serve
    // para distinguir "ainda não migrada" de "vale em todos".
    if (persona.workspace_id === undefined) {
      persona.workspace_id = persona.origin === 'system' ? null : WORKSPACE_DEFAULT_ID;
    }
  }
  const projectWorkspace = new Map(state.projects.map((p) => [p.project_id, p.workspace_id]));
  const sessionWorkspace = new Map(state.sessions.map((x) => [x.session_id, x.workspace_id]));
  for (const event of state.audit) {
    if (event.workspace_id !== undefined) continue;
    // Evento de máquina (sem projeto e sem sessão) permanece fora de qualquer Workspace.
    const viaSession = event.session_id ? sessionWorkspace.get(event.session_id) : undefined;
    const viaProject = event.project_id ? projectWorkspace.get(event.project_id) : undefined;
    event.workspace_id = viaSession ?? viaProject ?? null;
  }

  /**
   * 2 → 3: overrides planos (`[package_id]`) viram aninhados (`[workspace_id][package_id]`).
   * Tudo o que existia pertencia ao ambiente único de antes, logo vai para o `Default`.
   *
   * A detecção é pelo NÚMERO DE VERSÃO, não pelo formato: um `SkillOverride` e um mapa de
   * overrides são ambos objetos, e adivinhar qual é qual erraria em algum caso de borda.
   */
  if (fromVersion < 3) {
    const nest = <T,>(flat: Record<string, T> | undefined): Record<string, Record<string, T>> =>
      flat && Object.keys(flat).length > 0 ? { [WORKSPACE_DEFAULT_ID]: flat } : {};
    state.skillOverrides = nest(state.skillOverrides as unknown as Record<string, SkillOverride> | undefined);
    state.toolOverrides = nest(state.toolOverrides as unknown as Record<string, ToolOverride> | undefined);
  }

  state.version = 3;

  // Rota/modo `openshift_ai*` gravados antes da remoção da rota fixa do OpenShift AI. As duas
  // funções normalizam para o equivalente institucional atual, preservando a custódia.
  for (const project of state.projects) {
    project.default_inference_policy = normalizeInferenceMode(project.default_inference_policy);
  }
  for (const session of state.sessions) {
    session.inference_policy = normalizeInferenceMode(session.inference_policy);
    session.inference_path = normalizeInferencePath(session.inference_path);
    if ((session.provider as string) === 'openshift_ai') session.provider = 'pleiades_server';
  }
  for (const routine of state.routines ?? []) {
    routine.inference_route = normalizeInferenceMode(routine.inference_route);
  }

  for (const project of state.projects) {
    if (project.secrecy_profile === 'pi_subscriptions_allowed') {
      project.default_provider = 'pi_authenticated_provider';
      project.default_inference_policy = 'pi_authenticated_providers_allowed';
      if (!project.default_model) project.default_model = DEFAULT_PI_MODEL;
    }
    // Projetos persistidos antes do suporte a arquivamento não têm este campo.
    if (project.archived === undefined) project.archived = false;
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
    // Sessões gravadas antes da F5 não têm os campos de vínculo de continuação.
    session.continued_from_session_id ??= null;
    session.continued_to_session_id ??= null;
  }

  // F6 — o app fechou no meio de um batch: o run volta como 'paused' (retomável), e
  // itens que ficaram 'running' voltam a 'pending' para reexecução limpa.
  for (const run of state.batchRuns ?? []) {
    if (run.status === 'running') run.status = 'paused';
    for (const item of state.batchRunItems?.[run.run_id] ?? []) {
      if (item.status === 'running') item.status = 'pending';
    }
  }

  // F17 Fase 0 — eventos gravados antes do escopo de auditoria. Ficam com `null` nos dois
  // campos: o escopo real não é recuperável a posteriori (o `summary` é texto livre), e
  // inventá-lo por heurística contaminaria a trilha. Efeito prático: a auditoria anterior a
  // esta versão não aparece no filtro por projeto — o que é honesto, e não uma perda.
  for (const event of state.audit) {
    event.project_id ??= null;
    event.session_id ??= null;
  }
  return state;
}

/**
 * Uma pasta é uma skill instalável quando traz o manifesto que `readSkillManifest` lê:
 * SKILL.md (modelo Pi/agents) ou, no legado, package.json. Sem isso a "atualização"
 * colocaria no lugar uma pasta que a listagem mostraria como versão 0.0.0 sem descrição.
 */
function hasSkillManifest(dir: string): boolean {
  return fs.existsSync(path.join(dir, 'SKILL.md')) || fs.existsSync(path.join(dir, 'package.json'));
}

function readSkillManifest(dir: string, name: string): SkillPackage {
  let version = '0.0.0';
  let declared: string[] = [];
  let description: string | undefined;
  let skillName = name;

  // Markdown skills (Pi/agents model): a SKILL.md with YAML frontmatter.
  const front = readSkillFrontmatter(path.join(dir, 'SKILL.md'));
  if (front) {
    if (front.name) skillName = front.name;
    description = front.description;
    version = front.version ?? version;
  } else {
    // Legacy: a package.json manifest.
    try {
      const pkg = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8')) as {
        version?: string;
        description?: string;
        pleiades?: { permissions?: string[]; kind?: string };
      };
      version = pkg.version ?? version;
      description = pkg.description;
      declared = pkg.pleiades?.permissions ?? [];
    } catch {
      /* no manifest */
    }
  }

  return {
    skill_package_id: `sk_${name}`,
    name: skillName,
    description,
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

/**
 * Lê um pacote de ferramenta instalado. Manifesto ausente/inválido não crasha: o pacote
 * aparece desabilitado com o erro na descrição, para a UI mostrar o porquê (RF-020).
 */
function readToolPackage(dir: string, dirName: string): ToolPackage {
  let manifest: ToolManifest | null = null;
  let error: string | null = null;
  try {
    manifest = parseToolManifest(fs.readFileSync(path.join(dir, 'tool.json'), 'utf8'));
  } catch (err) {
    error = (err as Error).message;
  }

  const fallbackName = dirName.toLowerCase().replace(/[^a-z0-9_]/g, '_').replace(/^_+|_+$/g, '') || 'ferramenta';
  const effective: ToolManifest = manifest ?? {
    name: fallbackName,
    title: dirName,
    description: error ?? 'tool.json ausente',
    version: '0.0.0',
    parameters: { type: 'object' },
    execution: { kind: 'subprocess', command: ['false'], timeout_seconds: 1, output: 'text', path_arguments: [] },
    permissions: { filesystem: 'none', network: false, runs_external_binary: false },
    requirements: { binaries: [], python_packages: [] },
    config: {},
  };

  return {
    tool_package_id: `tool_${dirName}`,
    name: effective.name,
    title: effective.title,
    description: error ? `tool.json inválido: ${error}` : effective.description,
    version: effective.version,
    manifest: effective,
    origin: 'unknown',
    install_path: dir,
    enabled: manifest !== null,
    hash: '',
    signature_status: 'unsigned',
    installed_at: iso(),
    updated_at: iso(),
  };
}

/** Minimal YAML frontmatter reader for SKILL.md (name/description/version only). */
function readSkillFrontmatter(file: string): { name?: string; description?: string; version?: string } | undefined {
  let text: string;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch {
    return undefined;
  }
  const match = /^---\r?\n([\s\S]*?)\r?\n---/.exec(text);
  if (!match?.[1]) return undefined;
  const out: { name?: string; description?: string; version?: string } = {};
  for (const line of match[1].split(/\r?\n/)) {
    const kv = /^(name|description|version):\s*(.*)$/.exec(line);
    if (!kv?.[2]) continue;
    let value = kv[2].trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    out[kv[1] as 'name' | 'description' | 'version'] = value;
  }
  return out;
}

export interface GitLocation {
  /** URL clonável. */
  url: string;
  /** Pasta dentro do repositório que É o pacote, ou null para o repositório inteiro. */
  subpath: string | null;
  /** Branch/tag a clonar, quando a origem disser qual; null usa o branch padrão. */
  ref: string | null;
}

/** Normaliza a subpasta e recusa o que sairia do clone. */
function normalizeSubpath(raw: string): string | null {
  const cleaned = raw.trim().replace(/^[/\\]+|[/\\]+$/g, '');
  if (!cleaned) return null;
  if (path.isAbsolute(cleaned) || /(^|[/\\])\.\.([/\\]|$)/.test(cleaned)) {
    throw new Error('A subpasta precisa ser um caminho relativo dentro do repositório.');
  }
  return cleaned.replace(/\\/g, '/');
}

/**
 * URL de navegação do GitHub/GitLab — `…/org/repo/tree/<ref>/<pasta>` (GitLab intercala
 * `/-/`). É o que se copia da barra de endereços ao olhar a pasta da skill, então aceitar
 * isso evita o erro mais provável: colar a URL da página e o git tentar cloná-la inteira.
 *
 * Ref com barra (`feature/x`) é ambíguo com o caminho e não dá para desfazer sem consultar
 * o servidor: o primeiro segmento vale como ref. Nesses casos use a forma `url#subpasta`.
 */
function parseWebTreeUrl(location: string): GitLocation | null {
  const withoutQuery = location.split('?')[0] ?? location;
  const m = /^(https?:\/\/[^/]+\/[^/]+\/[^/]+?)(?:\.git)?\/(?:-\/)?(tree|blob)\/([^/]+)(?:\/(.*))?$/.exec(
    withoutQuery,
  );
  const base = m?.[1];
  const ref = m?.[3];
  if (!base || !ref) return null;

  if (m?.[2] === 'blob') {
    throw new Error('Essa URL aponta para um arquivo. Informe a pasta da skill (…/tree/<branch>/<pasta>).');
  }
  const rest = m?.[4];
  return { url: `${base}.git`, subpath: rest ? normalizeSubpath(rest) : null, ref: decodeURIComponent(ref) };
}

/**
 * Origem Git em duas formas:
 * — `https://host/org/repo.git#.pi/skills/impeccable` (explícita);
 * — `https://github.com/org/repo/tree/main/skills/x` (a URL da pasta no navegador).
 *
 * Sem subpasta, o pacote é o repositório inteiro (comportamento original). A subpasta é
 * resolvida DENTRO do clone: caminho absoluto ou com `..` é recusado aqui, antes de virar
 * um `cpSync` que leria fora do diretório clonado.
 */
export function parseGitLocation(location: string): GitLocation {
  const trimmed = location.trim();
  const hash = trimmed.indexOf('#');
  if (hash >= 0) {
    const url = trimmed.slice(0, hash).trim();
    if (!url) throw new Error('Informe a URL do repositório antes de "#".');
    // A forma explícita vence: quem escreveu `#` já disse o que quer.
    return { url, subpath: normalizeSubpath(trimmed.slice(hash + 1)), ref: null };
  }
  return parseWebTreeUrl(trimmed) ?? { url: trimmed, subpath: null, ref: null };
}

/**
 * Materializa a origem (pasta local, clone Git raso ou tarball npm) dentro de `dest`,
 * que deve existir vazio ou não existir. Compartilhada por skills e ferramentas.
 *
 * Devolve o `commit` materializado quando a origem é Git (F18 §5): é o que permite
 * verificar novidade depois com um `git ls-remote`, sem clonar de novo. Origem de pasta
 * ou npm devolve `{}` — lá a verificação é hash local e consulta ao registro.
 */
function materializeInstallSource(source: SkillInstallSource, dest: string): { commit?: string } {
  const location = source.location.trim();
  if (source.kind === 'folder') {
    const src = location.startsWith('~') ? path.join(os.homedir(), location.slice(1)) : location;
    let stat: fs.Stats;
    try {
      stat = fs.statSync(src);
    } catch {
      throw new Error(`Pasta não encontrada: ${src}`);
    }
    if (!stat.isDirectory()) throw new Error('A origem precisa ser uma pasta.');
    fs.cpSync(src, dest, { recursive: true });
    return {};
  } else if (source.kind === 'git') {
    const { url, subpath, ref } = parseGitLocation(location);
    // `--branch` aceita branch ou tag; sem ref, vale o branch padrão do repositório.
    const cloneArgs = ['clone', '--depth', '1', ...(ref ? ['--branch', ref] : [])];
    if (!subpath) {
      execFileSync('git', [...cloneArgs, url, dest], {
        stdio: 'pipe',
        timeout: 120_000,
      });
      const commit = headCommit(dest);
      fs.rmSync(path.join(dest, '.git'), { recursive: true, force: true });
      return { commit };
    }
    // Repo que hospeda várias skills (`.pi/skills/<nome>`, `skills/<nome>`): clona fora do
    // dir gerenciado e promove só a subpasta — instalar o repo inteiro deixaria o SKILL.md
    // enterrado, e a listagem cairia no package.json da raiz (que é de outro artefato).
    const clone = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-clone-'));
    try {
      execFileSync('git', [...cloneArgs, url, clone], {
        stdio: 'pipe',
        timeout: 120_000,
      });
      const commit = headCommit(clone);
      const src = path.join(clone, subpath);
      let stat: fs.Stats;
      try {
        stat = fs.statSync(src);
      } catch {
        throw new Error(`A subpasta "${subpath}" não existe no repositório.`);
      }
      if (!stat.isDirectory()) throw new Error(`"${subpath}" não é uma pasta no repositório.`);
      fs.cpSync(src, dest, { recursive: true });
      fs.rmSync(path.join(dest, '.git'), { recursive: true, force: true });
      return { commit };
    } finally {
      fs.rmSync(clone, { recursive: true, force: true });
    }
  } else {
    // npm: pack the package into a tarball, then extract its contents into dest.
    fs.mkdirSync(dest, { recursive: true });
    const out = execFileSync('npm', ['pack', location, '--pack-destination', dest], {
      cwd: dest,
      stdio: 'pipe',
      timeout: 180_000,
    })
      .toString()
      .trim();
    const tarball = out.split(/\r?\n/).pop()?.trim();
    if (!tarball) throw new Error('npm pack não produziu um pacote.');
    const tarPath = path.join(dest, tarball);
    execFileSync('tar', ['-xzf', tarPath, '-C', dest, '--strip-components', '1'], {
      stdio: 'pipe',
      timeout: 60_000,
    });
    fs.rmSync(tarPath, { force: true });
    return {};
  }
}

/**
 * SHA do HEAD de um clone recém-feito. Falha (git ausente, repo raso estranho) devolve
 * `undefined` em vez de lançar: perder a marca de commit degrada a *verificação* futura,
 * e derrubar por isso uma instalação que já deu certo seria desproporcional.
 */
function headCommit(repoDir: string): string | undefined {
  try {
    const out = execFileSync('git', ['rev-parse', 'HEAD'], {
      cwd: repoDir,
      stdio: 'pipe',
      timeout: 15_000,
    })
      .toString()
      .trim();
    return /^[0-9a-f]{40}$/i.test(out) ? out : undefined;
  } catch {
    return undefined;
  }
}

/**
 * SHA-256 determinístico do conteúdo de um pacote instalado (F7 Fase 3): caminhos
 * relativos ordenados + bytes de cada arquivo regular. Symlinks e diretórios vazios
 * entram só pelo caminho; falha de leitura entra como marcador (nunca lança).
 */
export function hashPackageDir(dir: string): string {
  const hash = createHash('sha256');
  const walk = (rel: string): string[] => {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(path.join(dir, rel), { withFileTypes: true });
    } catch {
      return [];
    }
    const files: string[] = [];
    for (const e of entries) {
      const childRel = rel ? `${rel}/${e.name}` : e.name;
      if (e.isDirectory()) files.push(...walk(childRel));
      else files.push(childRel);
    }
    return files;
  };
  for (const rel of walk('').sort()) {
    hash.update(rel);
    hash.update('\0');
    try {
      hash.update(fs.readFileSync(path.join(dir, rel)));
    } catch {
      hash.update('<unreadable>');
    }
    hash.update('\0');
  }
  return hash.digest('hex');
}

/** Derive the install directory name from the source location. */
function skillDirNameFor(source: SkillInstallSource): string {
  const loc = source.location.trim();
  if (source.kind === 'folder') return path.basename(loc.replace(/[/\\]+$/, ''));
  if (source.kind === 'git') {
    // Com subpasta, o nome do pacote é o da subpasta (`…/impeccable.git#.pi/skills/craft`
    // instala "craft", não "impeccable"): é o diretório que vira a skill.
    const { url, subpath } = parseGitLocation(loc);
    const from = subpath ?? url;
    const last = from.replace(/[/\\]+$/, '').split(/[/\\]/).pop() ?? 'skill';
    return last.replace(/\.git$/i, '');
  }
  // npm spec: drop a trailing @version (but keep a leading scope's @).
  const noVersion = loc.replace(/(?!^)@[^/@]+$/, '');
  return noVersion.replace(/^@/, '').replace(/\//g, '-');
}

export function sanitizeSkillDirName(name: string): string {
  const cleaned = name.replace(/[^a-zA-Z0-9._-]/g, '-').replace(/^[-.]+|[-.]+$/g, '');
  if (!cleaned) throw new Error('Não foi possível derivar um nome de pasta para o pacote.');
  return cleaned;
}

function installErrorMessage(kind: SkillInstallSource['kind'], err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  const stderr = (err as { stderr?: Buffer | string })?.stderr;
  const detail = stderr ? String(stderr).trim() : '';
  const base =
    kind === 'git'
      ? 'Falha ao clonar o repositório'
      : kind === 'npm'
        ? 'Falha ao instalar o pacote npm'
        : 'Falha ao copiar a pasta';
  return `${base}: ${detail || raw}`;
}
