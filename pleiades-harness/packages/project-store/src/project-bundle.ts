/**
 * Pacote de projeto — montagem, leitura e importação (F17 Fase 1).
 * Spec: `pleiades-harness/docs/feature-f17-exportacao-importacao-de-projeto.md` §5 a §9.
 *
 * Irmão do `resource-bundle.ts` (F9), de propósito: mesmo manifesto versionado, mesmo zip,
 * mesmo vocabulário de conflito. O que muda é a unidade — lá é o recurso, aqui é o caso.
 *
 * Layout (idêntico em pasta e dentro do zip):
 *
 *   project-bundle.json    ProjectBundleManifest
 *   project.json           Project, SEM root_path
 *   instructions.md        conteúdo do .AGENTS.md do projeto (só se houver)
 *   sessions/<id>.json     { session, messages }
 *   audit.jsonl            eventos do projeto, um por linha, em ordem cronológica
 *   data-sources.json      DataSource[]
 *   knowledge.json         KnowledgeBundle[] sem root_path absoluto
 *   routines.json          { routines, runs }
 *   pasted-images/         imagens coladas citadas pelas mensagens
 *   resources/             bundle F9 completo e válido por si só
 *   workspace/             SOMENTE modo 'full'
 *
 * O módulo cuida do **artefato** e da montagem do estado; quem chama continua responsável
 * pelos gates (instalação de skill/ferramenta passa pelo caminho da F7, como na F9).
 */
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import {
  ChatMessage,
  DataSource,
  KnowledgeBundle,
  PROJECT_BUNDLE_FORMAT,
  Project,
  ProjectBundleManifest,
  Routine,
  Session,
  AuditEvent,
  BatchRun,
  BatchRunItem,
  sessionContentHash,
  type ProjectBundleContents,
  type ProjectBundleExportResult,
  type ProjectBundleConflictResolution,
  type ProjectBundleMode,
  type ProjectBundleSessionConflict,
  type ResourceBundleManifest,
} from '@pleiades/contracts';
import type { PortableKnowledgeBundle, PortableProject, ProjectSubgraph } from './project-subgraph';
import { buildZip, extractZip, readZip, zipEntriesFromDir, type ZipEntry } from './zip';
import { isZipPath, writeResourceBundle, type BundleExportInput } from './resource-bundle';

export const PROJECT_BUNDLE_MANIFEST_FILE = 'project-bundle.json';
export const PROJECT_BUNDLE_PROJECT_FILE = 'project.json';
export const PROJECT_BUNDLE_INSTRUCTIONS_FILE = 'instructions.md';
export const PROJECT_BUNDLE_SESSIONS_DIR = 'sessions';
export const PROJECT_BUNDLE_AUDIT_FILE = 'audit.jsonl';
export const PROJECT_BUNDLE_DATA_SOURCES_FILE = 'data-sources.json';
export const PROJECT_BUNDLE_KNOWLEDGE_FILE = 'knowledge.json';
export const PROJECT_BUNDLE_ROUTINES_FILE = 'routines.json';
export const PROJECT_BUNDLE_PASTED_IMAGES_DIR = 'pasted-images';
export const PROJECT_BUNDLE_RESOURCES_DIR = 'resources';
export const PROJECT_BUNDLE_WORKSPACE_DIR = 'workspace';

/**
 * Pastas que nunca entram no modo `full`: derivável, gigante, ou já viajando por outro
 * caminho. O `.git` é decisão do usuário (§8.6) e por isso não está aqui.
 */
export const WORKSPACE_EXCLUDED_DIRS = new Set([
  'node_modules',
  '.venv',
  'venv',
  '__pycache__',
  'dist',
  'build',
  '.pleiades', // imagens coladas já vão pelo modo metadata; o resto é estado local
]);

export interface ProjectBundleExportInput {
  subgraph: ProjectSubgraph;
  mode: ProjectBundleMode;
  /** Conteúdo do `.AGENTS.md` do projeto. Vazio = não há instruções, e o arquivo é omitido. */
  instructions: string;
  /**
   * Recursos globais referenciados, já resolvidos por quem chama — só o `realBackend` sabe
   * ler personas, templates e as pastas instaladas de skill/ferramenta. `null` = exportar
   * sem recursos (o usuário desmarcou, ou não há o que levar).
   */
  resources: BundleExportInput | null;
  /** Ids referenciados que a origem não conseguiu empacotar (§6 — vira aviso, não erro). */
  unresolvedReferences?: string[];
  /** Rótulo livre → `generated_by`. */
  label?: string;
  /** ISO 8601 — injetado para deixar o teste determinístico. */
  now: string;
  /** Levar o histórico Git junto (só faz sentido no modo `full`). */
  includeGit?: boolean;
}

/* ────────────────────────────────────────────────────────────────────────────
 * Escrita
 * ──────────────────────────────────────────────────────────────────────────── */

const json = (value: unknown): Buffer => Buffer.from(`${JSON.stringify(value, null, 2)}\n`, 'utf8');

/** Um arquivo do pacote já materializado em memória. Pastas grandes não passam por aqui. */
interface BundleFile {
  rel: string;
  data: Buffer;
}

/**
 * Arquivos do workspace, no modo `full`. Percorre a árvore aplicando as exclusões do §3.2 —
 * a lista de exclusão é por nome de diretório, checada em cada nível, e não por prefixo de
 * caminho, para pegar `node_modules` aninhado.
 */
function workspaceEntries(root: string, includeGit: boolean): ZipEntry[] {
  const out: ZipEntry[] = [];
  const walk = (dir: string, rel: string): void => {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return; // pasta ilegível não derruba a exportação inteira
    }
    for (const entry of entries) {
      if (entry.isDirectory()) {
        if (WORKSPACE_EXCLUDED_DIRS.has(entry.name)) continue;
        if (entry.name === '.git' && !includeGit) continue;
        walk(path.join(dir, entry.name), rel ? `${rel}/${entry.name}` : entry.name);
      } else if (entry.isFile()) {
        const abs = path.join(dir, entry.name);
        try {
          out.push({
            path: `${PROJECT_BUNDLE_WORKSPACE_DIR}/${rel ? `${rel}/` : ''}${entry.name}`,
            data: fs.readFileSync(abs),
          });
        } catch {
          /* arquivo ilegível (permissão, link quebrado) — segue sem ele */
        }
      }
    }
  };
  walk(root, '');
  return out;
}

/**
 * Imagens coladas citadas pelas mensagens. Ficam sob `pasted-images/<nome do arquivo>`: o
 * nome é `<image_id>.<ext>`, único por construção, então basename basta como chave e a
 * importação as devolve ao `relative_path` que a própria mensagem declara.
 */
function pastedImageFiles(subgraph: ProjectSubgraph): BundleFile[] {
  const out: BundleFile[] = [];
  for (const rel of subgraph.pastedImagePaths) {
    const abs = path.join(subgraph.root_path, ...rel.split('/'));
    try {
      out.push({ rel: `${PROJECT_BUNDLE_PASTED_IMAGES_DIR}/${path.basename(rel)}`, data: fs.readFileSync(abs) });
    } catch {
      /* imagem apagada da pasta — a mensagem fica sem miniatura, e não é motivo para falhar */
    }
  }
  return out;
}

function countContents(subgraph: ProjectSubgraph, files: BundleFile[], workspace: ZipEntry[]): ProjectBundleContents {
  const bytes =
    files.reduce((n, f) => n + f.data.length, 0) + workspace.reduce((n, e) => n + (e.data?.length ?? 0), 0);
  return {
    sessions: subgraph.sessions.length,
    messages: subgraph.sessions.reduce((n, s) => n + s.messages.length, 0),
    audit_events: subgraph.audit.length,
    data_sources: subgraph.dataSources.length,
    knowledge_bundles: subgraph.knowledgeBundles.length,
    routines: subgraph.routines.length,
    pasted_images: subgraph.pastedImagePaths.length,
    workspace_files: workspace.length,
    total_bytes: bytes,
  };
}

/** Os arquivos "sintéticos" do pacote — tudo o que é serialização de estado. */
function metadataFiles(input: ProjectBundleExportInput): BundleFile[] {
  const { subgraph } = input;
  const files: BundleFile[] = [
    { rel: PROJECT_BUNDLE_PROJECT_FILE, data: json(subgraph.project) },
    { rel: PROJECT_BUNDLE_DATA_SOURCES_FILE, data: json(subgraph.dataSources) },
    { rel: PROJECT_BUNDLE_KNOWLEDGE_FILE, data: json(subgraph.knowledgeBundles) },
    {
      rel: PROJECT_BUNDLE_ROUTINES_FILE,
      data: json({ routines: subgraph.routines, runs: subgraph.batchRuns }),
    },
    {
      // JSONL: append é o caso mais benigno para sync e abre caminho para o encadeamento
      // de hash da Fase 4. Ordem cronológica crescente, ao contrário da lista em memória.
      rel: PROJECT_BUNDLE_AUDIT_FILE,
      data: Buffer.from(
        [...subgraph.audit]
          .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))
          .map((e) => JSON.stringify(e))
          .join('\n') + (subgraph.audit.length > 0 ? '\n' : ''),
        'utf8',
      ),
    },
  ];
  if (input.instructions.trim()) {
    files.push({ rel: PROJECT_BUNDLE_INSTRUCTIONS_FILE, data: Buffer.from(input.instructions, 'utf8') });
  }
  for (const { session, messages } of subgraph.sessions) {
    files.push({
      rel: `${PROJECT_BUNDLE_SESSIONS_DIR}/${session.session_id}.json`,
      data: json({ session, messages }),
    });
  }
  files.push(...pastedImageFiles(subgraph));
  return files;
}

/**
 * Grava o pacote em `destPath`. Termina em `.zip` → arquivo único; caso contrário, pasta.
 * A pasta de destino precisa não existir ou estar vazia — mesma regra da F9, pelo mesmo
 * motivo: sobrescrever em silêncio é destrutivo demais para uma ação de exportação.
 */
export function writeProjectBundle(
  input: ProjectBundleExportInput,
  destPath: string,
): ProjectBundleExportResult {
  const { subgraph, mode } = input;

  const files = metadataFiles(input);
  const workspace =
    mode === 'full' ? workspaceEntries(subgraph.root_path, input.includeGit ?? false) : [];

  // O bundle F9 é montado pelo writer da própria F9, num temporário, e entra aqui como
  // pasta. Um caminho só para os dois formatos, e o artefato em `resources/` continua
  // sendo um bundle de recursos válido, importável sozinho pela tela existente.
  let resourcesTemp: string | null = null;
  let resourcesManifest: ResourceBundleManifest | null = null;
  try {
    if (input.resources) {
      resourcesTemp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-res-'));
      const dir = path.join(resourcesTemp, 'bundle');
      resourcesManifest = writeResourceBundle(input.resources, dir).manifest;
    }

    const manifest: ProjectBundleManifest = {
      format: PROJECT_BUNDLE_FORMAT,
      version: 1,
      mode,
      generated_at: input.now,
      generated_by: input.label ?? '',
      project_id: subgraph.project.project_id,
      project_name: subgraph.project.name,
      secrecy_profile: subgraph.project.secrecy_profile,
      contents: countContents(subgraph, files, workspace),
      resources: resourcesManifest,
      unresolved_references: input.unresolvedReferences ?? [],
    };
    const all: BundleFile[] = [{ rel: PROJECT_BUNDLE_MANIFEST_FILE, data: json(manifest) }, ...files];
    const resourcesDir = resourcesTemp ? path.join(resourcesTemp, 'bundle') : null;

    if (isZipPath(destPath)) {
      const entries: ZipEntry[] = [
        ...all.map((f) => ({ path: f.rel, data: f.data })),
        ...workspace,
        ...(resourcesDir ? zipEntriesFromDir(resourcesDir, PROJECT_BUNDLE_RESOURCES_DIR) : []),
      ];
      fs.mkdirSync(path.dirname(path.resolve(destPath)), { recursive: true });
      fs.writeFileSync(destPath, buildZip(entries));
    } else {
      const root = path.resolve(destPath);
      if (fs.existsSync(root) && fs.readdirSync(root).length > 0) {
        throw new Error(`A pasta de destino já existe e não está vazia: ${root}.`);
      }
      fs.mkdirSync(root, { recursive: true });
      for (const f of all) writeUnder(root, f.rel, f.data);
      for (const e of workspace) writeUnder(root, e.path, e.data ?? Buffer.alloc(0));
      if (resourcesDir) {
        fs.cpSync(resourcesDir, path.join(root, PROJECT_BUNDLE_RESOURCES_DIR), { recursive: true });
      }
    }

    return { path: destPath, manifest };
  } finally {
    if (resourcesTemp) fs.rmSync(resourcesTemp, { recursive: true, force: true });
  }
}

function writeUnder(root: string, rel: string, data: Buffer): void {
  const target = path.join(root, ...rel.split('/'));
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, data);
}

/* ────────────────────────────────────────────────────────────────────────────
 * Leitura
 * ──────────────────────────────────────────────────────────────────────────── */

export interface OpenedProjectBundle {
  root: string;
  fromZip: boolean;
  /** Remove só o que este módulo criou — nunca a pasta escolhida pelo usuário. */
  cleanup: () => void;
}

export function openProjectBundle(bundlePath: string): OpenedProjectBundle {
  let stat: fs.Stats;
  try {
    stat = fs.statSync(bundlePath);
  } catch {
    throw new Error(`Pacote não encontrado: ${bundlePath}`);
  }
  if (stat.isDirectory()) {
    return { root: path.resolve(bundlePath), fromZip: false, cleanup: () => {} };
  }
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-project-'));
  try {
    extractZip(readZip(fs.readFileSync(bundlePath)), temp);
  } catch (err) {
    fs.rmSync(temp, { recursive: true, force: true });
    throw err;
  }
  return { root: temp, fromZip: true, cleanup: () => fs.rmSync(temp, { recursive: true, force: true }) };
}

export function readProjectBundleManifest(root: string): ProjectBundleManifest {
  const file = path.join(root, PROJECT_BUNDLE_MANIFEST_FILE);
  let text: string;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch {
    throw new Error(`A pasta escolhida não é um pacote de projeto (falta ${PROJECT_BUNDLE_MANIFEST_FILE}).`);
  }
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error(`${PROJECT_BUNDLE_MANIFEST_FILE} não é um JSON válido.`);
  }
  const parsed = ProjectBundleManifest.safeParse(raw);
  if (!parsed.success) {
    throw new Error(`O arquivo não é um pacote de projeto do PLEIADES (formato ${PROJECT_BUNDLE_FORMAT} v1).`);
  }
  return parsed.data;
}

/** Conteúdo desserializado do pacote, já validado pelos contratos. */
export interface ProjectBundleData {
  manifest: ProjectBundleManifest;
  project: PortableProject;
  instructions: string;
  sessions: { session: Session; messages: ChatMessage[] }[];
  audit: AuditEvent[];
  dataSources: DataSource[];
  knowledgeBundles: PortableKnowledgeBundle[];
  routines: Routine[];
  batchRuns: { run: BatchRun; items: BatchRunItem[] }[];
  /** Caminho absoluto de `resources/` quando o pacote traz um bundle F9; senão `null`. */
  resourcesDir: string | null;
}

function readJsonFile<T>(root: string, rel: string, fallback: T): T {
  try {
    return JSON.parse(fs.readFileSync(path.join(root, ...rel.split('/')), 'utf8')) as T;
  } catch {
    return fallback;
  }
}

export function readProjectBundle(root: string): ProjectBundleData {
  const manifest = readProjectBundleManifest(root);

  const rawProject = readJsonFile<unknown>(root, PROJECT_BUNDLE_PROJECT_FILE, null);
  // O `Project` do pacote não tem `root_path` — de propósito (§3.4). Valida-se o resto
  // com um placeholder, e o caminho real entra na adoção.
  const project = Project.safeParse({ ...(rawProject as object), root_path: '' });
  if (!project.success) throw new Error(`${PROJECT_BUNDLE_PROJECT_FILE} não descreve um projeto válido.`);
  const { root_path: _drop, ...portable } = project.data;

  const sessionsDir = path.join(root, PROJECT_BUNDLE_SESSIONS_DIR);
  const sessions: { session: Session; messages: ChatMessage[] }[] = [];
  let sessionFiles: string[] = [];
  try {
    sessionFiles = fs.readdirSync(sessionsDir).filter((f) => f.endsWith('.json')).sort();
  } catch {
    /* pacote sem conversas é válido */
  }
  for (const file of sessionFiles) {
    const raw = readJsonFile<{ session?: unknown; messages?: unknown }>(
      root,
      `${PROJECT_BUNDLE_SESSIONS_DIR}/${file}`,
      {},
    );
    const session = Session.safeParse(raw.session);
    if (!session.success) throw new Error(`Conversa inválida no pacote: ${file}`);
    const messages = z_array_ChatMessage(raw.messages, file);
    sessions.push({ session: session.data, messages });
  }

  const audit: AuditEvent[] = [];
  try {
    const text = fs.readFileSync(path.join(root, PROJECT_BUNDLE_AUDIT_FILE), 'utf8');
    for (const line of text.split('\n')) {
      if (!line.trim()) continue;
      const parsed = AuditEvent.safeParse(JSON.parse(line));
      // Linha corrompida não derruba o import: perder o pacote inteiro por causa de um
      // evento ilegível é pior do que importar a trilha com um evento a menos.
      if (parsed.success) audit.push(parsed.data);
    }
  } catch {
    /* pacote sem auditoria é válido */
  }

  const dataSources = readJsonFile<unknown[]>(root, PROJECT_BUNDLE_DATA_SOURCES_FILE, [])
    .map((d) => DataSource.safeParse(d))
    .flatMap((r) => (r.success ? [r.data] : []));

  const knowledgeBundles: PortableKnowledgeBundle[] = readJsonFile<unknown[]>(
    root,
    PROJECT_BUNDLE_KNOWLEDGE_FILE,
    [],
  ).flatMap((b) => {
    // Mesmo truque do projeto: valida com `root_path` placeholder e devolve sem ele — o
    // absoluto é rederivado na adoção, a partir da pasta que o usuário escolher.
    const parsed = KnowledgeBundle.safeParse({ ...(b as object), root_path: '' });
    if (!parsed.success) return [];
    const { root_path: _absolute, ...rest } = parsed.data;
    return [rest];
  });

  const rawRoutines = readJsonFile<{ routines?: unknown[]; runs?: unknown[] }>(
    root,
    PROJECT_BUNDLE_ROUTINES_FILE,
    {},
  );
  const routines = (rawRoutines.routines ?? [])
    .map((r) => Routine.safeParse(r))
    .flatMap((r) => (r.success ? [r.data] : []));
  const batchRuns = (rawRoutines.runs ?? []).flatMap((entry) => {
    const e = entry as { run?: unknown; items?: unknown };
    const run = BatchRun.safeParse(e.run);
    if (!run.success) return [];
    const items = (Array.isArray(e.items) ? e.items : [])
      .map((i) => BatchRunItem.safeParse(i))
      .flatMap((r) => (r.success ? [r.data] : []));
    return [{ run: run.data, items }];
  });

  const resourcesDir = path.join(root, PROJECT_BUNDLE_RESOURCES_DIR);

  return {
    manifest,
    project: portable,
    instructions: readTextFile(root, PROJECT_BUNDLE_INSTRUCTIONS_FILE),
    sessions,
    audit,
    dataSources,
    knowledgeBundles,
    routines,
    batchRuns,
    resourcesDir: fs.existsSync(resourcesDir) ? resourcesDir : null,
  };
}

function z_array_ChatMessage(raw: unknown, file: string): ChatMessage[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((m) => {
    const parsed = ChatMessage.safeParse(m);
    if (!parsed.success) throw new Error(`Mensagem inválida no pacote (${file}).`);
    return parsed.data;
  });
}

function readTextFile(root: string, rel: string): string {
  try {
    return fs.readFileSync(path.join(root, ...rel.split('/')), 'utf8');
  } catch {
    return '';
  }
}

/* ────────────────────────────────────────────────────────────────────────────
 * Conflitos (a resolução por sessão é da Fase 2; o cálculo já vive aqui)
 * ──────────────────────────────────────────────────────────────────────────── */

export interface ProjectBundleConflictSource {
  getSession(id: string): Session | null;
  getMessages(sessionId: string): ChatMessage[];
}

export function computeSessionConflicts(
  source: ProjectBundleConflictSource,
  bundleSessions: { session: Session; messages: ChatMessage[] }[],
): ProjectBundleSessionConflict[] {
  return bundleSessions.map(({ session, messages }) => {
    const local = source.getSession(session.session_id);
    if (!local) {
      return {
        session_id: session.session_id,
        title: session.title,
        message_count: messages.length,
        local_match: 'none' as const,
        bundle_updated_at: session.updated_at,
        local_updated_at: null,
      };
    }
    const localMessages = source.getMessages(session.session_id);
    const identical =
      sessionContentHash(session, messages) === sessionContentHash(local, localMessages);
    const localNewer = Date.parse(local.updated_at) > Date.parse(session.updated_at);
    return {
      session_id: session.session_id,
      title: session.title,
      message_count: messages.length,
      local_match: identical ? ('identical' as const) : localNewer ? ('local_newer' as const) : ('bundle_newer' as const),
      bundle_updated_at: session.updated_at,
      local_updated_at: local.updated_at,
    };
  });
}

/* ────────────────────────────────────────────────────────────────────────────
 * Importação
 * ──────────────────────────────────────────────────────────────────────────── */

/** Superfície de escrita de que a adoção precisa. `JsonStore` a satisfaz. */
export interface ProjectBundleImportStore {
  /**
   * Identidade, e por isso NÃO-FILTRADO por Workspace (F19 §13.1.1).
   *
   * `project_id` é único na instalação inteira. Consultado pelo `getProject` normal — que
   * filtra pelo Workspace ativo —, importar no ambiente B um projeto que vive em A
   * concluiria "é novo" e adotaria: dois registros com o mesmo id, referenciados por
   * sessões, rotinas, fontes de dados, wikis, execuções e auditoria. Não dá erro; dá
   * resultado errado em silêncio, em seis lugares.
   */
  findProjectAnyWorkspace(id: string): Project | undefined;
  /** Move o subgrafo já existente antes de uma reimportação destinada a outro Workspace. */
  moveProjectToWorkspace(projectId: string, workspaceId: string): void;
  adoptProject(project: Project): Project;
  adoptSession(session: Session, messages: ChatMessage[]): Session;
  adoptRoutine(routine: Routine): Routine;
  adoptAuditEvents(events: AuditEvent[]): void;
  addDataSource(source: DataSource): DataSource;
  addKnowledgeBundle(bundle: KnowledgeBundle): KnowledgeBundle;
  createBatchRun(run: BatchRun, items: BatchRunItem[]): BatchRun;
}

export interface ProjectBundleImportInput {
  /** Pasta local do projeto nesta máquina. É ela que reconstrói todo caminho absoluto. */
  rootPath: string;
  /** Workspace escolhido pelo contexto da importação; no desktop, é sempre o ativo. */
  targetWorkspaceId?: string;
  /**
   * Por `session_id`. Ausente = `overwrite` (o caso comum: sessão nova, ou divergente que o
   * usuário mandou trazer). `skip` preserva o que está local; `duplicate` cria uma segunda
   * conversa em vez de decidir entre as duas.
   */
  sessionResolutions?: Record<string, ProjectBundleConflictResolution>;
  /**
   * Registro do projeto quando ele já existe aqui. `skip` (default) preserva as políticas
   * locais e só atualiza nome e caminho; `overwrite` adota as do pacote. Governança local
   * não é sobrescrita em silêncio por um arquivo (§8.5).
   */
  projectResolution?: ProjectBundleConflictResolution;
  /** Grava o `.AGENTS.md` do projeto — injetado porque escrever na pasta é do `realBackend`. */
  writeInstructions?: (rootPath: string, text: string) => void;
  /** Injetado para o teste fixar o id da conversa duplicada. */
  newSessionId?: () => string;
}

export interface ProjectBundleImportOutcome {
  project: Project;
  importedSessions: string[];
  skippedSessions: string[];
  /** Conversas que entraram como cópia, por id novo (resolução `duplicate`). */
  duplicatedSessions: string[];
  missingDataFiles: string[];
}

/**
 * Adota o conteúdo do pacote nesta máquina, preservando as identidades — `project_id`,
 * `session_id`, `routine_id`, `event_id`. É isso que faz reimportar **atualizar** em vez
 * de duplicar, e é a razão de a adoção não passar pelos `create*`.
 *
 * O que este passo NÃO faz, de propósito: instalar skills/ferramentas do `resources/` (vai
 * pelo caminho da F9, com os gates da F7) e ligar rotinas — elas chegam como estão, e a
 * execução continua sendo ato explícito do usuário.
 */
export function importProjectBundle(
  store: ProjectBundleImportStore,
  data: ProjectBundleData,
  input: ProjectBundleImportInput,
): ProjectBundleImportOutcome {
  const rootPath = path.resolve(input.rootPath);
  const targetWorkspaceId = input.targetWorkspaceId ?? data.project.workspace_id;
  const resolutions = input.sessionResolutions ?? {};
  const nextSessionId = input.newSessionId ?? (() => `ses_imp_${Math.random().toString(36).slice(2, 10)}`);

  // Projeto já existente + `skip` (o default): preserva a governança local e atualiza só o
  // que é identidade e localização. Sem isto, importar seria uma porta lateral para trocar
  // política de escrita, perfil de sigilo e rota de inferência sem passar por decisão.
  const existing = store.findProjectAnyWorkspace(data.project.project_id);
  if (existing && existing.workspace_id !== targetWorkspaceId) {
    store.moveProjectToWorkspace(existing.project_id, targetWorkspaceId);
  }
  const project =
    existing && (input.projectResolution ?? 'skip') === 'skip'
      ? store.adoptProject({ ...existing, workspace_id: targetWorkspaceId, name: data.project.name, root_path: rootPath })
      : store.adoptProject({ ...data.project, workspace_id: targetWorkspaceId, root_path: rootPath });

  if (data.instructions.trim() && input.writeInstructions) {
    input.writeInstructions(rootPath, data.instructions);
  }

  const importedSessions: string[] = [];
  const skippedSessions: string[] = [];
  const duplicatedSessions: string[] = [];
  for (const { session, messages } of data.sessions) {
    const resolution = resolutions[session.session_id] ?? 'overwrite';
    if (resolution === 'skip') {
      skippedSessions.push(session.session_id);
      continue;
    }
    if (resolution === 'duplicate') {
      // Sai do lado das duas: o histórico local fica intacto e o do pacote entra como
      // conversa própria. Não há merge de mensagens — dois históricos divergentes de LLM
      // mesclados produzem um terceiro que nunca aconteceu (§9).
      const id = nextSessionId();
      store.adoptSession(
        {
          ...session,
          session_id: id,
          project_id: project.project_id,
          workspace_id: targetWorkspaceId,
          title: `${session.title} (importado)`,
          // A cadeia de continuação (F5) aponta para ids da origem: numa cópia ela mentiria.
          continued_from_session_id: null,
          continued_to_session_id: null,
        },
        messages.map((m) => ({ ...m, session_id: id })),
      );
      duplicatedSessions.push(id);
      continue;
    }
    // `project_id` viaja com a sessão; reafirmá-lo protege contra pacote editado à mão.
    store.adoptSession({ ...session, project_id: project.project_id, workspace_id: targetWorkspaceId }, messages);
    importedSessions.push(session.session_id);
  }

  store.adoptAuditEvents(
    data.audit.map((event) =>
      event.project_id === project.project_id ? { ...event, workspace_id: targetWorkspaceId } : event,
    ),
  );

  const missingDataFiles: string[] = [];
  for (const source of data.dataSources) {
    store.addDataSource({ ...source, project_id: project.project_id });
    const abs = path.join(rootPath, ...source.relative_path.split('/'));
    if (!fs.existsSync(abs)) missingDataFiles.push(source.relative_path);
  }

  for (const bundle of data.knowledgeBundles) {
    // O absoluto é rederivado aqui — nunca veio no pacote (§3.4).
    const rel = bundle.root_relative_path;
    store.addKnowledgeBundle({
      ...bundle,
      project_id: project.project_id,
      root_path: rel ? path.join(rootPath, ...rel.split('/')) : rootPath,
    });
  }

  for (const routine of data.routines) {
    store.adoptRoutine({ ...routine, project_id: project.project_id });
  }
  for (const { run, items } of data.batchRuns) {
    store.createBatchRun({ ...run, project_id: project.project_id }, items);
  }

  return { project, importedSessions, skippedSessions, duplicatedSessions, missingDataFiles };
}

/**
 * Devolve as imagens coladas do pacote à pasta do projeto, no `relative_path` que a própria
 * mensagem declara. Separado de `importProjectBundle` porque é I/O na pasta do usuário, e
 * quem chama pode querer aprovar antes.
 */
export function restorePastedImages(bundleRoot: string, data: ProjectBundleData, rootPath: string): number {
  let restored = 0;
  for (const { messages } of data.sessions) {
    for (const message of messages) {
      for (const image of message.images ?? []) {
        const src = path.join(bundleRoot, PROJECT_BUNDLE_PASTED_IMAGES_DIR, path.basename(image.relative_path));
        if (!fs.existsSync(src)) continue;
        const target = path.join(rootPath, ...image.relative_path.split('/'));
        try {
          fs.mkdirSync(path.dirname(target), { recursive: true });
          fs.copyFileSync(src, target);
          restored += 1;
        } catch {
          /* miniatura é conveniência: falhar aqui não invalida a conversa importada */
        }
      }
    }
  }
  return restored;
}

/**
 * Extrai `workspace/` para a pasta escolhida (modo `full`). Nunca sobrescreve arquivo
 * existente: o usuário pode ter apontado para uma pasta que já tem trabalho dentro, e a
 * importação de um caso não é lugar para decidir sozinho por cima disso.
 */
export function restoreWorkspaceFiles(bundleRoot: string, rootPath: string): { written: number; skipped: string[] } {
  const source = path.join(bundleRoot, PROJECT_BUNDLE_WORKSPACE_DIR);
  if (!fs.existsSync(source)) return { written: 0, skipped: [] };
  let written = 0;
  const skipped: string[] = [];
  const walk = (dir: string, rel: string): void => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const childRel = rel ? `${rel}/${entry.name}` : entry.name;
      if (entry.isDirectory()) {
        walk(path.join(dir, entry.name), childRel);
        continue;
      }
      const target = path.join(rootPath, ...childRel.split('/'));
      if (fs.existsSync(target)) {
        skipped.push(childRel);
        continue;
      }
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.copyFileSync(path.join(dir, entry.name), target);
      written += 1;
    }
  };
  walk(source, '');
  return { written, skipped };
}

/**
 * Avisos do §10.4 — o que a tela de importação precisa dizer antes de qualquer escrita.
 * Ficam aqui, e não na UI, porque derivam do conteúdo do pacote e são testáveis.
 */
export function importWarnings(data: ProjectBundleData, projectExists: boolean): string[] {
  const out: string[] = [];
  const { manifest } = data;

  if (data.sessions.length > 0) {
    out.push(
      'A memória de trabalho do agente (Pi) não é transferida — conversas agênticas recomeçam o contexto a partir do histórico.',
    );
  }
  if (manifest.secrecy_profile === 'local_strict') {
    out.push(
      'Este pacote veio de um projeto com sigilo estrito: o conteúdo das conversas viajou em claro dentro do arquivo.',
    );
  }
  if (manifest.mode === 'metadata' && data.dataSources.length > 0) {
    out.push(
      `${data.dataSources.length} fonte(s) de dados apontam para arquivos que não vieram no pacote (modo "só o caso").`,
    );
  }
  if (manifest.unresolved_references.length > 0) {
    out.push(`${manifest.unresolved_references.length} referência(s) a recursos não puderam ser empacotadas na origem.`);
  }
  if (data.routines.length > 0) {
    out.push(`${data.routines.length} rotina(s) chegam desabilitadas — nenhuma execução é agendada pela importação.`);
  }
  if (projectExists) {
    out.push('Já existe um projeto com esta identidade nesta máquina: a importação vai atualizá-lo, não duplicá-lo.');
  }
  return out;
}
