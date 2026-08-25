/**
 * Real, node-backed implementation of PleiadesClient for the Electron main process.
 *
 * Phase 1–2 (this file): durable JSON persistence, dynamic Ollama inventory + security checks,
 * real streaming local chat with multi-turn history, real workspace filesystem + @-mention
 * content, and real Git state. The agentic (Pi) and PLEIADES Server paths are layered on top
 * via the same HarnessEvent contract (see piHarness.ts). The mock backend remains for
 * `preview:web` browser design review.
 */
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import {
  basename,
  extname,
  isAbsolute,
  join as joinPath,
  relative as relativePathFs,
  resolve as resolvePath,
} from 'node:path';
import {
  type AppletSessionInfo,
  type AppletSummary,
  type AppSettings,
  type AuditEvent,
  type BatchInput,
  type BatchRun,
  type BatchRunItem,
  type BatchSchedule,
  batchOutputPath,
  buildBatchItemPrompt,
  buildBatchSummaryTexts,
  buildHandoffPrompt,
  effectiveAllowedZones,
  effectiveConcurrency,
  globToRegExp,
  isModeAllowed,
  pathForMode,
  providerForPath,
  type InferenceMode,
  type InferencePath,
  BATCH_RUN_STATUS_LABEL,
  isLiveBatchRun,
  rebaseRoutineToProject,
  type Routine,
  type SaveRoutineInput,
  type ChatMessage,
  continuationTitle,
  type CreateProjectInput,
  type DataArtifact,
  type ToolCall,
  type GitCommitResult,
  type GitProjectState,
  handoffTruncationNotice,
  type FileMention,
  IMAGE_ATTACHMENT_MAX_BYTES,
  type ImageAttachment,
  ImageAttachmentMime,
  type HarnessEvent,
  type HarnessEventType,
  KnowledgeBundle,
  type KnowledgePageProposal,
  knowledgeRootLabel,
  OKF_ENTRY_CANDIDATES,
  buildOkfCatalogBlock,
  buildOkfNavigationInstructions,
  matchBundleSourcePaths,
  normalizeRelativeFolder,
  isWorkspaceKnowledgeBundle,
  resolveTurnKnowledgeBundles,
  type RegisterKnowledgeBundleInput,
  type SaveKnowledgePageUpdateResult,
  type ModelEndpoint,
  type Persona,
  type Project,
  type PromptInjectionScanResult,
  type PromptTemplate,
  type ResourceBundleConflictResolution,
  type ResourceBundleExportResult,
  type ResourceBundleConflict,
  type ResourceBundleImportResult,
  type ResourceBundleManifestItem,
  type ResourceBundlePreview,
  type ProjectBundleContents,
  type ProjectBundleExportResult,
  type ProjectBundleImportResult,
  type ProjectBundlePreview,
  type ProjectMoveCheck,
  type ProjectMoveResult,
  projectPolicyDifferences,
  type ResourceBundleSelection,
  resolveResourceBundleDependencies,
  PROVIDER_KEY_IDS,
  PROVIDER_KEY_OPTIONS,
  type SavePersonaInput,
  type SavePromptTemplateInput,
  sha256Hex,
  type SendMessageInput,
  type PiRuntimeUpdateInfo,
  type ResourceUpdatesReport,
  type Session,
  type SkillPackage,
  type CertificateInfo,
  type OpenAiProviderInput,
  type OpenAiProviderView,
  type ProviderStatus,
  type SystemStatus,
  type ToolConfigStatus,
  type ToolPackage,
  type WorkspaceFile,
  type Workspace,
  type WorkspaceDeletionCheck,
  type CreateWorkspaceInput,
  type WorkspaceFileContent,
  effectiveToolConfig,
  missingToolConfig,
  parseDataArtifact,
} from '@pleiades/contracts';
import { OllamaClient, type ChatTurn } from '@pleiades/core/ollama';
import { OpenAiCompatClient, validateZoneDeclaration } from '@pleiades/core/openai-compat';
import { ProviderRegistry } from './providerRegistry';
import {
  JsonStore,
  PackageRejected,
  dataDir,
  hashPackageDir,
  sanitizeSkillDirName,
  workspaceKnowledgeDir,
} from '@pleiades/project-store/json-store';
import {
  createKnowledgeSkeleton,
  inspectKnowledgeDir,
  listWorkspaceFiles,
  listFolderFileNames,
  readKnowledgeCatalog,
  resolveRoot,
  searchWorkspaceFiles,
  readMention,
  workspaceFileExists,
  writeWorkspaceFile,
} from '@pleiades/project-store/fs-workspace';
import { changedFiles, commit as gitCommitTree, getGitState, initRepo } from '@pleiades/project-store/git';
import { buildMethodAnnex, methodAnnexFilename, projectSubgraph } from '@pleiades/project-store';
import {
  computeSessionConflicts,
  // Renomeado no import: o método do backend tem o mesmo nome, e o erro de chamar a si
  // mesmo por engano seria uma recursão infinita silenciosa.
  importProjectBundle as importProjectBundleData,
  importWarnings,
  openProjectBundle,
  readProjectBundle,
  restorePastedImages,
  restoreWorkspaceFiles,
  writeProjectBundle,
} from '@pleiades/project-store/project-bundle';
import {
  applyProjectMoveToStore,
  // Mesmo cuidado do import de pacote: o método do backend se chama igual.
  inspectProjectMove as inspectProjectMoveTree,
  moveProjectTree,
} from '@pleiades/project-store/project-move';
import {
  computeBundleConflicts,
  importBundleItems,
  localResourceIndex,
  openResourceBundle,
  readBundleManifest,
  writeResourceBundle,
  type BundleExportInput,
  type BundleKnowledgeSource,
  type BundlePackageSource,
  type BundleResourceStore,
} from '@pleiades/project-store/resource-bundle';
import {
  DEFAULT_ANALYSIS_ROW_LIMIT,
  DEFAULT_PROMPT_INJECTION_MODE,
  isPromptInjectionMode,
  DEFAULT_ANALYSIS_SAMPLE_LIMIT,
  DEFAULT_ANALYSIS_TIMEOUT_SECONDS,
  DEFAULT_PI_TIMEOUT_SECONDS,
  type HarnessSettings,
  MAX_ANALYSIS_ROW_LIMIT,
  MAX_ANALYSIS_SAMPLE_LIMIT,
  MAX_ANALYSIS_TIMEOUT_SECONDS,
  MAX_PI_TIMEOUT_SECONDS,
  MIN_ANALYSIS_ROW_LIMIT,
  MIN_ANALYSIS_SAMPLE_LIMIT,
  MIN_ANALYSIS_TIMEOUT_SECONDS,
  MIN_PI_TIMEOUT_SECONDS,
  LMSTUDIO_MIGRATED_PROVIDER_ID,
  newProviderId,
  type OpenAiProviderConfig,
  loadSettings,
  saveSettings,
} from '@pleiades/project-store/settings';
import { checkToolRequirements } from '@pleiades/project-store/tool-requirements';
import { ManagedDependencyManager } from '@pleiades/project-store/managed-dependencies';
import { systemToolRegistryEntries } from '@pleiades/project-store/system-tools';
import type { Backend } from '@shared/backend';
import {
  PI_UNTRUSTED_CONTENT_INSTRUCTION,
  effectivePromptInjectionPolicy,
  scanPromptInjection,
  summarizeFindings,
  wrapUntrustedContent,
} from './promptInjectionGuard';
import { PiHarness, augmentedPath, setOpenAiCompatForwarder, standaloneLegacyRoot, standaloneSessionDir } from './piHarness';
import { ensureToolsExtension, pruneToolRegistries } from './piToolsShim';
import { pruneToolApprovals } from './toolApprovals';
import { dataToolsDir, describeFile, refreshView, registerView } from './analysisEngine';
import { configuredProviderKeys, isOpenRouterKeyConfigured, isProviderKeyConfigured, setProviderKey } from './piRuntime';
import { applyPiUpdate as applyPiRuntimeUpdate, checkPiUpdate as checkPiRuntimeUpdate, revertPiUpdate as revertPiRuntimeUpdate } from './piUpdater';
import { buildUpdatesReport } from './resourceUpdates';
import { deleteToolSecrets, setToolSecrets, toolSecretsSet } from './toolSecrets';
import { closeGovernedApplet, openGovernedApplet, setAppletAudit, setAppletInfer } from './appletHost';
import { notifyRoutine, shouldNotifyRun } from './routineNotifications';
import { isBatchRunBlocked, runWithConcurrency } from './batchPool';
import { setDeepLinkAudit } from './deepLink';
import { scanKnowledgeBundle, scanPackageManifest } from './packageScan';
import { ServerConnector } from './serverConnector';
import { pingHealth } from '@pleiades/core/server';
import { readGlobalInstructions, writeGlobalInstructions, readProjectInstructions, writeProjectInstructions } from './instructions';
import {
  DATA_ANALYSIS_GUIDANCE,
  SYSTEM_PERSONA_ANALISTA_ID,
  SYSTEM_PERSONA_ANALISTA_PUBLICOS_ID,
  SYSTEM_TOOL_IDS,
  TABULAR_DATA_EXTS,
} from '@pleiades/contracts';

let n = 0;
const uid = (p: string): string => `${p}_${Date.now().toString(36)}${(n++).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

function knowledgePagePath(bundle: KnowledgeBundle, target: string): string {
  const raw = target.trim().replace(/\\/g, '/');
  if (raw.startsWith('/') || /^[A-Za-z]:\//.test(raw)) {
    throw new Error('Caminho de página inválido. Use um caminho relativo dentro da wiki.');
  }
  const clean = raw.replace(/^\.\//, '');
  const parts = clean.split('/');
  if (!clean || clean.includes('\0') || parts.some((part) => !part || part === '.' || part === '..')) {
    throw new Error('Caminho de página inválido. Use um caminho relativo dentro da wiki.');
  }
  if (!clean.toLowerCase().endsWith('.md')) throw new Error('A página da wiki precisa terminar em .md.');
  return bundle.root_relative_path ? `${bundle.root_relative_path}/${clean}` : clean;
}

function knowledgeSlug(text: string): string {
  return text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64) || 'aprendizado';
}

/* ── F11 — imagens coladas no Composer, persistidas como arquivo real (§5 da spec) ──── */

const PASTED_IMAGES_DIRNAME = 'pasted-images';
const IMAGE_EXT_BY_MIME: Record<ImageAttachmentMime, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
  'image/gif': 'gif',
};
const IMAGE_MIME_BY_EXT: Record<string, ImageAttachmentMime> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  webp: 'image/webp',
  gif: 'image/gif',
};

// Imagens coladas de conversa avulsa vivem no cwd por sessão do Pi (standaloneSessionDir);
// standaloneLegacyRoot cobre a leitura de imagens gravadas antes do cwd por sessão (D2).

/** Anexos de conversa avulsa: subpasta no dir da sessão e teto por arquivo (cópia local). */
const ATTACHMENTS_DIRNAME = 'attachments';
const ATTACHED_FILE_MAX_BYTES = 20 * 1024 * 1024;

/** Nome seguro para o arquivo copiado — sem separadores de caminho nem controles. */
function sanitizeAttachmentName(name: string): string {
  const clean = name
    .split('')
    .map((ch) => (ch === '/' || ch === '\\' || ch.charCodeAt(0) < 32 ? '_' : ch))
    .join('')
    .trim();
  return clean && clean !== '.' && clean !== '..' ? clean : 'arquivo';
}

export function createRealBackend(): Backend {
  const store = new JsonStore();
  const managedDependencies = new ManagedDependencyManager(dataDir());
  const ollama = new OllamaClient(process.env.OLLAMA_URL || 'http://127.0.0.1:11434');
  const bootSettings = loadSettings();
  // F16 — provedores OpenAI-compat configurados (o LM Studio migra para cá no 1º boot).
  const providers = new ProviderRegistry((kind, message, level) =>
    store.pushAudit(kind, message, level),
  );
  const listeners = new Set<(e: HarnessEvent) => void>();
  const pi = new PiHarness(emit);
  const server = new ServerConnector();

  // F16 — carrega o registro de provedores (migra o LM Studio singleton na primeira vez).
  providers.init();

  // F7 — instala/atualiza a extensão-shim de ferramentas e poda registros antigos.
  ensureToolsExtension();
  pruneToolRegistries();
  pruneToolApprovals();

  /** Build the UI-facing settings snapshot (status-only fields, never secrets). */
  const appSettings = (): AppSettings => {
    const s = loadSettings();
    return {
      piTimeoutSeconds: s.piTimeoutSeconds ?? DEFAULT_PI_TIMEOUT_SECONDS,
      openRouterKeyConfigured: isOpenRouterKeyConfigured(),
      providerKeysConfigured: configuredProviderKeys(PROVIDER_KEY_IDS),
      analysisRowLimit: s.analysisRowLimit ?? DEFAULT_ANALYSIS_ROW_LIMIT,
      analysisSampleLimit: s.analysisSampleLimit ?? DEFAULT_ANALYSIS_SAMPLE_LIMIT,
      analysisTimeoutSeconds: s.analysisTimeoutSeconds ?? DEFAULT_ANALYSIS_TIMEOUT_SECONDS,
      promptInjectionMode: s.promptInjectionMode ?? DEFAULT_PROMPT_INJECTION_MODE,
      promptInjectionMandatoryForLocalStrict: true,
    };
  };

  let models: ModelEndpoint[] = [];
  let modelInventoryReady = false;
  let modelInventoryInFlight: Promise<ModelEndpoint[]> | null = null;
  let serverKicked = false;
  // Turno em andamento por sessão — cada rota de inferência registra como pará-lo (matar o
  // subprocesso Pi, abortar o request do Ollama/Server), e stopGeneration() só invoca.
  const activeStops = new Map<string, () => void>();

  /**
   * F19 Fase 2 §4 — resolve o dono de uma wiki a partir do input do registro, e devolve
   * tudo o que o resto do fluxo precisa saber sobre ele: a raiz de disco contra a qual o
   * caminho relativo resolve, os irmãos (para detectar duplicata) e os pedaços de texto que
   * entram nas mensagens de erro e na auditoria.
   *
   * Concentrar isso aqui é o que deixa `registerKnowledgeBundle` com um caminho só: sem este
   * resolvedor, cada validação do fluxo ganharia um `if (project) … else …`, e o boundary
   * passaria a ser decidido em seis lugares em vez de um.
   */
  function resolveKnowledgeOwner(input: RegisterKnowledgeBundleInput): {
    root: string;
    project_id: string | null;
    workspace_id: string | null;
    name: string;
    siblings: KnowledgeBundle[];
    /** "deste projeto" / "deste workspace" — completa "já está registrada como wiki …". */
    possessive: string;
    /** 'no projeto "X"' / 'no workspace "X"' — completa a linha de auditoria. */
    where: string;
  } {
    if (input.project_id && input.workspace_id) {
      throw new Error('Informe projeto OU workspace como dono da wiki, nunca os dois.');
    }
    if (input.workspace_id) {
      const ws = store.getWorkspace(input.workspace_id);
      if (!ws) throw new Error('Workspace não encontrado.');
      // Só o ativo (Fase 2 §9.1): registrar fora dele exigiria um caminho de escrita fora do
      // Workspace ativo, que a Fase 1 deliberadamente não tem.
      if (ws.workspace_id !== store.activeWorkspaceId()) {
        throw new Error('Só é possível registrar uma wiki no workspace ativo.');
      }
      return {
        root: workspaceKnowledgeDir(ws.workspace_id, dataDir()),
        project_id: null,
        workspace_id: ws.workspace_id,
        name: ws.name,
        siblings: store.listWorkspaceKnowledgeBundles(),
        possessive: 'deste workspace',
        where: `no workspace "${ws.name}"`,
      };
    }
    if (!input.project_id) throw new Error('Informe projeto ou workspace como dono da wiki.');
    const project = store.getProject(input.project_id);
    if (!project) throw new Error('Projeto não encontrado.');
    return {
      root: project.root_path,
      project_id: project.project_id,
      workspace_id: null,
      name: project.name,
      siblings: store.listKnowledgeBundles(project.project_id),
      possessive: 'deste projeto',
      where: `no projeto "${project.name}"`,
    };
  }

  /**
   * Registro de wiki, síncrono. Extraído do método da API para que a importação de
   * pacote (F19 Fase 3) registre pelo MESMO caminho — mesma validação de sumário OKF,
   * mesma contagem de páginas, mesma auditoria. Um segundo caminho de registro seria
   * um segundo lugar onde uma wiki inválida poderia entrar.
   */
  function registerKnowledgeBundleSync(input: RegisterKnowledgeBundleInput): KnowledgeBundle {
    /**
     * Os dois níveis compartilham TODO o resto do registro — validação de sumário,
     * esqueleto, contagem de páginas. A única diferença é a raiz contra a qual o caminho
     * relativo resolve, então ela é resolvida aqui, uma vez, e o resto segue igual.
     */
    const owner = resolveKnowledgeOwner(input);
    // rel vazio = a raiz do dono inteira como wiki (vault Obsidian aberto como projeto).
    const rel = normalizeRelativeFolder(input.root_relative_path);
    const label = knowledgeRootLabel(rel, owner.workspace_id ? 'workspace' : 'project');
    if (owner.siblings.some((b) => b.root_relative_path === rel)) {
      throw new Error(`A pasta "${label}" já está registrada como wiki ${owner.possessive}.`);
    }
    // Validação mínima síncrona (D6): dentro da raiz do dono + sumário presente na raiz.
    let createdSkeleton = false;
    let info = inspectKnowledgeDir(owner.root, rel, input.entry_file);
    // create_if_missing cobre os dois "faltando": a pasta e o sumário. Registrar a raiz
    // de um projeto sem sumário cai no segundo caso — a pasta sempre existe.
    const missingDir = !info.ok && info.reason === `Pasta não encontrada no projeto: ${rel}`;
    if (input.create_if_missing && (missingDir || (info.ok && !info.entry_file))) {
      createKnowledgeSkeleton(owner.root, rel, input.name, input.entry_file);
      createdSkeleton = true;
      info = inspectKnowledgeDir(owner.root, rel, input.entry_file);
    }
    if (!info.ok) throw new Error(info.reason ?? 'Pasta inválida.');
    if (!info.entry_file) {
      throw new Error(
        input.entry_file?.trim()
          ? `Não encontrei "${input.entry_file.trim()}" em ${label}. Confira o nome do arquivo de sumário.`
          : `A pasta "${label}" não tem um sumário na raiz (${OKF_ENTRY_CANDIDATES.join(', ')}). ` +
            'O padrão OKF navega a wiki a partir de um sumário — crie o arquivo listando as páginas, ou informe o nome do sumário existente.',
      );
    }
    const resolvedRoot = resolveRoot(owner.root);
    const bundle = KnowledgeBundle.parse({
      bundle_id: uid('kb'),
      project_id: owner.project_id,
      workspace_id: owner.workspace_id,
      name: input.name.trim() || rel.split('/').pop() || owner.name,
      root_path: rel ? `${resolvedRoot}/${rel}` : resolvedRoot,
      root_relative_path: rel,
      entry_file: info.entry_file,
      doc_count: info.doc_count,
      registered_at: new Date().toISOString(),
    });
    store.addKnowledgeBundle(bundle);
    store.pushAudit(
      'knowledge.register',
      `Wiki "${bundle.name}" ${createdSkeleton ? 'criada e registrada' : 'registrada'} em ${label} ${owner.where} (${bundle.doc_count} página(s), sumário ${bundle.entry_file})`,
      'notice',
      { project_id: owner.project_id },
    );
    return bundle;
  }

  /**
   * F19 Fase 2c — raiz de disco de um bundle **já registrado**, e a checagem de que ele é
   * alcançável a partir deste projeto.
   *
   * Irmão de `resolveKnowledgeOwner` (que resolve o dono de um bundle a ser criado). A regra
   * de alcance é a do §6 da spec da Fase 2: uma conversa de projeto alcança as wikis do
   * próprio projeto **e** as do Workspace ativo — o projeto está dentro do Workspace, então
   * escrever no nível de cima é ir do específico para o geral, dentro do mesmo ambiente.
   */
  function resolveBundleWriteRoot(
    bundle: KnowledgeBundle,
    project: Project,
  ): { root: string; isWorkspaceLevel: boolean } {
    if (isWorkspaceKnowledgeBundle(bundle)) {
      if (bundle.workspace_id !== store.activeWorkspaceId()) {
        throw new Error('Esta wiki pertence a outro workspace.');
      }
      return { root: workspaceKnowledgeDir(store.activeWorkspaceId(), dataDir()), isWorkspaceLevel: true };
    }
    if (bundle.project_id !== project.project_id) {
      throw new Error('Esta wiki pertence a outro projeto.');
    }
    return { root: project.root_path, isWorkspaceLevel: false };
  }

  /**
   * Vistoria da mudança de pasta com o que só o backend sabe: quais casos já ocupam pastas
   * nesta máquina, e o que está rodando agora. O cwd do Pi é resolvido a cada turno, então
   * turnos futuros pegam a pasta nova sozinhos — o que não pode acontecer é mover o chão
   * de um turno em andamento.
   */
  function projectMoveCheck(project: Project, destPath: string): ProjectMoveCheck {
    const projectSessionIds = new Set(
      store.listSessions().filter((s) => s.project_id === project.project_id).map((s) => s.session_id),
    );
    return inspectProjectMoveTree({
      sourcePath: project.root_path,
      destPath,
      otherProjects: store
        .listProjects()
        .filter((p) => p.project_id !== project.project_id)
        .map((p) => ({ name: p.name, root_path: p.root_path })),
      busySessions: [...activeStops.keys()].filter((sid) => projectSessionIds.has(sid)).length,
      busyBatchRuns: store
        .listBatchRuns()
        .filter(
          (r) =>
            r.project_id === project.project_id && (r.status === 'running' || r.status === 'waiting_approval'),
        ).length,
    });
  }

  // F11 — imagem colada ainda não enviada: image_id → caminho absoluto no disco. Alimenta
  // discardPastedImage (remover o chip antes do envio apaga o arquivo); enviar remove a
  // entrada sem apagar (o Pi lê o arquivo por @caminho e o histórico mostra a miniatura).
  const pastedImageAbsPaths = new Map<string, string>();

  /** Raiz e subpasta (§5 da spec F11) onde as imagens coladas desta sessão viram arquivo. */
  function pastedImageBase(session: Session): { baseDir: string; relDir: string } {
    const project = session.project_id ? store.getProject(session.project_id) : undefined;
    if (project) {
      return { baseDir: resolveRoot(project.root_path), relDir: joinPath('.pleiades', PASTED_IMAGES_DIRNAME) };
    }
    return { baseDir: standaloneSessionDir(session.session_id), relDir: PASTED_IMAGES_DIRNAME };
  }

  /**
   * Bases onde uma imagem colada desta sessão pode estar: a atual e, em avulsa, a raiz
   * compartilhada antiga (imagens gravadas antes do cwd por sessão continuam visíveis).
   */
  function pastedImageBaseDirs(session: Session): string[] {
    const { baseDir } = pastedImageBase(session);
    return session.project_id ? [baseDir] : [baseDir, standaloneLegacyRoot()];
  }

  const localModelIds = (): string[] => models.filter((m) => m.provider === 'local').map((m) => m.model_id);

  /** Lazily register + connect to the PLEIADES Server (if configured) on first status/model read. */
  async function ensureServer(): Promise<void> {
    if (serverKicked || !server.isConfigured()) return;
    serverKicked = true;
    await ensureModels();
    const sec = await ollama.validateSecurity();
    await server.connect('pleiades-harness', sec.safe_to_use, localModelIds);
  }

  // F4 — artefatos (tabelas/gráficos) do turno em andamento, por sessão. São emitidos como
  // eventos para a UI, mas também precisam ser persistidos com a mensagem do assistente
  // (persistAssistant) para sobreviver ao reload do app — são resultado, não passo efêmero.
  const artifactsBySession = new Map<string, DataArtifact[]>();

  // Registros de tool calls do turno em andamento, por sessão — mesma lógica dos artefatos:
  // a UI acompanha pelos eventos de streaming, mas o registro completo (nome, parâmetros,
  // status, duração) precisa sobreviver ao reload para alimentar o Anexo de Método (§5.1).
  const toolCallsBySession = new Map<string, Map<string, ToolCall>>();

  function trackToolCall(session_id: string, type: HarnessEventType, payload: unknown): void {
    const buf = toolCallsBySession.get(session_id);
    if (!buf) return;
    const p = payload as Partial<ToolCall> & { tool_call_id?: string };
    if (!p?.tool_call_id) return;
    if (type === 'tool_call_start') {
      buf.set(p.tool_call_id, {
        tool_call_id: p.tool_call_id,
        session_id,
        tool_name: p.tool_name ?? 'desconhecida',
        arguments_payload: p.arguments_payload ?? {},
        payload_storage_policy: p.payload_storage_policy ?? 'clear',
        status: p.status ?? 'running',
        requires_approval: p.requires_approval ?? false,
        approval_decision: p.approval_decision ?? null,
        started_at: new Date().toISOString(),
        finished_at: null,
        error_payload: null,
        log_lines: [],
      });
      return;
    }
    // tool_call_end (também usado para progresso): atualiza status/logs; carimba o fim
    // apenas em status terminal — heartbeats chegam com status 'running'.
    const current = buf.get(p.tool_call_id);
    if (!current) return;
    if (p.status) current.status = p.status;
    if (p.log_lines) current.log_lines = p.log_lines.slice(-12);
    if (p.error_payload !== undefined) current.error_payload = p.error_payload ?? null;
    if (p.status === 'succeeded' || p.status === 'failed' || p.status === 'denied') {
      current.finished_at = new Date().toISOString();
    }
  }

  // F3 — acumulador de fontes do turno (B2.2): enquanto um turno agêntico com wikis ativas
  // roda, os tool calls do Pi passam por aqui e todo caminho que resolva sob a raiz de um
  // bundle é registrado; ao final vira `ChatMessage.bundle_sources` (bloco 📚 Fontes).
  const bundleSourcesBySession = new Map<
    string,
    { levels: { rootPath: string; roots: string[] }[]; found: Set<string> }
  >();

  /**
   * Recalcula fontes apenas a partir de tools concluídas com sucesso. O acumulador em
   * `emit()` continua dando feedback durante o turno, mas a pós-condição de conhecimento
   * não pode aceitar uma tentativa de `read` que falhou como leitura efetiva.
   */
  function rebuildSuccessfulBundleSources(sessionId: string): number {
    const acc = bundleSourcesBySession.get(sessionId);
    if (!acc) return 0;
    acc.found.clear();
    for (const call of toolCallsBySession.get(sessionId)?.values() ?? []) {
      if (call.tool_name === 'pi' || call.status !== 'succeeded') continue;
      for (const level of acc.levels) {
        for (const rel of matchBundleSourcePaths(call.arguments_payload, level.rootPath, level.roots)) {
          acc.found.add(rel);
        }
      }
    }
    return acc.found.size;
  }

  function emit(session_id: string, type: HarnessEventType, payload: unknown): void {
    if (type === 'artifact') {
      const art = parseDataArtifact((payload as { artifact?: unknown } | null)?.artifact);
      const buf = artifactsBySession.get(session_id);
      if (art && buf) buf.push(art);
    }
    if (type === 'tool_call_start' || type === 'tool_call_end') {
      trackToolCall(session_id, type, payload);
    }
    if (type === 'tool_call_start') {
      const acc = bundleSourcesBySession.get(session_id);
      const p = payload as { tool_name?: string; arguments_payload?: unknown } | null;
      // O tool call sintético 'pi' carrega o prompt inteiro nos args — não é leitura.
      if (acc && p && p.tool_name !== 'pi') {
        for (const level of acc.levels) {
          for (const rel of matchBundleSourcePaths(p.arguments_payload, level.rootPath, level.roots)) {
            acc.found.add(rel);
          }
        }
      }
    }
    const event: HarnessEvent = {
      event_id: uid('evt'),
      session_id,
      type,
      payload,
      payload_storage_policy: 'clear',
      timestamp: new Date().toISOString(),
    };
    for (const l of listeners) l(event);
  }

  async function ensureModels(force = false): Promise<ModelEndpoint[]> {
    // O inventário é infraestrutura de seleção/configuração, não pré-condição para criar
    // uma conversa. Provedores remotos têm timeout próprio e um único indisponível não pode
    // impor esse timeout a cada clique em "Nova conversa". A carga inicial aquece o cache;
    // alterações de provedor e o botão de atualização usam `force` abaixo.
    if (!force && modelInventoryReady) return models;
    if (modelInventoryInFlight) return modelInventoryInFlight;

    // Cada origem falha de forma independente (F16 §7) — Ollama parado não esconde os
    // provedores configurados, e um provedor pendurado não atrasa os demais nem o Ollama.
    modelInventoryInFlight = (async () => {
      const [viaOllama, viaProviders] = await Promise.all([
        ollama.listModels().catch(() => [] as ModelEndpoint[]),
        providers.listModels().catch(() => [] as ModelEndpoint[]),
      ]);
      models = [...viaOllama, ...viaProviders];
      modelInventoryReady = true;
      if (models[0]) store.setDefaultModel(models[0].model_id);
      return models;
    })();

    try {
      return await modelInventoryInFlight;
    } finally {
      modelInventoryInFlight = null;
    }
  }

  /**
   * Roteia o chat pelo dono do modelo. F16: um `model_id` com namespace pertence a um
   * provedor configurado; sem namespace, é do Ollama.
   */
  const clientForModel = (modelId: string): OllamaClient | OpenAiCompatClient =>
    providers.clientForModel(modelId) ?? ollama;

  async function probePi(): Promise<boolean> {
    return pi.available(true);
  }

  const BASE_SYSTEM_PROMPT = 'Você é o PLEIADES, um assistente técnico local. Responda no idioma do usuário, de forma objetiva.';

  /** Compose the prompt sent to the model: history + @-mention file contents (RF-011). */
  function buildTurns(
    session: Session,
    history: ChatMessage[],
    input: SendMessageInput,
    project?: Project,
    persona?: Persona,
    attachmentBlocks?: Map<string, string>,
  ): ChatTurn[] {
    // Instruções globais (e do projeto, se houver) vêm primeiro — mesmo espírito de
    // AGENTS.md/CLAUDE.md — seguidas da persona, espelhando o caminho Pi, onde
    // --append-system-prompt também precede os context files do projeto (F1 §4.3).
    const globalInstructions = readGlobalInstructions().trim();
    const projectInstructions = project ? readProjectInstructions(project.root_path).trim() : '';
    const system = [globalInstructions, projectInstructions, BASE_SYSTEM_PROMPT, persona?.system_prompt]
      .filter((p): p is string => !!p)
      .join('\n\n');
    const turns: ChatTurn[] = [{ role: 'system', content: system }];
    for (const m of history) {
      if (m.role === 'user' || m.role === 'assistant') {
        // F11 — imagens de turnos anteriores voltam ao contexto (o Ollama aceita
        // `images` por mensagem do histórico); leitura best-effort do disco.
        const histImages = m.role === 'user' ? imagesAsBase64(session, m.images) : undefined;
        turns.push({ role: m.role, content: m.content, ...(histImages ? { images: histImages } : {}) });
      } else if (m.role === 'system') {
        // Resumo de transição (F5 §5.4): primeira mensagem da sessão continuada — entra
        // no contexto de todos os turnos seguintes como instrução de sistema.
        turns.push({ role: 'system', content: `Resumo de transição da conversa anterior:\n\n${m.content}` });
      }
    }
    let content = input.content;
    // Só menções anexadas explicitamente (botão "+") entram como conteúdo; um "@" digitado/
    // autocompletado é só referência textual — já está em input.content, sem leitura de arquivo.
    const attached = input.mentions.filter((m) => m.attach);
    if (attached.length > 0) {
      // Avulsa: anexos importados vivem no dir por sessão (mesma raiz do cwd do Pi).
      const root = project ? project.root_path : standaloneSessionDir(session.session_id);
      const blocks: string[] = [];
      for (const mention of attached) {
        // F8 — o pré-flight já leu/scanneou os anexos; reutiliza os blocos encapsulados
        // para não ler arquivos grandes duas vezes.
        const pre = attachmentBlocks?.get(mention.relative_path);
        const block =
          pre ??
          (() => {
            const res = readMention(root, mention.relative_path);
            // F8 §9 — conteúdo de arquivo entra sempre delimitado como dado não confiável.
            return res.ok
              ? `### ${mention.relative_path}${res.truncated ? ' (truncado)' : ''}\n${wrapUntrustedContent(mention.relative_path, res.text)}`
              : `### ${mention.relative_path}\n(não foi possível ler: ${res.reason})`;
          })();
        // Rotas diretas leem como UTF-8: binário (docx/pdf/etc.) viraria lixo no prompt —
        // aviso honesto; pelas rotas com Pi o próprio Pi processa o arquivo.
        blocks.push(
          block.includes(String.fromCharCode(0))
            ? `### ${mention.relative_path}\n(arquivo binário — envie por um modelo que rode pelo Pi para que ele seja processado)`
            : block,
        );
      }
      content = `${content}\n\n[Arquivos anexados]\n${blocks.join('\n\n')}`;
    }
    const turnImages = imagesAsBase64(session, input.images);
    turns.push({ role: 'user', content, ...(turnImages ? { images: turnImages } : {}) });
    return turns;
  }

  /** F11 — lê imagens coladas do disco como base64 puro (formato do `/api/chat` do Ollama). */
  function imagesAsBase64(session: Session, images: ImageAttachment[] | undefined): string[] | undefined {
    if (!images || images.length === 0) return undefined;
    const baseDirs = pastedImageBaseDirs(session);
    const out: string[] = [];
    for (const img of images) {
      for (const baseDir of baseDirs) {
        try {
          out.push(readFileSync(joinPath(baseDir, img.relative_path)).toString('base64'));
          break;
        } catch {
          /* tenta a próxima base; sem arquivo em nenhuma, segue sem a imagem */
        }
      }
    }
    return out.length > 0 ? out : undefined;
  }

  /**
   * As ferramentas de sistema (F4) entram no turno quando habilitadas pela sessão (persona
   * "Analista de Dados") OU quando o projeto já tem fontes de dados registradas (análise
   * ad-hoc sem trocar de persona) — mesmo critério usado por `resolveToolsForSession` e pela
   * injeção de `DATA_ANALYSIS_GUIDANCE` no system prompt (ver `runInference`).
   */
  function sessionHasDataTools(session: Session, projectId: string): boolean {
    return store.listDataSources(projectId).length > 0 || SYSTEM_TOOL_IDS.some((id) => session.enabled_tool_ids.includes(id));
  }

  /**
   * Ferramentas efetivas do turno: pacotes do usuário + ferramentas do sistema (F4).
   * Sem projeto (conversa avulsa), as ferramentas de sistema ficam de fora (D3 do estudo
   * skills/tools — análise de dados exige o DuckDB do projeto); valem só os pacotes F7.
   */
  function resolveToolsForSession(session: Session, projectId: string | null): ReturnType<typeof store.resolveSessionTools> {
    const systemEntries = !projectId
      ? []
      : systemToolRegistryEntries(
          process.execPath,
          dataToolsDir(),
          loadSettings().analysisTimeoutSeconds ?? DEFAULT_ANALYSIS_TIMEOUT_SECONDS,
        ).filter(
          (e) => store.listDataSources(projectId).length > 0 || session.enabled_tool_ids.includes(e.tool_package_id),
        );
    // Config F7: o cofre de segredos vive no main — o store consulta via callback para
    // excluir do turno ferramentas com config required faltante.
    return store.resolveSessionTools(session, systemEntries, toolSecretsSet, (manifest) => {
      const environment: Record<string, string> = {};
      for (const requirement of manifest.requirements.managed_dependencies ?? []) {
        const resolved = managedDependencies.resolveExecutable(
          store.activeWorkspaceId(),
          requirement.id,
          requirement.executable,
        );
        if (!resolved) return null;
        environment[requirement.env] = resolved;
      }
      return environment;
    });
  }

  /**
   * F13 — applets em conversa avulsa. O host de applets é escrito em cima de um `Project`
   * (sandbox de arquivos, perfil de sigilo, rota de inferência, interseção de ferramentas).
   * A avulsa não tem projeto, mas tem o equivalente de todos esses elementos: o diretório
   * por sessão (mesmo sandbox que as ferramentas F7 já usam), o perfil mais restritivo e
   * nenhuma ferramenta por padrão — o applet só pode chamar a própria face tool. Este
   * projeto sintético existe apenas em memória: não é gravado no store nem aparece na UI.
   */
  function standaloneAppletProject(sessionId: string | null): Project | null {
    if (!sessionId) return null;
    const session = store.getSession(sessionId);
    if (!session || session.project_id) return null;
    return {
      project_id: `standalone:${session.session_id}`,
      workspace_id: session.workspace_id,
      sandbox_id: `standalone:${session.session_id}`,
      name: session.title || 'Conversa avulsa',
      root_path: standaloneSessionDir(session.session_id),
      default_provider: session.provider,
      default_model: session.model,
      secrecy_profile: 'local_strict',
      default_inference_policy: 'local_only',
      default_workflow_ids: [],
      default_skill_ids: [],
      default_tool_ids: [],
      read_policy: 'project',
      write_policy: 'approval',
      command_policy: 'approval',
      network_policy: 'blocked',
      git_policy: 'off',
      permission_profile: 'conservative',
      allowed_tools: [],
      archived: false,
    };
  }

  /** Estado de configuração para a UI (valores de secret nunca saem do main). */
  function toolConfigStatus(toolId: string): ToolConfigStatus {
    const pkg = store.listToolPackages().find((p) => p.tool_package_id === toolId);
    if (!pkg) throw new Error('Ferramenta não encontrada.');
    const schema = pkg.manifest.config;
    const secretKeys = Object.keys(schema).filter((f) => schema[f]!.secret);
    const values = effectiveToolConfig(schema, store.getToolConfigValues(toolId));
    const secretsSet = toolSecretsSet(toolId, secretKeys);
    return { schema, values, secrets_set: secretsSet, missing: missingToolConfig(schema, values, secretsSet) };
  }

  const AUTO_REGISTER_LIMIT = 25;

  /** Aplaina a árvore do workspace nos caminhos relativos de arquivos tabulares. */
  function collectTabularFiles(nodes: WorkspaceFile[], acc: string[] = []): string[] {
    for (const n of nodes) {
      if (acc.length >= AUTO_REGISTER_LIMIT) break;
      if (n.kind === 'file' && TABULAR_DATA_EXTS.some((ext) => n.relative_path.toLowerCase().endsWith(ext))) {
        acc.push(n.relative_path);
      } else if (n.kind === 'dir' && n.children) {
        collectTabularFiles(n.children, acc);
      }
    }
    return acc;
  }

  /**
   * F4 — auto-registro transparente: o "registro" de fonte de dados é mecânica interna, nunca
   * um passo do usuário. Dois gatilhos, ambos idempotentes e best-effort (nunca derrubam o turno):
   *
   * 1. Menção @arquivo tabular no turno — registra (ou atualiza, se já registrado) a view
   *    daquele arquivo, independente de persona: citar o arquivo é sinal suficiente de intenção,
   *    e as ferramentas de análise entram no mesmo turno via resolveToolsForSession (hasData).
   * 2. Persona de dados ativa ("Analista…") — varre o workspace e registra os tabulares ainda
   *    não registrados (até AUTO_REGISTER_LIMIT), para análise sem citar arquivos um a um.
   */
  async function autoRegisterWorkspaceData(project: Project, session: Session, mentions: FileMention[]): Promise<void> {
    // Sob o lock do projeto: a lista de fontes é lida aqui e escrita depois de vários
    // `await`, e `registerView` grava no catálogo DuckDB do projeto, que é single-writer.
    // Serial, isso nunca importou; com itens de rotina em paralelo, dois turnos citando
    // tabulares ao mesmo tempo duplicariam registro ou colidiriam no catálogo.
    await withProjectLock(project.project_id, () => registerWorkspaceData(project, session, mentions));
  }

  async function registerWorkspaceData(project: Project, session: Session, mentions: FileMention[]): Promise<void> {
    const existing = new Map(store.listDataSources(project.project_id).map((d) => [d.relative_path, d]));

    const mentioned = mentions
      .map((m) => m.relative_path)
      .filter((rel) => TABULAR_DATA_EXTS.some((ext) => rel.toLowerCase().endsWith(ext)));
    for (const rel of mentioned) {
      try {
        const current = existing.get(rel);
        if (current) {
          // Re-menção atualiza a view (re-infere esquema/contagem) — substitui o antigo "Reindexar".
          store.updateDataSource(await refreshView(current, project.root_path));
        } else {
          const source = await registerView({
            projectId: project.project_id,
            rootPath: project.root_path,
            relativePath: rel,
            sourceId: uid('src'),
          });
          store.addDataSource(source);
          existing.set(rel, source);
          store.pushAudit(
            'data.auto_register',
            `Fonte "${source.view_name}" (${rel}) registrada automaticamente (menção @)`,
            'info',
            { project_id: project.project_id },
          );
        }
      } catch {
        /* arquivo ilegível/formato não suportado — ignora silenciosamente */
      }
    }

    const wantsData = SYSTEM_TOOL_IDS.some((id) => session.enabled_tool_ids.includes(id));
    if (!wantsData) return;
    let files: WorkspaceFile[];
    try {
      files = listWorkspaceFiles(project.root_path);
    } catch {
      return;
    }
    for (const rel of collectTabularFiles(files)) {
      if (existing.has(rel)) continue;
      try {
        const source = await registerView({
          projectId: project.project_id,
          rootPath: project.root_path,
          relativePath: rel,
          sourceId: uid('src'),
        });
        store.addDataSource(source);
        store.pushAudit(
          'data.auto_register',
          `Fonte "${source.view_name}" (${rel}) registrada automaticamente`,
          'info',
          { project_id: project.project_id },
        );
      } catch {
        /* arquivo ilegível/formato não suportado — ignora silenciosamente */
      }
    }
  }

  /** Pastas das skills habilitadas pela persona, para --skill no Pi (F1 §4.1). */
  function personaSkillDirs(persona: Persona): string[] {
    const packages = store.listSkillPackages();
    return persona.enabled_skill_ids
      .map((id) => packages.find((p) => p.skill_package_id === id && p.enabled)?.install_path)
      .filter((dir): dir is string => !!dir);
  }

  /** Pastas das skills habilitadas na sessão (toggle da aba Recursos, §12A.5). */
  function sessionSkillDirs(session: Session): string[] {
    const packages = store.listSkillPackages();
    return session.enabled_skill_ids
      .map((id) => packages.find((p) => p.skill_package_id === id && p.enabled)?.install_path)
      .filter((dir): dir is string => !!dir);
  }

  /** Commits serializados por projeto — duas sessões terminando turnos juntas não colidem. */
  const gitCommitQueue = new Map<string, Promise<unknown>>();
  function commitProjectTree(project: Project, message: string): Promise<GitCommitResult> {
    const prev = gitCommitQueue.get(project.project_id) ?? Promise.resolve();
    const next = prev.catch(() => undefined).then(() => gitCommitTree(project.root_path, message));
    gitCommitQueue.set(project.project_id, next);
    return next;
  }

  /**
   * Exclusão mútua por projeto para seções críticas que leem e depois escrevem a MESMA
   * árvore de trabalho. Serializar só o commit não basta: `autoCommit*` faz
   * `changedFiles()` → monta a mensagem → commita, e com dois itens de rotina terminando
   * juntos os dois enxergam os dois arquivos, o primeiro commit leva tudo e a mensagem do
   * segundo descreve arquivos que já foram — mensagem de commit mentindo sobre o conteúdo,
   * que numa trilha pericial é pior que o erro de `index.lock` que a fila já evitava.
   *
   * A fila nunca rejeita: um erro dentro da seção crítica não pode travar o projeto para
   * quem vem depois (quem chama trata o próprio erro).
   */
  const projectLocks = new Map<string, Promise<unknown>>();
  function withProjectLock<T>(projectId: string, fn: () => Promise<T>): Promise<T> {
    const prev = projectLocks.get(projectId) ?? Promise.resolve();
    const next = prev.catch(() => undefined).then(fn);
    projectLocks.set(
      projectId,
      next.catch(() => undefined),
    );
    return next;
  }

  /** Trunca a pergunta/tarefa do usuário para o corpo da mensagem de commit. */
  function commitTask(content: string): string {
    const firstLine = content.trim().split('\n')[0] ?? '';
    const clean = firstLine.replace(/\s+/g, ' ').trim();
    return clean.length > 160 ? `${clean.slice(0, 157)}…` : clean || 'alterações do turno';
  }

  /** Assunto do commit: resumo determinístico dos arquivos alterados (sem chamada ao modelo). */
  function commitFileSummary(files: string[]): string {
    const names = files.map((f) => f.split('/').pop() ?? f);
    if (names.length === 0) return 'alterações no workspace';
    if (names.length === 1) return names[0]!;
    if (names.length <= 3) return names.join(', ');
    return `${names.slice(0, 2).join(', ')} e mais ${names.length - 2} arquivo(s)`;
  }

  /**
   * Sessões de itens de rotina: o commit é decidido pela granularidade da rotina
   * (por arquivo ou único ao final), não pelo auto-commit por turno.
   */
  const suppressAutoCommit = new Set<string>();

  /**
   * Auto-commit ao final do turno (git_policy = auto_on_approval): um commit por par
   * pergunta/resposta que deixou a árvore suja. Erros nunca quebram o turno (§15.4A).
   */
  async function autoCommitTurn(project: Project, session: Session, input: SendMessageInput, messageId: string): Promise<void> {
    if (project.git_policy !== 'auto_on_approval') return;
    if (suppressAutoCommit.has(session.session_id)) return;
    // Ler a árvore e commitar têm de ser um ato só por projeto — ver `withProjectLock`.
    await withProjectLock(project.project_id, async () => {
      try {
        const state = await getGitState(project.project_id, project.root_path, project.git_policy);
        if (!state.is_git_repo) return;
        const files = await changedFiles(project.root_path);
        if (files.length === 0) return;
        const message = [
          `pleiades: ${commitFileSummary(files)}`,
          '',
          `Tarefa: ${commitTask(input.content)}`,
          '',
          `Pleiades-Session: ${session.session_id}`,
          `Pleiades-Message: ${messageId}`,
        ].join('\n');
        const result = await commitProjectTree(project, message);
        store.pushAudit(
          'git.commit',
          `Commit automático ${result.hash} (${result.files} arquivo(s)) em "${project.name}"`,
          'info',
          { project_id: project.project_id, session_id: session.session_id },
        );
      } catch (err) {
        store.pushAudit(
          'git.commit',
          `Falha no commit automático em "${project.name}": ${(err as Error).message}`,
          'warning',
          { project_id: project.project_id, session_id: session.session_id },
        );
      }
    });
  }

  /** Commit de rotina (por arquivo ou ao final), com as mesmas garantias do autoCommitTurn. */
  async function autoCommitBatch(project: Project, taskLabel: string, runId: string): Promise<void> {
    if (project.git_policy !== 'auto_on_approval') return;
    // Com `max_concurrency > 1` este é o ponto em que N itens chegam juntos: a seção
    // crítica inteira (ler árvore → montar mensagem → commitar) roda uma de cada vez.
    await withProjectLock(project.project_id, async () => {
      try {
        const state = await getGitState(project.project_id, project.root_path, project.git_policy);
        if (!state.is_git_repo) return;
        const files = await changedFiles(project.root_path);
        if (files.length === 0) return;
        const message = [
          `pleiades: ${commitFileSummary(files)}`,
          '',
          `Tarefa: ${taskLabel}`,
          '',
          `Pleiades-Run: ${runId}`,
        ].join('\n');
        const result = await commitProjectTree(project, message);
        store.pushAudit(
          'git.commit',
          `Commit automático ${result.hash} (${result.files} arquivo(s)) em "${project.name}" — ${taskLabel}`,
          'info',
          { project_id: project.project_id },
        );
      } catch (err) {
        store.pushAudit(
          'git.commit',
          `Falha no commit automático da rotina em "${project.name}": ${(err as Error).message}`,
          'warning',
          { project_id: project.project_id },
        );
      }
    });
  }

  /**
   * F8 — pré-flight de anexos: lê e scanneia cada `@arquivo` anexado ANTES de qualquer
   * rota de inferência (Pi, Ollama direto, PLEIADES Server). Retorna os blocos já
   * encapsulados para buildTurns() reutilizar (evita ler arquivos grandes duas vezes)
   * e a lista de scans bloqueados; quem chama decide abortar o turno.
   */
  function preflightAttachments(
    session: Session,
    input: SendMessageInput,
    project: Project | null,
  ): { blockedScans: PromptInjectionScanResult[]; attachmentBlocks: Map<string, string> } {
    const attachmentBlocks = new Map<string, string>();
    const blockedScans: PromptInjectionScanResult[] = [];
    const attached = input.mentions.filter((m) => m.attach);
    if (attached.length === 0) return { blockedScans, attachmentBlocks };
    // Avulsa: os anexos vivem no dir por sessão (importAttachedFiles) — mesmo guard de caminho.
    const root = project ? project.root_path : standaloneSessionDir(session.session_id);
    const policy = effectivePromptInjectionPolicy({
      configuredMode: loadSettings().promptInjectionMode ?? DEFAULT_PROMPT_INJECTION_MODE,
      projectSecrecy: project?.secrecy_profile ?? null,
      inferencePath: session.inference_path,
      hasUntrustedContent: true,
    });
    for (const mention of attached) {
      const rel = mention.relative_path;
      const res = readMention(root, rel);
      if (!res.ok) {
        attachmentBlocks.set(rel, `### ${rel}\n(não foi possível ler: ${res.reason})`);
        continue;
      }
      if (policy.mode !== 'off') {
        const scan = scanPromptInjection({
          sourceKind: 'workspace_file',
          sourceLabel: rel,
          text: res.text,
          mode: policy.mode,
          mandatory: policy.mandatory,
        });
        if (scan.blocked) {
          blockedScans.push(scan);
          store.pushAudit(
            'prompt_injection.block',
            `Prompt injection bloqueado em "${rel}" (risco ${scan.risk}: ${summarizeFindings(scan)})`,
            'warning',
            { project_id: project?.project_id ?? null, session_id: session.session_id },
          );
          continue;
        }
        if (scan.risk === 'medium' || scan.risk === 'high') {
          store.pushAudit(
            'prompt_injection.warn',
            `Prompt injection: aviso em "${rel}" (risco ${scan.risk}: ${summarizeFindings(scan)})`,
            'warning',
            { project_id: project?.project_id ?? null, session_id: session.session_id },
          );
        }
      }
      // Conteúdo permitido segue sempre delimitado como dado não confiável (spec §9).
      attachmentBlocks.set(rel, `### ${rel}${res.truncated ? ' (truncado)' : ''}\n${wrapUntrustedContent(rel, res.text)}`);
    }
    return { blockedScans, attachmentBlocks };
  }

  /** F8 — mensagem de bloqueio na conversa (spec §5): o turno não vai ao modelo. */
  function buildBlockedNote(blockedScans: PromptInjectionScanResult[]): string {
    const lines = [
      '⚠️ Checagem contra prompt injection bloqueou este conteúdo.',
      '',
      ...blockedScans.map((s) => `Fonte: \`${s.source_label}\` · Risco: ${riskLabel(s.risk)} · Motivos: ${summarizeFindings(s)}`),
      '',
      'O conteúdo não foi enviado ao modelo. Revise o arquivo ou ajuste a checagem em',
      'Configurações (projetos sigilosos continuam sempre protegidos).',
    ];
    return lines.join('\n');
  }

  const riskLabel = (risk: PromptInjectionScanResult['risk']): string =>
    risk === 'high' ? 'alto' : risk === 'medium' ? 'médio' : risk === 'low' ? 'baixo' : 'limpo';

  /**
   * F11 — motivo (mensagem pronta para a conversa) pelo qual um turno com imagem colada
   * não pode ir à rota/modelo desta sessão; null quando o envio é permitido. Regra §7 da
   * spec: capacidade desconhecida = sem visão (bloqueia, nunca envia às cegas).
   */
  async function imageSendBlockReason(session: Session): Promise<string | null> {
    if (session.inference_path === 'pleiades_server') {
      return '⚠️ Esta rota ainda não suporta imagens. Troque para um modelo local ou provedor externo, ou remova a imagem colada.';
    }
    const endpoint =
      session.inference_path === 'pi_provider'
        ? (await pi.listProviderModels()).find((m) => m.model_id === session.model)
        : (models.length > 0 ? models : await ensureModels()).find((m) => m.model_id === session.model);
    if (!endpoint || !endpoint.capabilities.includes('vision')) {
      return `⚠️ O modelo \`${session.model}\` não declara suporte a imagens (visão). A imagem não foi enviada — troque para um modelo com visão (ex.: llava, qwen2.5vl, gemma3) ou remova a imagem colada.`;
    }
    // F16: o caminho de imagens só está implementado para o formato nativo do Ollama.
    if (endpoint.provider_id) {
      return '⚠️ O envio de imagens ainda não é suportado para modelos de provedores OpenAI-compat configurados. Use um modelo do Ollama com visão ou remova a imagem colada.';
    }
    return null;
  }

  async function runInference(session: Session, input: SendMessageInput): Promise<void> {
    const sid = session.session_id;
    const project = session.project_id ? store.getProject(session.project_id) : undefined;
    const persona = session.persona_id ? store.getPersona(session.persona_id) : undefined;
    // Hash do prompt vigente NESTE turno — auditabilidade por mensagem (F1 §7).
    const personaHash = persona ? sha256Hex(persona.system_prompt) : null;
    const history = store.getMessages(sid).filter((m) => m.message_id !== '__pending');
    // Sessão continuada (F5): o resumo de transição (primeira mensagem system) precisa
    // chegar ao Pi via --append-system-prompt, já que a nova sessão nasce com diretório
    // Pi limpo (sem --continue) — o corte de contexto é exatamente o que se deseja.
    const handoff = session.continued_from_session_id
      ? history.find((m) => m.role === 'system')?.content ?? null
      : null;
    // Instruções globais e (se houver projeto) do projeto vêm primeiro — mesmo espírito de
    // AGENTS.md/CLAUDE.md: convenções e contexto do lugar de trabalho antes de tudo mais.
    const globalInstructions = readGlobalInstructions().trim();
    const projectInstructions = project ? readProjectInstructions(project.root_path).trim() : '';
    /**
     * F19 Fase 2 §5 — dois níveis: wikis do caso e do ambiente.
     *
     * A seleção da persona NÃO as filtra (§12.1 da spec da Fase 2): ela foi desenhada para
     * escolher entre as wikis de um projeto, e aplicá-la aqui faria uma persona existente,
     * que selecionou só wikis de caso, passar a EXCLUIR o conhecimento do ambiente — mudança
     * silenciosa de comportamento em resposta a um campo que o usuário preencheu com outra
     * intenção. As wikis padrão do ambiente valem também para conversas avulsas: essas
     * sessões pertencem ao Workspace e usam a mesma raiz de conhecimento.
     */
    const { projectBundles, workspaceBundles, activeBundles } = resolveTurnKnowledgeBundles(
      project ? store.listKnowledgeBundles(project.project_id) : [],
      store.listWorkspaceKnowledgeBundles(),
      persona?.knowledge_bundle_ids,
    );

    // F3 §5.2 — catálogo de frontmatter das wikis ativas. Varredura por turno em vez de
    // índice persistido: são leituras de 4 KB por página, com teto, e assim o catálogo
    // nunca fica velho em relação ao disco (que é metade do custo de um índice).
    // Falha de IO aqui não pode derrubar o turno: sem catálogo, navegação e busca seguem.
    //
    // F19 Fase 2 §5.2 — cada bundle resolve contra a raiz do SEU dono, e as páginas do
    // ambiente entram no catálogo por caminho absoluto: o `cwd` do Pi é a pasta do projeto,
    // então um caminho relativo a elas não resolveria. Mesmo endereçamento que o `--skill`
    // já usa para o `SKILL.md` de uma skill do Workspace.
    const workspaceKnowledgeRoot = workspaceKnowledgeDir(store.activeWorkspaceId(), dataDir());
    const bundleCatalogs = activeBundles.map((b) => {
      const isWorkspace = isWorkspaceKnowledgeBundle(b);
      // Bundle de projeto só entra em `activeBundles` quando `project` existe.
      const base = isWorkspace ? workspaceKnowledgeRoot : project!.root_path;
      const shell = {
        name: b.name,
        root_relative_path: b.root_relative_path,
        entry_file: b.entry_file,
        scope: (isWorkspace ? 'workspace' : 'project') as 'workspace' | 'project',
        address_prefix: isWorkspace ? base : '',
      };
      try {
        return { ...shell, ...readKnowledgeCatalog(base, b.root_relative_path) };
      } catch {
        return { ...shell, entries: [], over_limit: false };
      }
    });
    const catalogo = buildOkfCatalogBlock(bundleCatalogs);
    const hasAttachments = input.mentions.some((m) => m.attach);
    // F4 (revisão de UX, jul/2026) — se as ferramentas de análise entram no turno (projeto com
    // dados, ad-hoc) mas a persona ativa não é uma das personas de sistema (que já embutem
    // DATA_ANALYSIS_GUIDANCE), injeta a guidance mesmo assim: sem isso o modelo recebe as
    // ferramentas sem instrução de uso (schema-first, nada de Python/bash) e produz SQL ruim
    // ou tenta pandas/matplotlib via bash — o motivo do usuário precisar trocar de persona
    // manualmente para obter bons resultados.
    const isSystemDataPersona =
      persona?.persona_id === SYSTEM_PERSONA_ANALISTA_ID || persona?.persona_id === SYSTEM_PERSONA_ANALISTA_PUBLICOS_ID;
    // Checa também menções tabulares deste turno: `autoRegisterWorkspaceData` ainda não rodou
    // neste ponto, então uma fonte citada pela primeira vez (sem persona) não apareceria em
    // `sessionHasDataTools` — mas as ferramentas do sistema entrarão no turno mesmo assim.
    const mentionsTabularData = input.mentions.some((m) => TABULAR_DATA_EXTS.some((ext) => m.relative_path.toLowerCase().endsWith(ext)));
    const needsDataGuidance =
      !isSystemDataPersona && !!project && (sessionHasDataTools(session, project.project_id) || mentionsTabularData);
    // Ferramentas F7 da conversa avulsa (estudo skills/tools): resolvidas cedo porque também
    // decidem a instrução de conteúdo não confiável (D6) e a rota (Pi vs. chat direto).
    const standaloneTools = project ? [] : resolveToolsForSession(session, null);
    const piSystemExtras = [
      globalInstructions || null,
      projectInstructions || null,
      // F8 §10.2 — o Pi lê @arquivo diretamente; instrução fixa marca anexos/arquivos do
      // workspace como dados não confiáveis (mitigação enquanto não há encapsulamento).
      // D6 — também quando uma conversa avulsa roda com ferramentas (ex.: rede) no turno.
      hasAttachments || project || standaloneTools.length > 0 || activeBundles.length > 0
        ? PI_UNTRUSTED_CONTENT_INSTRUCTION
        : null,
      // O catálogo é montado primeiro porque ele decide o resto: só as wikis que couberem
      // nele autorizam busca textual (§9.1.4).
      activeBundles.length > 0
        ? buildOkfNavigationInstructions(
            bundleCatalogs,
            // A avulsa recebe somente `read`; não a instrua a usar busca textual, que
            // exigiria outra ferramenta nativa. O catálogo continua apontando a página.
            project ? catalogo.catalogados : [],
          )
        : null,
      activeBundles.length > 0 ? catalogo.text : null,
      !project && activeBundles.length > 0
        ? [
            '## Gate obrigatório de leitura',
            '',
            'Antes de escrever a resposta, execute a ferramenta `read` em pelo menos uma página relevante da wiki indicada acima.',
            'O catálogo serve somente para escolher o arquivo; ele não é fonte. Uma resposta sem leitura efetiva será rejeitada pelo harness.',
          ].join('\n')
        : null,
      handoff ? `Resumo de transição da conversa anterior:\n\n${handoff}` : null,
      persona?.system_prompt ?? null,
      needsDataGuidance ? DATA_ANALYSIS_GUIDANCE : null,
    ].filter((p): p is string => !!p);
    // Skills do turno: persona ∪ toggles da sessão (aba Recursos, D5) — a sessão nasce
    // semeada da persona/projeto, então isto também honra o que o usuário ligou depois.
    const skillDirs = [...new Set([...(persona ? personaSkillDirs(persona) : []), ...sessionSkillDirs(session)])];
    const piPersona =
      piSystemExtras.length > 0 || skillDirs.length > 0
        ? {
            prompt: piSystemExtras.join('\n\n'),
            skillDirs,
            // Em avulsa, o Pi mantém bash/write/edit bloqueados. A única capacidade nativa
            // necessária para navegar a wiki do Workspace é leitura.
            allowRead: activeBundles.length > 0,
          }
        : null;
    const messageId = uid('msg');
    const startedAt = new Date().toISOString();
    startedAtByMessage.set(messageId, startedAt);
    const path = session.inference_path;

    // F8 — pré-flight de anexos antes de QUALQUER rota (Pi, Ollama, Server), com ou sem
    // projeto (avulsas anexam do dir por sessão): scanneia cada @arquivo anexado; achado
    // bloqueado aborta o turno sem chamar o modelo.
    const guard = preflightAttachments(session, input, project ?? null);
    if (guard.blockedScans.length > 0) {
      const note = buildBlockedNote(guard.blockedScans);
      emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
      emit(sid, 'message', { message_id: messageId, content: note });
      persistAssistant(sid, messageId, note, session, personaHash);
      emit(sid, 'done', { message_id: messageId });
      return;
    }
    const attachmentBlocks = guard.attachmentBlocks;

    // F11 — imagens coladas: última linha de defesa espelhando o bloqueio da UI. Nunca
    // envia silenciosamente nem degrada para texto quando a rota/modelo não suporta visão
    // (o Pi, por exemplo, substituiria a imagem por um placeholder sem avisar).
    if ((input.images?.length ?? 0) > 0) {
      const blockNote = await imageSendBlockReason(session);
      if (blockNote) {
        emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
        emit(sid, 'message', { message_id: messageId, content: blockNote });
        persistAssistant(sid, messageId, blockNote, session, personaHash);
        emit(sid, 'done', { message_id: messageId });
        return;
      }
    }

    // Project sessions always go through Pi: the project/folder is the harness boundary.
    // Standalone chats may still use the direct local/server paths below.
    if (project) {
      if (!(await pi.canRunAgentic())) {
        const note = '⚠️ Esta conversa está vinculada a um projeto e deve passar pelo Pi, mas o Pi não está disponível. Verifique o PATH/instalação do Pi ou abra uma conversa avulsa para chat direto.';
        emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
        emit(sid, 'message', { message_id: messageId, content: note });
        persistAssistant(sid, messageId, note, session, personaHash);
        emit(sid, 'done', { message_id: messageId });
        return;
      }
      try {
        await autoRegisterWorkspaceData(project, session, input.mentions);
        artifactsBySession.set(sid, []);
        toolCallsBySession.set(sid, new Map());
        if (activeBundles.length > 0) {
          /**
           * F19 Fase 2 §5.2 — uma entrada por nível. `matchBundleSourcePaths` já é
           * parametrizada pela raiz base, então os dois níveis usam a MESMA função: muda só
           * contra qual raiz o caminho é resolvido. Foi o que dispensou refatorar um matcher
           * com 13 casos de teste em cima dele.
           *
           * As páginas do ambiente são endereçadas por caminho absoluto no catálogo, e voltam
           * daqui relativas à raiz de conhecimento — legíveis (`taxonomia-ioc/tipos.md`), que
           * é o que o bloco 📚 mostra ao usuário.
           */
          bundleSourcesBySession.set(sid, {
            levels: [
              { rootPath: resolveRoot(project.root_path), roots: projectBundles.map((b) => b.root_relative_path) },
              { rootPath: workspaceKnowledgeRoot, roots: workspaceBundles.map((b) => b.root_relative_path) },
            ].filter((level) => level.roots.length > 0),
            found: new Set(),
          });
        }
        activeStops.set(sid, () => pi.stopGeneration(sid));
        await pi.run(
          session,
          input,
          project,
          messageId,
          (text) => persistAssistant(sid, messageId, text, session, personaHash),
          piPersona,
          resolveToolsForSession(session, project.project_id),
        );
        const readCount = bundleSourcesBySession.get(sid)?.found.size ?? 0;
        if (readCount > 0) {
          store.pushAudit(
            'knowledge.read',
            `${readCount} arquivo(s) da base de conhecimento lidos no turno (${session.title})`,
            'info',
            { project_id: project.project_id, session_id: sid },
          );
        }
        await autoCommitTurn(project, session, input, messageId);
      } catch (err) {
        const note = `⚠️ Falha ao executar esta conversa pelo Pi: ${(err as Error).message}`;
        emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
        emit(sid, 'message', { message_id: messageId, content: note });
        persistAssistant(sid, messageId, note, session, personaHash);
        emit(sid, 'done', { message_id: messageId });
      } finally {
        activeStops.delete(sid);
        artifactsBySession.delete(sid);
        toolCallsBySession.delete(sid);
        bundleSourcesBySession.delete(sid);
      }
      return;
    }

    // D1 (estudo skills/tools) — conversas avulsas também rodam pelo Pi sempre que a rota tem
    // provedor lá (ollama/<model>, provedores autenticados, PLEIADES Server), ganhando
    // ferramentas F7 e skills inclusive com modelos locais. Degradação honesta: LM Studio
    // (sem provedor no Pi) e Pi indisponível caem no chat direto abaixo, sem ferramentas.
    // F16: modelo de provedor configurado não tem provider correspondente no Pi (o mesmo
    // que já valia para o LM Studio), então cai no chat direto — sem ferramentas, honestamente.
    const providerModel = providers.clientForModel(session.model) !== null;
    const piEligible =
      path === 'pi_provider' ||
      (path === 'local_only' && !providerModel) ||
      (path === 'pleiades_server' && server.canServe()) ||
      // F16 + F6: servidor OpenAI-compat configurado passou a ter provedor no Pi (a ponte
      // local), então a conversa avulsa também ganha ferramentas e skills nessa rota —
      // desde que o provedor esteja utilizável agora.
      (path === 'openai_compat' && providerModel);
    if (piEligible && (await pi.canRunAgentic())) {
      try {
        artifactsBySession.set(sid, []);
        toolCallsBySession.set(sid, new Map());
        if (workspaceBundles.length > 0) {
          bundleSourcesBySession.set(sid, {
            levels: [
              {
                rootPath: workspaceKnowledgeRoot,
                roots: workspaceBundles.map((b) => b.root_relative_path),
              },
            ],
            found: new Set(),
          });
        }
        activeStops.set(sid, () => pi.stopGeneration(sid));
        const knowledgeRequired = workspaceBundles.length > 0;
        let result = await pi.run(
          session,
          input,
          null,
          messageId,
          (text) => persistAssistant(sid, messageId, text, session, personaHash),
          piPersona,
          standaloneTools,
          { deferAssistant: knowledgeRequired },
        );
        let readCount = knowledgeRequired ? rebuildSuccessfulBundleSources(sid) : 0;

        // Modelos locais menores às vezes respondem pelo catálogo sem chamar `read`. Como o
        // texto fica diferido, essa resposta não vaza para a UI: o Pi recebe uma correção e
        // uma única nova tentativa, agora com a pós-condição explícita e o caminho do sumário.
        if (knowledgeRequired && readCount === 0 && !result.stopped) {
          const entryPaths = bundleCatalogs
            .filter((catalog) => catalog.scope === 'workspace')
            .map((catalog) => {
              const relativeEntry = [catalog.root_relative_path, catalog.entry_file || 'index.md']
                .filter(Boolean)
                .join('/');
              return `${catalog.address_prefix.replace(/\/+$/, '')}/${relativeEntry}`;
            });
          store.pushAudit(
            'knowledge.read.retry',
            `Resposta sem leitura descartada; repetindo o turno com gate de conhecimento (${session.title})`,
            'warning',
            { project_id: null, session_id: sid },
          );
          result = await pi.run(
            session,
            {
              ...input,
              mentions: [],
              images: [],
              content: [
                'A resposta anterior foi rejeitada porque nenhuma página da base foi lida.',
                'Não reutilize aquela resposta. Execute `read` agora e só então responda à pergunta original.',
                `Comece por um destes sumários: ${entryPaths.map((path) => `\`${path}\``).join(', ')}.`,
                `Pergunta original: ${input.content}`,
              ].join('\n\n'),
            },
            null,
            messageId,
            () => undefined,
            piPersona,
            standaloneTools,
            { deferAssistant: true },
          );
          readCount = rebuildSuccessfulBundleSources(sid);
        }

        if (knowledgeRequired) {
          const content =
            readCount > 0 || result.stopped
              ? result.content
              : '⚠️ O modelo tentou responder sem ler nenhuma página da base de conhecimento. ' +
                'A resposta sem fontes foi descartada. Tente novamente com outro modelo.';
          emit(sid, 'token', { message_id: messageId, text: content });
          persistAssistant(sid, messageId, content, session, personaHash);
          emit(sid, 'done', { message_id: messageId });
        }
        if (readCount > 0) {
          store.pushAudit(
            'knowledge.read',
            `${readCount} arquivo(s) da base de conhecimento lidos no turno (${session.title})`,
            'info',
            { project_id: null, session_id: sid },
          );
        } else if (knowledgeRequired && !result.stopped) {
          store.pushAudit(
            'knowledge.read.missing',
            `Resposta descartada após duas tentativas sem leitura da base (${session.title})`,
            'warning',
            { project_id: null, session_id: sid },
          );
        }
      } catch (err) {
        const note = `⚠️ Falha ao executar esta conversa pelo Pi: ${(err as Error).message}`;
        emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
        emit(sid, 'message', { message_id: messageId, content: note });
        persistAssistant(sid, messageId, note, session, personaHash);
        emit(sid, 'done', { message_id: messageId });
      } finally {
        activeStops.delete(sid);
        artifactsBySession.delete(sid);
        toolCallsBySession.delete(sid);
        bundleSourcesBySession.delete(sid);
      }
      return;
    }

    if (path === 'pi_provider') {
      // Provedor autenticado só existe via Pi — sem fallback possível.
      const note = '⚠️ Este modelo usa provedores autenticados do Pi, mas o Pi não está disponível. Verifique o PATH/instalação do Pi ou escolha um modelo local.';
      emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
      emit(sid, 'message', { message_id: messageId, content: note });
      persistAssistant(sid, messageId, note, session, personaHash);
      emit(sid, 'done', { message_id: messageId });
      return;
    }

    // Uma wiki ativa depende da navegação read-only do Pi. Responder pela rota direta sem
    // ela repetiria o defeito original: a UI diria que a base está ativa, mas o modelo
    // receberia somente a pergunta. Falha explícita preserva a confiança e indica a ação.
    if (activeBundles.length > 0) {
      const note =
        '⚠️ Esta conversa possui base de conhecimento ativa, mas a rota/modelo atual não consegue ' +
        'executar a leitura pelo Pi. Verifique o Pi ou escolha uma rota/modelo compatível antes de continuar.';
      emit(sid, 'message', {
        message_id: messageId,
        role: 'assistant',
        streaming: false,
        model: session.model,
        inference_path: path,
      });
      emit(sid, 'message', { message_id: messageId, content: note });
      persistAssistant(sid, messageId, note, session, personaHash);
      emit(sid, 'done', { message_id: messageId });
      return;
    }

    // F16: as duas rotas de streaming direto. `local_only` cobre Ollama e provedores em
    // loopback; `openai_compat` cobre os remotos. O cliente sai do dono do modelo.
    if (path === 'local_only' || path === 'openai_compat') {
      emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: true, model: session.model, inference_path: path });
      const turns = buildTurns(session, history, input, project, persona, attachmentBlocks);
      const controller = new AbortController();
      let accumulated = '';
      activeStops.set(sid, () => controller.abort());
      const client = clientForModel(session.model);
      try {
        const full = await client.chatStream(
          // O servidor remoto não conhece o namespace — só o Ollama usa o id como está.
          client instanceof OpenAiCompatClient ? providers.remoteModelId(session.model) : session.model,
          turns,
          (delta) => {
            accumulated += delta;
            emit(sid, 'token', { message_id: messageId, text: delta });
          },
          controller.signal,
        );
        persistAssistant(sid, messageId, full, session, personaHash);
      } catch (err) {
        if (controller.signal.aborted) {
          persistAssistant(sid, messageId, accumulated, session, personaHash);
        } else {
          // F16 §6.3 — se a falha for de certificado trocado, suspende já; sem isto o turno
          // seguinte ainda sairia por um servidor que não é o que o usuário confirmou.
          if (client instanceof OpenAiCompatClient) providers.reportModelFailure(session.model, err as Error);
          const msg =
            client instanceof OpenAiCompatClient
              ? `⚠️ Falha ao chamar o provedor "${client.label}": ${(err as Error).message}. Verifique se o servidor está ativo (${client.url()}) e se o modelo está carregado.`
              : `⚠️ Falha ao chamar o Ollama: ${(err as Error).message}. Verifique se o modelo \`${session.model}\` está instalado (\`ollama pull\`).`;
          emit(sid, 'token', { message_id: messageId, text: msg });
          persistAssistant(sid, messageId, msg, session, personaHash);
        }
      } finally {
        activeStops.delete(sid);
      }
      emit(sid, 'done', { message_id: messageId });
      return;
    }

    // Governed path → PLEIADES Server (non-streaming in the MVP, §10A): show progress, deliver.
    if (path === 'pleiades_server' && server.canServe()) {
      emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
      const turns = buildTurns(session, history, input, project, persona, attachmentBlocks);
      const controller = new AbortController();
      activeStops.set(sid, () => controller.abort());
      try {
        const text = await server.chat(session.model, turns, sid, controller.signal);
        emit(sid, 'message', { message_id: messageId, content: text });
        persistAssistant(sid, messageId, text, session, personaHash);
      } catch (err) {
        const note = controller.signal.aborted
          ? 'Resposta interrompida pelo usuário.'
          : `⚠️ Falha no PLEIADES Server: ${(err as Error).message}.`;
        emit(sid, 'message', { message_id: messageId, content: note });
        persistAssistant(sid, messageId, note, session, personaHash);
      } finally {
        activeStops.delete(sid);
      }
      emit(sid, 'done', { message_id: messageId });
      return;
    }

    // Other remote/external paths — not yet connected in this build (honest degradation, §5).
    emit(sid, 'message', { message_id: messageId, role: 'assistant', streaming: false, model: session.model, inference_path: path });
    const note = pathPlaceholder(path);
    emit(sid, 'message', { message_id: messageId, content: note });
    persistAssistant(sid, messageId, note, session, personaHash);
    emit(sid, 'done', { message_id: messageId });
  }

  /**
   * F5 — gera o texto do resumo de transição pelo MESMO modelo/rota da sessão (nenhum
   * novo destino de dados → sem nova confirmação de saída de conteúdo, §6 da spec).
   */
  async function generateHandoffSummary(session: Session, prompt: string): Promise<string> {
    if (session.inference_path === 'local_only' || session.inference_path === 'openai_compat') {
      const client = clientForModel(session.model);
      const modelId =
        client instanceof OpenAiCompatClient ? providers.remoteModelId(session.model) : session.model;
      return client.chatStream(modelId, [{ role: 'user', content: prompt }], () => undefined);
    }
    if (session.inference_path === 'pleiades_server' && server.canServe()) {
      return server.chat(session.model, [{ role: 'user', content: prompt }], session.session_id);
    }
    if (session.inference_path === 'pi_provider') {
      return pi.generateQuiet(session, prompt);
    }
    throw new Error(
      'O caminho de inferência desta conversa não está disponível para gerar o resumo de transição.',
    );
  }

  // Início da inferência por mensagem, para persistir created_at real e completed_at no fim.
  const startedAtByMessage = new Map<string, string>();

  function persistAssistant(sid: string, messageId: string, content: string, session: Session, personaHash: string | null = null): void {
    const startedAt = startedAtByMessage.get(messageId);
    startedAtByMessage.delete(messageId);
    // F3 — fontes da wiki lidas neste turno (acumuladas pelos tool calls em emit()).
    const sources = bundleSourcesBySession.get(sid);
    const bundleSources = sources && sources.found.size > 0 ? [...sources.found].sort() : undefined;
    const toolCalls = [...(toolCallsBySession.get(sid)?.values() ?? [])];
    store.appendMessage({
      message_id: messageId,
      session_id: sid,
      role: 'assistant',
      content,
      mentions: [],
      model: session.model,
      inference_path: session.inference_path,
      persona_prompt_hash: personaHash,
      streaming: false,
      created_at: startedAt ?? new Date().toISOString(),
      completed_at: new Date().toISOString(),
      tool_call_ids: toolCalls.map((t) => t.tool_call_id),
      tool_calls: toolCalls.length > 0 ? toolCalls : undefined,
      artifacts: artifactsBySession.get(sid) ?? [],
      bundle_sources: bundleSources,
      diff_proposal_id: null,
    });
    // A UI monta a mensagem pelos eventos de streaming; o bloco 📚 Fontes precisa chegar
    // ao vivo também (o histórico persistido cobre apenas reloads).
    if (bundleSources) {
      emit(sid, 'message', { message_id: messageId, bundle_sources: bundleSources });
    }
  }

  /* ── F6 — runner de rotinas em batch (1 sessão por item; até max_concurrency itens) ── */

  const batchStopRequests = new Set<string>();
  /**
   * Sessão de item em execução → run e item que a originaram. A chave é a SESSÃO (e não o
   * run) porque um run paralelo tem várias sessões vivas ao mesmo tempo: quem chega pelo
   * caminho de eventos — o listener de gates, lá embaixo — tem em mãos o `session_id` e
   * precisa do item exato, não de "algum item em execução deste run".
   */
  const batchActiveSession = new Map<string, { runId: string; itemId: string }>();

  /**
   * Estado vivo de um run em execução (morre com o `executeBatchRun` que o criou).
   * Existe para responder a UMA pergunta que a serialidade tornava trivial e o
   * paralelismo não: "o lote ainda tem por onde andar?" — ver `refreshRunGateStatus`.
   */
  type BatchRunState = {
    /** Sessões deste run paradas num gate, esperando decisão humana. */
    gatedSessions: Set<string>;
    /** Sessões de itens em execução (gatadas ou não). */
    activeSessions: Set<string>;
  };
  const batchRunState = new Map<string, BatchRunState>();

  /**
   * Decide entre `running` e `waiting_approval` a partir do estado real do lote.
   *
   * Com execução serial, um gate parava tudo, e marcar o run era o mesmo que marcar o
   * item. Com N itens correndo, gate é bloqueio DE UM ITEM: os outros seguem, e o run só
   * está parado quando todo item vivo está travado num gate — o critério mora em
   * `isBatchRunBlocked`, com o porquê de a fila não entrar na conta.
   */
  function refreshRunGateStatus(runId: string): void {
    const state = batchRunState.get(runId);
    if (!state) return;
    const run = store.getBatchRun(runId);
    if (!run || (run.status !== 'running' && run.status !== 'waiting_approval')) return;
    const blocked = isBatchRunBlocked({ active: state.activeSessions.size, gated: state.gatedSessions.size });
    if (blocked && run.status === 'running') {
      store.updateBatchRun(runId, { status: 'waiting_approval' });
      const routine = store.getRoutine(run.routine_id);
      if (routine && shouldNotifyRun(run)) {
        const gatedItem = [...state.gatedSessions]
          .map((sid) => batchActiveSession.get(sid))
          .find((scope): scope is { runId: string; itemId: string } => !!scope);
        const inputRef =
          store.listBatchRunItems(runId).find((i) => i.item_id === gatedItem?.itemId)?.input_ref ?? 'item';
        // Um run agendado travado num gate fica parado até alguém abrir o app —
        // é justamente o caso em que avisar o usuário muda o desfecho.
        notifyRoutine(routine.name, { kind: 'waiting_approval', inputRef });
      }
    } else if (!blocked && run.status === 'waiting_approval') {
      store.updateBatchRun(runId, { status: 'running' });
    }
  }
  // request_id | proposal_id → sessão que originou a pendência (F17 Fase 1 — ver o listener
  // que o alimenta, no fim deste arquivo). Entradas saem na resolução; o que sobra é pedido
  // nunca respondido, e o mapa morre com o processo.
  const pendingScopeBySession = new Map<string, string>();
  const scheduleTimers = new Map<string, NodeJS.Timeout>(); // run_id 'scheduled' → timer armado

  /** Transição scheduled → running (timer disparou ou "Executar agora"). */
  function beginScheduledRun(runId: string): void {
    const timer = scheduleTimers.get(runId);
    if (timer) clearTimeout(timer);
    scheduleTimers.delete(runId);
    const run = store.getBatchRun(runId);
    if (!run || run.status !== 'scheduled') return;
    store.updateBatchRun(runId, { status: 'running', started_at: new Date().toISOString() });
    void executeBatchRun(runId);
  }

  function armScheduleTimer(run: BatchRun): void {
    if (run.schedule.kind !== 'at') return;
    const delay = Math.max(0, Date.parse(run.schedule.start_at) - Date.now());
    scheduleTimers.set(
      run.run_id,
      setTimeout(() => beginScheduledRun(run.run_id), delay),
    );
  }

  /**
   * Runs 'scheduled' encontrados na inicialização: futuros re-armam o timer; vencidos
   * (o app estava fechado no horário) seguem a política run_on_next_launch — 'run'
   * executa já, 'skip' cancela com auditoria, 'ask' fica vencido na lista, onde a UI
   * oferece "Executar agora" / "Cancelar" (nunca decide sozinho).
   */
  function armScheduledRunsOnStartup(): void {
    for (const run of store.listBatchRuns()) {
      if (run.status !== 'scheduled' || run.schedule.kind !== 'at') continue;
      if (Date.parse(run.schedule.start_at) > Date.now()) {
        armScheduleTimer(run);
      } else if (run.schedule.run_on_next_launch === 'run') {
        store.pushAudit(
          'routine.run',
          `Run agendado ${run.run_id} vencido com o app fechado — executando agora (política da rotina)`,
          'notice',
          { project_id: run.project_id },
        );
        beginScheduledRun(run.run_id);
      } else if (run.schedule.run_on_next_launch === 'skip') {
        store.updateBatchRun(run.run_id, {
          status: 'cancelled',
          finished_at: new Date().toISOString(),
          summary: 'Horário perdido com o app fechado (política: não executar).',
        });
        store.pushAudit(
          'routine.skip',
          `Run agendado ${run.run_id} cancelado — horário perdido com o app fechado`,
          'notice',
          { project_id: run.project_id },
        );
      }
    }
  }

  /** Alias local do mapeamento dos contratos — o guard de `saveRoutine` usa o MESMO. */
  const pathForRoute = pathForMode;

  const providerForRoute = (mode: InferenceMode): Session['provider'] =>
    mode === 'pleiades_server_allowed' || mode === 'institutional_allowed'
      ? 'pleiades_server'
      : mode === 'pi_authenticated_providers_allowed'
        ? 'pi_authenticated_provider'
        : 'local';

  const oneLine = (text: string, max = 160): string => {
    const flat = text.replace(/\s+/g, ' ').trim();
    return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat;
  };

  function resolveBatchFiles(projectId: string, input: BatchInput): string[] {
    const project = store.getProject(projectId);
    if (!project) throw new Error('Projeto não encontrado.');
    if (input.kind === 'files') return input.relative_paths;
    // Lê a pasta do lote direto do disco (não recursivo, sem o corte de exibição da
    // árvore de arquivos — MAX_PER_DIR mentiria na tela de confirmação).
    const folder = input.relative_path.replace(/^[/\\]+|[/\\]+$/g, '');
    const re = globToRegExp(input.glob);
    return listFolderFileNames(project.root_path, folder)
      .filter((name) => re.test(name))
      .map((name) => (folder ? `${folder}/${name}` : name));
  }

  /**
   * Executa UM item do lote: cria a sessão, roda a inferência, grava o desfecho e, na
   * granularidade `per_file`, commita. É o corpo do antigo laço serial, recortado sem
   * mudança de lógica para que N deles possam correr ao mesmo tempo.
   */
  async function runBatchItem(ctx: {
    runId: string;
    item: BatchRunItem;
    routine: Routine;
    project: Project;
    template: PromptTemplate | null;
    state: BatchRunState;
  }): Promise<void> {
    const { runId, item, routine, project, template, state } = ctx;
    const fileName = item.input_ref.split(/[/\\]/).pop() ?? item.input_ref;
    let session: Session;
    try {
      // O caminho gravado manda; sem ele (rotina anterior ao campo), deriva do modo. Provedor
      // sai do caminho, nunca do modo: `openai_compat` e `local_only` compartilham o modo
      // `local_only` quando o servidor é loopback, e confundir os dois mandaria o modelo de um
      // servidor configurado para o cliente do Ollama.
      const itemPath = routine.inference_path ?? pathForRoute(routine.inference_route);
      session = await backend.createSession({
        title: `Rotina "${routine.name}" · ${fileName}`,
        project_id: project.project_id,
        persona_id: routine.action.kind === 'persona_task' ? routine.action.persona_id : null,
        model: routine.model ?? undefined,
        provider: providerForPath(itemPath),
        inference_policy: routine.inference_route,
        inference_path: itemPath,
      });
    } catch (err) {
      store.updateBatchRunItem(runId, item.item_id, { status: 'failed', error: (err as Error).message });
      return;
    }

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
    batchActiveSession.set(session.session_id, { runId, itemId: item.item_id });
    state.activeSessions.add(session.session_id);
    suppressAutoCommit.add(session.session_id);
    try {
      await runInference(session, { session_id: session.session_id, content, mentions });
      if (batchStopRequests.has(runId)) {
        // Parada durante o item: volta a 'pending' para reexecução limpa na retomada
        // (a sessão parcial permanece auditável no histórico de conversas).
        store.updateBatchRunItem(runId, item.item_id, { status: 'pending', session_id: null, summary: '' });
        return;
      }
      const last = [...store.getMessages(session.session_id)].reverse().find((m) => m.role === 'assistant');
      const text = (last?.content ?? '').trim();
      const failed = !text || text.startsWith('⚠️');
      if (!failed && routine.output) {
        // Sucesso no modo saída em arquivo: o resultado vira arquivo e a sessão do
        // item é descartada — a auditoria é o par entrada→saída + o registro do item.
        const outPath = batchOutputPath(item.input_ref, routine.output);
        writeWorkspaceFile(project.root_path, outPath, text);
        store.deleteSession(session.session_id);
        store.updateBatchRunItem(runId, item.item_id, {
          status: 'succeeded',
          session_id: null,
          output_path: outPath,
          summary: `Gravado em ${outPath}`,
          error: null,
        });
      } else {
        store.updateBatchRunItem(runId, item.item_id, {
          status: failed ? 'failed' : 'succeeded',
          summary: oneLine(text),
          error: failed ? oneLine(text) || 'Sem resposta do modelo.' : null,
        });
      }
    } catch (err) {
      store.updateBatchRunItem(runId, item.item_id, { status: 'failed', error: oneLine((err as Error).message) });
    } finally {
      batchActiveSession.delete(session.session_id);
      state.activeSessions.delete(session.session_id);
      suppressAutoCommit.delete(session.session_id);
      state.gatedSessions.delete(session.session_id);
      // Reavalia SEMPRE, não só quando este item estava gatado: o worker que termina livre
      // pode ser o último não-gatado do lote, e é a saída dele que deixa o run sem item
      // executável. Só olhar o próprio item deixaria o run parado exibindo "em execução".
      refreshRunGateStatus(runId);
    }
    // Rotinas gravadas antes do campo existir não têm git_granularity — tratar como padrão.
    if ((routine.git_granularity ?? 'end_of_run') === 'per_file' && !batchStopRequests.has(runId)) {
      await autoCommitBatch(project, `rotina "${routine.name}" · ${fileName}`, runId);
    }
  }

  async function executeBatchRun(runId: string): Promise<void> {
    const run = store.getBatchRun(runId);
    if (!run) return;
    const routine = store.getRoutine(run.routine_id);
    const project = store.getProject(run.project_id);
    if (!routine || !project) {
      store.updateBatchRun(runId, {
        status: 'cancelled',
        finished_at: new Date().toISOString(),
        summary: 'Rotina ou projeto não existe mais.',
      });
      return;
    }
    const template =
      routine.action.kind === 'prompt_template'
        ? store.listPromptTemplates().find((t) => t.template_id === (routine.action as { template_id: string }).template_id) ?? null
        : null;

    /**
     * Invariante §5.2 ("jamais envia dado para fora por mudança ambiental") aplicada ao caso
     * em que o ambiente PODE mudar: a custódia de um servidor OpenAI-compat é declarada pelo
     * usuário e pode ser reeditada, e o provedor pode ter sido desabilitado, removido ou
     * suspenso por troca de certificado entre a criação da rotina e este run — que talvez
     * seja um run agendado das 02:00. Barrar aqui custa uma checagem; não barrar custa o
     * lote inteiro saindo por um caminho que ninguém autorizou.
     */
    if ((routine.inference_path ?? null) === 'openai_compat') {
      const zone = providers.zoneForModel(routine.model ?? '');
      const zones = effectiveAllowedZones([project.secrecy_profile]);
      if (zone === null || !zones.includes(zone)) {
        const reason =
          zone === null
            ? 'o servidor OpenAI-compat da rotina não está utilizável (removido, desabilitado ou suspenso por troca de certificado)'
            : `a custódia declarada do servidor ("${zone}") não é mais permitida pelo sigilo do projeto`;
        store.updateBatchRun(runId, {
          status: 'cancelled',
          finished_at: new Date().toISOString(),
          summary: `Execução não iniciada: ${reason}.`,
        });
        store.pushAudit(
          'routine.run',
          `Rotina "${routine.name}" NÃO executada: ${reason}`,
          'warning',
          { project_id: routine.project_id },
        );
        if (shouldNotifyRun(run)) {
          notifyRoutine(routine.name, { kind: 'finished', failed: 1, summary: `não executada — ${reason}` });
        }
        return;
      }
    }

    // Paralelismo congelado na confirmação do disparo (o usuário autorizou ESTE ritmo);
    // runs criados antes do campo existir caem em 1 pelo `effectiveConcurrency`.
    const limit = effectiveConcurrency(run.max_concurrency);
    const queue = store.listBatchRunItems(runId).filter((i) => i.status === 'pending');
    const state: BatchRunState = { gatedSessions: new Set(), activeSessions: new Set() };
    batchRunState.set(runId, state);

    try {
      await runWithConcurrency(queue, limit, (item) => runBatchItem({ runId, item, routine, project, template, state }), {
        shouldStop: () => batchStopRequests.has(runId),
      });
    } finally {
      batchRunState.delete(runId);
    }

    if (batchStopRequests.has(runId)) {
      batchStopRequests.delete(runId);
      store.updateBatchRun(runId, { status: 'paused' });
      store.pushAudit(
        'routine.pause',
        `Execução da rotina "${routine.name}" pausada pelo usuário`,
        'notice',
        { project_id: routine.project_id },
      );
      return;
    }

    const items = store.listBatchRunItems(runId);
    const ok = items.filter((i) => i.status === 'succeeded').length;
    const failed = items.filter((i) => i.status === 'failed').length;
    const skipped = items.filter((i) => i.status === 'skipped').length;
    const parts = [`${ok} ok`];
    if (failed > 0) parts.push(`${failed} erro(s)`);
    if (skipped > 0) parts.push(`${skipped} pulado(s)`);

    // Granularidade "commit único ao final": commita tudo o que a execução deixou na árvore.
    if ((routine.git_granularity ?? 'end_of_run') === 'end_of_run') {
      await autoCommitBatch(project, `rotina "${routine.name}" (${parts.join(', ')})`, runId);
    }

    // Modo saída em arquivo: uma sessão-resumo sintética registra a execução
    // (prompt ilustrativo + resposta listando os arquivos gerados; zero tokens).
    let summarySessionId: string | null = null;
    if (routine.output && (ok > 0 || failed > 0)) {
      try {
        const actionLabel =
          routine.action.kind === 'prompt_template'
            ? `template "${template?.title ?? routine.action.template_id}"`
            : 'tarefa de persona';
        const texts = buildBatchSummaryTexts(routine.name, actionLabel, run.input, items, routine.output);
        const summaryPath = routine.inference_path ?? pathForRoute(routine.inference_route);
        const summarySession = store.createSession({
          title: `Rotina "${routine.name}" — resumo da execução`,
          project_id: project.project_id,
          model: routine.model ?? undefined,
          provider: providerForPath(summaryPath),
          inference_policy: routine.inference_route,
          inference_path: summaryPath,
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
      } catch {
        /* resumo é conveniência — nunca derruba o run */
      }
    }

    store.updateBatchRun(runId, {
      status: failed > 0 ? 'completed_with_errors' : 'succeeded',
      finished_at: new Date().toISOString(),
      summary: parts.join(' · '),
      summary_session_id: summarySessionId,
    });
    store.pushAudit(
      'routine.finish',
      `Rotina "${routine.name}" concluída: ${parts.join(' · ')} (${items.length} item(ns))`,
      failed > 0 ? 'warning' : 'notice',
      { project_id: routine.project_id },
    );
    if (shouldNotifyRun(run)) {
      notifyRoutine(routine.name, { kind: 'finished', failed, summary: parts.join(' · ') });
    }
  }

  /**
   * F8 no caminho de instalação: escaneia o manifesto de um pacote já materializado e
   * **lança** se a política bloquear — o store desfaz a instalação inteira ao ver o
   * throw, então um pacote recusado nunca chega ao disco gerenciado.
   *
   * Vale para instalação direta e para cada pacote de um bundle F9, que é justamente o
   * caminho que tornou fácil receber pacote de terceiros.
   */
  function gatePackageManifest(dir: string, label: string, kindLabel: string): PromptInjectionScanResult | null {
    const mode = loadSettings().promptInjectionMode ?? DEFAULT_PROMPT_INJECTION_MODE;
    const scan = scanPackageManifest(dir, label, mode);
    if (!scan) return null;

    if (scan.blocked) {
      store.pushAudit(
        'prompt_injection.block',
        `${kindLabel} recusada na instalação — prompt injection no manifesto de "${label}" (risco ${scan.risk}: ${summarizeFindings(scan)})`,
        'warning',
      );
      throw new PackageRejected(
        `${kindLabel} recusada: o manifesto contém instruções típicas de prompt injection ` +
          `(risco ${scan.risk}). Achados: ${summarizeFindings(scan)}. ` +
          'O texto do manifesto chega ao modelo, então o pacote não foi instalado. ' +
          'Revise a origem; para instalar mesmo assim, ajuste a checagem em Configurações.',
      );
    }
    if (scan.risk === 'medium' || scan.risk === 'high') {
      store.pushAudit(
        'prompt_injection.warn',
        `${kindLabel} instalada com aviso — manifesto de "${label}" (risco ${scan.risk}: ${summarizeFindings(scan)})`,
        'warning',
      );
    }
    return scan;
  }

  /* ── pacote de recursos (F9 fases 2–4) ───────────────────────────────────────
   * Orquestração sobre os installers existentes. O artefato em si é
   * responsabilidade de `packages/project-store/src/resource-bundle.ts`.
   */

  /** Traduz os pacotes selecionados para as fontes que o montador do bundle espera. */
  function bundlePackageSources(
    ids: string[],
    packages: { id: string; name: string; version: string; install_path: string; hash?: string }[],
    kindLabel: string,
  ): BundlePackageSource[] {
    return ids.map((id) => {
      const pkg = packages.find((p) => p.id === id);
      if (!pkg) throw new Error(`${kindLabel} não encontrada para exportação: ${id}`);
      return {
        id: pkg.id,
        name: pkg.name,
        version: pkg.version,
        dir: pkg.install_path,
        content_hash: pkg.hash || hashPackageDir(pkg.install_path),
      };
    });
  }

  /**
   * F19 Fase 3 — mesmo gate do manifesto de pacote, aplicado ao sumário de uma wiki que
   * chega por pacote. O sumário é lido pelo agente para navegar a wiki, ou seja, é texto de
   * terceiro que alcança o modelo sem o usuário ter aberto nada. Bloquear aqui desfaz a
   * instalação daquela wiki (o `validate` do importador roda antes de efetivar).
   */
  function gateKnowledgeBundle(dir: string, entryFile: string | undefined, label: string): void {
    const mode = loadSettings().promptInjectionMode ?? DEFAULT_PROMPT_INJECTION_MODE;
    const scan = scanKnowledgeBundle(dir, entryFile, label, mode);
    if (!scan) return;
    if (scan.blocked) {
      store.pushAudit(
        'prompt_injection.block',
        `Wiki recusada na importação — prompt injection no sumário de "${label}" (risco ${scan.risk}: ${summarizeFindings(scan)})`,
        'warning',
      );
      throw new PackageRejected(
        `Wiki recusada: o sumário contém instruções típicas de prompt injection ` +
          `(risco ${scan.risk}). Achados: ${summarizeFindings(scan)}. ` +
          'O sumário chega ao modelo quando a wiki entra no turno, então ela não foi instalada. ' +
          'Revise a origem; para instalar mesmo assim, ajuste a checagem em Configurações.',
      );
    }
    if (scan.risk === 'medium' || scan.risk === 'high') {
      store.pushAudit(
        'prompt_injection.warn',
        `Wiki instalada com aviso — sumário de "${label}" (risco ${scan.risk}: ${summarizeFindings(scan)})`,
        'warning',
      );
    }
  }

  /** Pasta de conhecimento do Workspace ativo — raiz de toda wiki de ambiente. */
  function activeKnowledgeRoot(): string {
    return workspaceKnowledgeDir(store.activeWorkspaceId(), dataDir());
  }

  /**
   * `store` acrescido das operações de wiki que o import de pacote precisa (F19 Fase 3).
   *
   * A cópia dos arquivos é feita aqui porque a raiz de conhecimento do Workspace é
   * conhecida do backend, não do `JsonStore`; o **registro** delega a
   * `registerKnowledgeBundleSync`, para não existir um segundo caminho de validação OKF.
   */
  function bundleStore(): BundleResourceStore {
    return {
      // Delegação explícita, e não herança/spread: os métodos do `JsonStore` escrevem em
      // `this.state`, então um objeto que apenas os herda passaria a ter estado próprio e
      // as gravações não chegariam ao store real.
      listPersonas: () => store.listPersonas(),
      listPromptTemplates: () => store.listPromptTemplates(),
      listSkillPackages: () => store.listSkillPackages(),
      listToolPackages: () => store.listToolPackages(),
      savePersona: (input) => store.savePersona(input),
      savePromptTemplate: (input) => store.savePromptTemplate(input),
      skillDirNames: () => store.skillDirNames(),
      toolDirNames: () => store.toolDirNames(),
      installSkillPackageFromDir: (srcDir, destName, options) =>
        store.installSkillPackageFromDir(srcDir, destName, options),
      installToolPackageFromDir: (srcDir, destName, options) =>
        store.installToolPackageFromDir(srcDir, destName, options),

      listWorkspaceKnowledge: () =>
        store.listWorkspaceKnowledgeBundles().map((b) => ({
          bundle_id: b.bundle_id,
          name: b.name,
          root_path: b.root_path,
        })),

      knowledgeDirNames: () => {
        try {
          return readdirSync(activeKnowledgeRoot(), { withFileTypes: true })
            .filter((e) => e.isDirectory())
            .map((e) => e.name);
        } catch {
          return [];
        }
      },

      installWorkspaceKnowledgeFromDir: (srcDir, destName, options) => {
        const safe = sanitizeSkillDirName(destName);
        const root = activeKnowledgeRoot();
        const dest = joinPath(root, safe);
        // Uma wiki já registrada nesta pasta precisa sair do registro antes: o registro
        // recusa duas wikis no mesmo caminho relativo, e sobrescrever os arquivos deixando
        // o registro velho apontando para eles seria registrar conteúdo que ninguém revisou.
        const existing = store
          .listWorkspaceKnowledgeBundles()
          .find((b) => b.root_relative_path === safe);
        if (existsSync(dest)) {
          if (!options.overwrite) throw new Error(`Já existe uma wiki na pasta "${safe}".`);
          rmSync(dest, { recursive: true, force: true });
        }
        mkdirSync(root, { recursive: true });
        cpSync(srcDir, dest, { recursive: true });
        try {
          options.validate?.(dest);
        } catch (err) {
          rmSync(dest, { recursive: true, force: true });
          throw err;
        }
        if (existing) store.removeKnowledgeBundle(existing.bundle_id);
        try {
          return registerKnowledgeBundleSync({
            workspace_id: store.activeWorkspaceId(),
            root_relative_path: safe,
            name: options.name,
            entry_file: options.entry_file,
          });
        } catch (err) {
          // Registro recusado (sem sumário OKF, por exemplo) não deixa pasta órfã na raiz
          // de conhecimento — ela apareceria no catálogo do ambiente sem nunca ter entrado.
          rmSync(dest, { recursive: true, force: true });
          throw err;
        }
      },
    };
  }

  const backend: Backend = {
    async getSystemStatus(): Promise<SystemStatus> {
      void ensureServer();
      const [sec, providerStatuses] = await Promise.all([
        ollama.validateSecurity(),
        providers.statuses().catch(() => [] as ProviderStatus[]),
      ]);
      const pingPi = await probePi();
      const srv = server.status();
      return {
        node: {
          state: !srv.configured ? 'unconfigured' : srv.connected ? 'active' : 'degraded',
          node_id: srv.node_id,
          detail: srv.configured ? (srv.connected ? `Registrado · ${srv.node_id}` : 'Aguardando servidor') : 'Modo somente-local (sem servidor)',
        },
        server: {
          state: !srv.configured ? 'unconfigured' : srv.connected ? 'active' : 'disconnected',
          url: srv.url,
          detail: srv.detail,
          node_token_configured: srv.node_token_configured,
          admin_token_configured: srv.admin_token_configured,
        },
        ollama: { state: sec.safe_to_use ? 'active' : 'degraded', secure: sec.safe_to_use, detail: sec.safe_to_use ? `${sec.ollama_url} · ${models.filter((m) => m.runtime === 'ollama').length} modelos · origem verificada` : `Inseguro: ${sec.warnings.join(', ') || 'verifique o runtime'}` },
        providers: providerStatuses,
        pi: { state: pingPi ? 'active' : 'unavailable', detail: pingPi ? `Harness Pi disponível (${pi.commandLabel()})` : 'Runtime do Pi embutido indisponível — chat básico' },
        offline: srv.configured ? !srv.connected : true,
      };
    },
    async listModels(): Promise<ModelEndpoint[]> {
      void ensureServer();
      const local = await ensureModels();
      const piModels = await pi.listProviderModels();
      return [...local, ...server.serverModels(), ...piModels];
    },
    async refreshModels(): Promise<ModelEndpoint[]> {
      store.pushAudit('model.inventory', 'Inventário atualizado', 'info');
      await ensureServer();
      const local = await ensureModels(true);
      await server.refreshCatalog();
      if (server.isConfigured()) {
        const count = server.serverModels().length;
        const catalogErr = server.catalogStatus();
        store.pushAudit(
          'model.inventory',
          count > 0
            ? `PLEIADES Server: ${count} modelo(s) no catálogo`
            : `PLEIADES Server: catálogo vazio${catalogErr ? ` — ${catalogErr}` : ` (${server.status().detail})`}`,
          count > 0 ? 'info' : 'warning',
        );
      }
      const piModels = await pi.listProviderModels(true);
      return [...local, ...server.serverModels(), ...piModels];
    },

    async checkPiUpdate(): Promise<PiRuntimeUpdateInfo> {
      return checkPiRuntimeUpdate();
    },
    async applyPiUpdate(version?: string | null): Promise<PiRuntimeUpdateInfo> {
      try {
        const info = await applyPiRuntimeUpdate(version);
        pi.refreshRuntime();
        store.pushAudit('pi.update', `Runtime Pi atualizado para v${info.activeVersion} (${info.activeSource})`, 'notice');
        // Repovoa o inventário com o catálogo da versão nova em segundo plano.
        void pi.listProviderModels(true).catch(() => undefined);
        return info;
      } catch (err) {
        store.pushAudit('pi.update', `Falha ao atualizar o runtime Pi: ${(err as Error).message}`, 'warning');
        throw err;
      }
    },
    /**
     * F18 — leitura pura: consulta metadados (registro npm, `ls-remote`, hash local) e não
     * toca em disco nem gera `AuditEvent`. Auditar cada verificação encheria a trilha de
     * ruído; quem audita são as atualizações de fato (`skill.update`, `pi.update`).
     */
    async checkResourceUpdates(): Promise<ResourceUpdatesReport> {
      return buildUpdatesReport(store.listSkillPackages(), checkPiRuntimeUpdate);
    },

    async revertPiUpdate(): Promise<PiRuntimeUpdateInfo> {
      const info = await revertPiRuntimeUpdate();
      pi.refreshRuntime();
      store.pushAudit(
        'pi.update',
        `Runtime Pi revertido para ${info.activeVersion ? `v${info.activeVersion}` : 'a versão embutida'} (${info.activeSource})`,
        'notice',
      );
      void pi.listProviderModels(true).catch(() => undefined);
      return info;
    },

    async getSettings(): Promise<AppSettings> {
      return appSettings();
    },
    async saveSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
      const next: Partial<HarnessSettings> = {};
      if (patch.piTimeoutSeconds !== undefined) {
        next.piTimeoutSeconds = Math.min(
          MAX_PI_TIMEOUT_SECONDS,
          Math.max(MIN_PI_TIMEOUT_SECONDS, Math.round(patch.piTimeoutSeconds)),
        );
      }
      if (patch.analysisRowLimit !== undefined) {
        next.analysisRowLimit = Math.min(
          MAX_ANALYSIS_ROW_LIMIT,
          Math.max(MIN_ANALYSIS_ROW_LIMIT, Math.round(patch.analysisRowLimit)),
        );
      }
      if (patch.analysisSampleLimit !== undefined) {
        next.analysisSampleLimit = Math.min(
          MAX_ANALYSIS_SAMPLE_LIMIT,
          Math.max(MIN_ANALYSIS_SAMPLE_LIMIT, Math.round(patch.analysisSampleLimit)),
        );
      }
      if (patch.analysisTimeoutSeconds !== undefined) {
        next.analysisTimeoutSeconds = Math.min(
          MAX_ANALYSIS_TIMEOUT_SECONDS,
          Math.max(MIN_ANALYSIS_TIMEOUT_SECONDS, Math.round(patch.analysisTimeoutSeconds)),
        );
      }
      if (patch.promptInjectionMode !== undefined) {
        if (!isPromptInjectionMode(patch.promptInjectionMode)) {
          throw new Error(`Modo de checagem contra prompt injection inválido: ${String(patch.promptInjectionMode)}`);
        }
        next.promptInjectionMode = patch.promptInjectionMode;
      }
      const merged = saveSettings(next);
      if (next.promptInjectionMode !== undefined) {
        const label =
          next.promptInjectionMode === 'block_high'
            ? 'bloquear alto risco'
            : next.promptInjectionMode === 'warn'
              ? 'avisar'
              : 'desligada (exceto contextos sigilosos)';
        store.pushAudit('settings.update', `Checagem contra prompt injection: ${label}`, 'info');
      }
      store.pushAudit('settings.update', `Timeout do Pi: ${merged.piTimeoutSeconds ?? DEFAULT_PI_TIMEOUT_SECONDS}s`, 'info');
      return appSettings();
    },
    async setOpenRouterKey(key: string | null): Promise<AppSettings> {
      return this.setProviderKey('openrouter', key);
    },
    async setProviderKey(providerId: string, key: string | null): Promise<AppSettings> {
      if (!PROVIDER_KEY_IDS.includes(providerId as never)) {
        throw new Error(`Provedor não suportado: ${providerId}`);
      }
      setProviderKey(providerId, key);
      const configured = isProviderKeyConfigured(providerId);
      const label = PROVIDER_KEY_OPTIONS.find((p) => p.id === providerId)?.label ?? providerId;
      // Models are cached; drop the cache so the provider catalog (dis)appears on next list.
      void pi.listProviderModels(true).catch(() => undefined);
      store.pushAudit('settings.update', `Chave ${label} ${configured ? 'configurada' : 'removida'}.`, 'info');
      return appSettings();
    },
    async saveServerConfig(apiUrl: string, nodeToken: string, adminToken: string): Promise<void> {
      server.configure(apiUrl.trim(), nodeToken.trim(), adminToken.trim());
      serverKicked = false;
      void ensureServer();
      store.pushAudit('settings.update', `Servidor PLEIADES reconfigurado: ${apiUrl.trim()}`, 'info');
    },
    async testServerConnection(apiUrl: string): Promise<{ ok: boolean; detail: string }> {
      return pingHealth(apiUrl.trim());
    },
    /* F16 — CRUD de provedores OpenAI-compat. Nenhum segredo sai daqui. */
    async listProviders(): Promise<OpenAiProviderView[]> {
      return providers.list().map(toProviderView);
    },
    async saveProvider(input: OpenAiProviderInput, apiKey: string | null): Promise<OpenAiProviderView[]> {
      const now = new Date().toISOString();
      const id = input.id.trim() || newProviderId(input.label);
      const existing = providers.find(id);
      const invalid = validateZoneDeclaration(input.base_url.trim(), input.trust_zone);
      if (invalid) throw new Error(invalid);
      providers.save(
        {
          id,
          label: input.label.trim(),
          baseUrl: input.base_url.trim(),
          trustZone: input.trust_zone,
          enabled: input.enabled,
          runtime: input.runtime,
          // PEM/fingerprint null mantêm o que já estava fixado (edição não desfaz a pinagem).
          tlsCertPem: input.tls_cert_pem ?? existing?.tlsCertPem ?? null,
          tlsFingerprint: input.tls_fingerprint ?? existing?.tlsFingerprint ?? null,
          // Reconfigurar é a reconfirmação que o §6.3 pede: limpa a suspensão.
          suspendedReason: null,
          declaredAt: existing?.declaredAt ?? now,
          declaredZoneHistory: existing?.declaredZoneHistory ?? [{ zone: input.trust_zone, at: now }],
        },
        apiKey,
      );
      await ensureModels(true);
      return providers.list().map(toProviderView);
    },
    async removeProvider(providerId: string): Promise<OpenAiProviderView[]> {
      providers.remove(providerId);
      await ensureModels(true);
      return providers.list().map(toProviderView);
    },
    async testProvider(input: OpenAiProviderInput, apiKey: string | null): Promise<{ ok: boolean; detail: string }> {
      const id = input.id.trim() || 'candidato';
      const existing = providers.find(id);
      return providers.test(
        {
          id,
          label: input.label.trim() || 'Provedor',
          baseUrl: input.base_url.trim(),
          trustZone: input.trust_zone,
          enabled: true,
          runtime: input.runtime,
          tlsCertPem: input.tls_cert_pem ?? existing?.tlsCertPem ?? null,
          tlsFingerprint: input.tls_fingerprint ?? existing?.tlsFingerprint ?? null,
        },
        apiKey,
      );
    },
    async inspectProviderCertificate(baseUrl: string): Promise<CertificateInfo> {
      return providers.inspectCertificate(baseUrl.trim());
    },
    async resumeProvider(providerId: string, tlsCertPem: string | null, tlsFingerprint: string | null): Promise<OpenAiProviderView[]> {
      providers.resume(providerId, tlsCertPem, tlsFingerprint);
      await ensureModels(true);
      return providers.list().map(toProviderView);
    },
    async reconnectServer(): Promise<void> {
      serverKicked = false;
      await ensureServer();
      const st = server.status();
      store.pushAudit('settings.update', `Reconexão ao PLEIADES Server: ${st.detail}`, st.connected ? 'info' : 'warning');
    },

    async getGlobalInstructions(): Promise<string> {
      return readGlobalInstructions();
    },
    async saveGlobalInstructions(text: string): Promise<void> {
      writeGlobalInstructions(text);
      store.pushAudit('settings.update', 'Instruções globais (AGENTS.md) atualizadas', 'info');
    },
    async getProjectInstructions(projectId: string): Promise<string> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');
      return readProjectInstructions(project.root_path);
    },
    async saveProjectInstructions(projectId: string, text: string): Promise<void> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');
      writeProjectInstructions(project.root_path, text);
      store.pushAudit('settings.update', `Instruções do projeto "${project.name}" atualizadas`, 'info', {
        project_id: project.project_id,
      });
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
    async createProject(input: CreateProjectInput): Promise<Project> {
      return store.createProject(input);
    },
    async updateProject(id: string, patch: Partial<Project>): Promise<Project> {
      return store.updateProject(id, patch);
    },
    async deleteProject(id: string): Promise<void> {
      store.deleteProject(id);
    },

    async inspectProjectMove(projectId: string, destPath: string): Promise<ProjectMoveCheck> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');
      return projectMoveCheck(project, destPath);
    },

    /**
     * A ordem é deliberada: vistoria → bytes → registro. Se a vistoria reprova, nada foi
     * tocado; se o move falha, ele mesmo garante que o caso continua inteiro na origem e o
     * registro segue apontando para lá. O registro só muda depois que os arquivos chegaram.
     */
    async moveProject(projectId: string, destPath: string): Promise<ProjectMoveResult> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');

      const check = projectMoveCheck(project, destPath);
      if (!check.ok) throw new Error(check.blockers.join(' '));

      const outcome = moveProjectTree(check.source_path, check.dest_path);
      const registry = applyProjectMoveToStore(store, projectId, check.dest_path);
      const warnings = [...outcome.warnings];

      // As views do DuckDB guardam o caminho absoluto do arquivo — sem recriá-las, a aba
      // Dados continuaria consultando a pasta antiga (que não existe mais). Não é fatal:
      // a fonte segue registrada e o usuário pode reatualizá-la pela própria aba.
      let refreshed = 0;
      for (const source of store.listDataSources(projectId)) {
        try {
          store.updateDataSource(await refreshView(source, check.dest_path));
          refreshed++;
        } catch (err) {
          warnings.push(`A fonte de dados "${source.relative_path}" não recarregou: ${(err as Error).message}`);
        }
      }

      store.pushAudit(
        'project.move',
        `Projeto "${project.name}" movido de ${check.source_path} para ${check.dest_path} (${outcome.strategy === 'copy' ? 'cópia entre volumes' : 'renomeação'}).`,
        'notice',
        { project_id: projectId },
      );

      return {
        project: registry.project,
        strategy: outcome.strategy,
        knowledge_bundles: registry.knowledgeBundles,
        data_sources_refreshed: refreshed,
        warnings,
      };
    },

    async getGitState(projectId: string): Promise<GitProjectState | null> {
      const project = store.getProject(projectId);
      if (!project) return null;
      try {
        return await getGitState(projectId, project.root_path, project.git_policy);
      } catch {
        return null;
      }
    },
    async gitInit(projectId: string): Promise<GitProjectState | null> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');
      await initRepo(project.root_path);
      store.pushAudit('git.init', `Repositório Git inicializado em "${project.name}"`, 'notice', {
        project_id: project.project_id,
      });
      return getGitState(projectId, project.root_path, project.git_policy);
    },
    async gitCommit(projectId: string, message?: string): Promise<GitCommitResult> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');
      const msg = message?.trim() || `pleiades: alterações do projeto ${project.name}`;
      const result = await commitProjectTree(project, msg);
      store.pushAudit('git.commit', `Commit ${result.hash} (${result.files} arquivo(s)) em "${project.name}"`, 'notice', {
        project_id: project.project_id,
      });
      return result;
    },
    async generateMethodAnnex(
      projectId: string,
      options?: { detail?: 'summary' | 'transcript' },
    ): Promise<{ relative_path: string; markdown: string }> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado');
      const generatedAt = new Date().toISOString();
      const markdown = buildMethodAnnex({
        project,
        sessions: store
          .listSessions()
          .filter((s) => s.project_id === projectId)
          .map((session) => ({ session, messages: store.getMessages(session.session_id) })),
        dataSources: store.listDataSources(projectId),
        // A trilha do caso, não a da máquina: o Anexo é peça pericial de UM projeto.
        audit: store.listAuditEvents({ project_id: projectId }),
        git: await getGitState(project.project_id, project.root_path, project.git_policy).catch(() => null),
        generatedAt,
        detail: options?.detail,
      });
      const relative_path = methodAnnexFilename(generatedAt);
      writeWorkspaceFile(project.root_path, relative_path, markdown);
      store.pushAudit(
        'annex.generate',
        `Anexo de Método gerado em ${relative_path} ("${project.name}", nível ${options?.detail === 'transcript' ? 'com transcrição' : 'resumido'})`,
        'notice',
        { project_id: project.project_id },
      );
      return { relative_path, markdown };
    },
    async listWorkspaceFiles(projectId: string): Promise<WorkspaceFile[]> {
      const project = store.getProject(projectId);
      if (!project) return [];
      try {
        return listWorkspaceFiles(project.root_path);
      } catch {
        return [];
      }
    },
    async searchWorkspaceFiles(projectId: string, query: string): Promise<WorkspaceFile[]> {
      const project = store.getProject(projectId);
      if (!project) return [];
      try {
        return searchWorkspaceFiles(project.root_path, query);
      } catch {
        return [];
      }
    },
    async readWorkspaceFile(projectId: string, relativePath: string): Promise<WorkspaceFileContent> {
      const project = store.getProject(projectId);
      if (!project) return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Projeto não encontrado.' };
      return readMention(project.root_path, relativePath);
    },

    async listSessions(): Promise<Session[]> {
      return store.listSessions();
    },
    async getSession(sessionId: string): Promise<Session | null> {
      return store.getSession(sessionId);
    },
    async createSession(input): Promise<Session> {
      await ensureModels();
      // For projects (or sessions) that route through Pi subscriptions, default to the first
      // model actually available in the live subscription list — never a hardcoded id that
      // might not exist in the user's account (e.g. an Anthropic model when they only have OpenAI).
      if (!input.model) {
        const project = input.project_id ? store.getProject(input.project_id) : undefined;
        const usesPi =
          input.provider === 'pi_authenticated_provider' ||
          input.inference_policy === 'pi_authenticated_providers_allowed' ||
          project?.default_provider === 'pi_authenticated_provider' ||
          project?.secrecy_profile === 'pi_subscriptions_allowed';
        if (usesPi) {
          const piModels = await pi.listProviderModels();
          const stored = project?.default_model;
          const storedValid = stored && piModels.some((m) => m.model_id === stored && m.available);
          const chosen = storedValid
            ? piModels.find((m) => m.model_id === stored)!
            : piModels.find((m) => m.available) ?? piModels[0];
          if (chosen) {
            input = {
              ...input,
              model: chosen.model_id,
              provider: 'pi_authenticated_provider',
              inference_policy: 'pi_authenticated_providers_allowed',
              inference_path: 'pi_provider',
            };
            // Repair a stale project default that no longer matches the live subscription.
            if (project && !storedValid && project.default_model !== chosen.model_id) {
              store.updateProject(project.project_id, { default_model: chosen.model_id });
            }
          }
        }
      }
      return store.createSession(input);
    },
    async updateSession(sessionId, patch): Promise<Session> {
      return store.updateSession(sessionId, patch);
    },
    async deleteSession(sessionId): Promise<void> {
      const session = store.getSession(sessionId);
      store.deleteSession(sessionId);
      // Higiene: o dir por sessão da avulsa (anexos + imagens coladas) morre com a sessão.
      if (session && !session.project_id) {
        try {
          rmSync(joinPath(standaloneLegacyRoot(), sessionId), { recursive: true, force: true });
        } catch {
          /* best-effort */
        }
      }
    },

    async getMessages(sessionId): Promise<ChatMessage[]> {
      return store.getMessages(sessionId);
    },
    async deleteMessagesFrom(sessionId, messageId): Promise<ChatMessage[]> {
      const remaining = store.deleteMessagesFrom(sessionId, messageId);
      store.pushAudit('session.truncate', 'Mensagens removidas a partir de um ponto da conversa', 'notice', {
        session_id: sessionId,
      });
      return remaining;
    },
    async sendMessage(input: SendMessageInput): Promise<void> {
      const session = store.getSession(input.session_id);
      if (!session) throw new Error('session not found');
      const images = input.images ?? [];
      store.appendMessage({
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
      });
      if (images.length > 0) {
        // Enviadas de fato: não são mais candidatas a descarte pelo chip do Composer.
        for (const img of images) pastedImageAbsPaths.delete(img.image_id);
        store.pushAudit(
          'image.send',
          `${images.length} imagem(ns) colada(s) enviada(s) no turno (rota ${session.inference_path})`,
          'info',
          { session_id: session.session_id },
        );
      }
      void runInference(session, input);
    },

    async savePastedImage(sessionId: string, bytesBase64: string, mimeType: string): Promise<ImageAttachment> {
      const session = store.getSession(sessionId);
      if (!session) throw new Error('Conversa não encontrada.');
      const mime = ImageAttachmentMime.safeParse(mimeType.toLowerCase() === 'image/jpg' ? 'image/jpeg' : mimeType.toLowerCase());
      if (!mime.success) {
        throw new Error(`Formato de imagem não suportado: ${mimeType}. Use PNG, JPEG, WebP ou GIF.`);
      }
      const bytes = Buffer.from(bytesBase64, 'base64');
      if (bytes.length === 0) throw new Error('A imagem colada está vazia.');
      if (bytes.length > IMAGE_ATTACHMENT_MAX_BYTES) {
        const mb = (bytes.length / (1024 * 1024)).toFixed(1);
        const maxMb = Math.round(IMAGE_ATTACHMENT_MAX_BYTES / (1024 * 1024));
        throw new Error(`Imagem de ${mb} MB excede o limite de ${maxMb} MB por imagem colada.`);
      }
      const { baseDir, relDir } = pastedImageBase(session);
      const image_id = uid('img');
      const fileName = `${image_id}.${IMAGE_EXT_BY_MIME[mime.data]}`;
      const dir = joinPath(baseDir, relDir);
      mkdirSync(dir, { recursive: true });
      const abs = joinPath(dir, fileName);
      writeFileSync(abs, bytes);
      pastedImageAbsPaths.set(image_id, abs);
      const relative_path = `${relDir.split('\\').join('/')}/${fileName}`;
      store.pushAudit('image.paste', `Imagem colada gravada em ${relative_path} (${bytes.length} bytes)`, 'info', {
        session_id: sessionId,
      });
      return {
        image_id,
        relative_path,
        mime_type: mime.data,
        width: null,
        height: null,
        size_bytes: bytes.length,
        source: 'clipboard',
        created_at: new Date().toISOString(),
      };
    },

    async importAttachedFiles(sessionId: string, absolutePaths: string[]): Promise<FileMention[]> {
      const session = store.getSession(sessionId);
      if (!session) throw new Error('Conversa não encontrada.');
      if (session.project_id) {
        throw new Error('Conversas de projeto anexam arquivos do próprio workspace (botões @/+).');
      }
      const sessionDir = standaloneSessionDir(sessionId);
      const destDir = joinPath(sessionDir, ATTACHMENTS_DIRNAME);
      mkdirSync(destDir, { recursive: true });
      const out: FileMention[] = [];
      for (const abs of absolutePaths) {
        const stat = statSync(abs);
        if (!stat.isFile()) throw new Error(`"${basename(abs)}" não é um arquivo.`);
        if (stat.size > ATTACHED_FILE_MAX_BYTES) {
          const mb = (stat.size / (1024 * 1024)).toFixed(1);
          const maxMb = Math.round(ATTACHED_FILE_MAX_BYTES / (1024 * 1024));
          throw new Error(`"${basename(abs)}" tem ${mb} MB — o limite por anexo é ${maxMb} MB.`);
        }
        // Colisão de nome: sufixo incremental antes da extensão ("relatorio (2).pdf").
        const safe = sanitizeAttachmentName(basename(abs));
        const ext = extname(safe);
        const stem = ext ? safe.slice(0, -ext.length) : safe;
        let fileName = safe;
        for (let i = 2; existsSync(joinPath(destDir, fileName)); i += 1) {
          fileName = `${stem} (${i})${ext}`;
        }
        copyFileSync(abs, joinPath(destDir, fileName));
        const bytes = readFileSync(joinPath(destDir, fileName));
        const relative_path = `${ATTACHMENTS_DIRNAME}/${fileName}`;
        store.pushAudit(
          'attachment.import',
          `Arquivo "${fileName}" copiado para a conversa avulsa (${stat.size} bytes)`,
          'info',
          { session_id: sessionId },
        );
        out.push({
          file_id: uid('att'),
          label: `@${fileName}`,
          relative_path,
          hash: sha256Hex(bytes.toString('base64')),
          size_bytes: stat.size,
          attach: true,
        });
      }
      return out;
    },

    async discardPastedImage(imageId: string, origin?: { session_id: string; relative_path: string }): Promise<void> {
      let abs = pastedImageAbsPaths.get(imageId);
      pastedImageAbsPaths.delete(imageId);
      if (!abs && origin) {
        // Rascunho restaurado após reinício: o mapa em memória não tem o path — resolve
        // pelo mesmo esquema (e validações) do readPastedImage.
        const session = store.getSession(origin.session_id);
        const rel = origin.relative_path;
        if (session && rel.trim() && !rel.includes('\0')) {
          for (const baseDir of pastedImageBaseDirs(session)) {
            const base = resolvePath(baseDir);
            const target = resolvePath(base, rel);
            const relCheck = relativePathFs(base, target);
            if (relCheck && !relCheck.startsWith('..') && !isAbsolute(relCheck) && existsSync(target)) {
              abs = target;
              break;
            }
          }
        }
      }
      if (!abs) return;
      try {
        unlinkSync(abs);
        store.pushAudit('image.discard', `Imagem colada descartada antes do envio (${imageId})`, 'info', {
          session_id: origin?.session_id ?? null,
        });
      } catch {
        /* já removida/inacessível — descarte é best-effort */
      }
    },

    async readPastedImage(sessionId: string, relativePath: string): Promise<string | null> {
      const session = store.getSession(sessionId);
      if (!session) return null;
      if (!relativePath.trim() || relativePath.includes('\0')) return null;
      for (const baseDir of pastedImageBaseDirs(session)) {
        const base = resolvePath(baseDir);
        const target = resolvePath(base, relativePath);
        const rel = relativePathFs(base, target);
        if (!rel || rel.startsWith('..') || isAbsolute(rel)) continue;
        const ext = target.slice(target.lastIndexOf('.') + 1).toLowerCase();
        const mime = IMAGE_MIME_BY_EXT[ext];
        if (!mime) return null;
        try {
          return `data:${mime};base64,${readFileSync(target).toString('base64')}`;
        } catch {
          /* não está nesta base — tenta a próxima (legado) */
        }
      }
      return null;
    },

    async stopGeneration(sessionId: string): Promise<void> {
      activeStops.get(sessionId)?.();
    },

    // F5 — resumo de transição: gera o resumo pela rota da própria sessão, cria a nova
    // sessão herdando projeto/persona/modelo/políticas e vincula as duas (linear).
    async summarizeAndContinue(sessionId: string): Promise<{ from: Session; to: Session }> {
      const session = store.getSession(sessionId);
      if (!session) throw new Error('Conversa não encontrada.');
      const history = store.getMessages(sessionId);
      if (history.filter((m) => m.role !== 'system').length === 0) {
        throw new Error('A conversa ainda não tem mensagens para resumir.');
      }

      const { prompt, truncated } = buildHandoffPrompt(session.title, history);
      let summary = (await generateHandoffSummary(session, prompt)).trim();
      if (truncated) summary = `${summary}\n\n${handoffTruncationNotice()}`;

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
      // O resumo é a primeira mensagem visível da nova sessão (role system) e entra no
      // contexto dos turnos seguintes (buildTurns / --append-system-prompt no Pi). No
      // caminho agêntico a nova sessão nasce com diretório Pi limpo (sem --continue).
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
      const persona = store.getPersona(personaId);
      store.deletePersona(personaId);
      store.pushAudit('persona.delete', `Persona ${persona ? `"${persona.name}"` : personaId} removida`, 'notice');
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
      store.pushAudit('template.use', `Template ${templateId} usado`, 'info');
    },
    async importPromptTemplates(json: string): Promise<PromptTemplate[]> {
      const list = store.importPromptTemplates(json);
      store.pushAudit('template.import', 'Templates importados de arquivo JSON', 'notice');
      return list;
    },

    async exportResourceBundle(
      selection: ResourceBundleSelection,
      destPath: string,
      label?: string,
    ): Promise<ResourceBundleExportResult> {
      const allPersonas = store.listPersonas();
      const allSkills = store.listSkillPackages();
      const allTools = store.listToolPackages();
      const workspaceKnowledge = store.listWorkspaceKnowledgeBundles();
      const dependencies = resolveResourceBundleDependencies(
        selection,
        allPersonas,
        allSkills.map((skill) => skill.skill_package_id),
        allTools.map((tool) => tool.tool_package_id),
        workspaceKnowledge.map((bundle) => bundle.bundle_id),
      );
      if (dependencies.missing_package_ids.length > 0) {
        throw new Error(`Não é possível exportar: dependências ausentes na origem (${dependencies.missing_package_ids.join(', ')}).`);
      }
      if (dependencies.project_knowledge_ids.length > 0) {
        throw new Error('A persona referencia bases de projeto. Use “Exportar projeto” para levar a persona e as wikis sem quebrar os vínculos.');
      }
      selection = dependencies.selection;
      const personas = allPersonas.filter((p) => selection.persona_ids.includes(p.persona_id));
      const templates = store.listPromptTemplates().filter((t) => selection.template_ids.includes(t.template_id));
      const skills = bundlePackageSources(
        selection.skill_package_ids,
        allSkills.map((s) => ({
          id: s.skill_package_id,
          name: s.name,
          version: s.version,
          install_path: s.install_path,
        })),
        'Skill',
      );
      const tools = bundlePackageSources(
        selection.tool_package_ids,
        allTools.map((t) => ({
          id: t.tool_package_id,
          name: t.name,
          version: t.version,
          install_path: t.install_path,
          hash: t.hash,
        })),
        'Ferramenta',
      );
      // Wikis: só as do Workspace ativo (F19 Fase 3). Uma wiki de projeto viaja no pacote
      // de projeto (F17), onde os vínculos com o caso são preservados.
      const knowledge: BundleKnowledgeSource[] = selection.knowledge_bundle_ids.map((id) => {
        const bundle = workspaceKnowledge.find((b) => b.bundle_id === id);
        if (!bundle) throw new Error(`Wiki do ambiente não encontrada para exportação: ${id}`);
        return {
          id: bundle.bundle_id,
          name: bundle.name,
          dir: bundle.root_path,
          dir_name: bundle.root_relative_path || basename(bundle.root_path),
          entry_file: bundle.entry_file,
          doc_count: bundle.doc_count,
          content_hash: hashPackageDir(bundle.root_path),
        };
      });

      const result = writeResourceBundle(
        { personas, templates, skills, tools, knowledge, label: label?.trim() ?? '', now: new Date().toISOString() },
        destPath,
      );
      store.pushAudit(
        'bundle.export',
        `Pacote de recursos exportado para ${destPath} — ${result.manifest.items.length} item(ns): ` +
          `${personas.length} persona(s), ${templates.length} prompt(s), ${skills.length} skill(s), ` +
          `${tools.length} ferramenta(s), ${knowledge.length} wiki(s) do ambiente`,
        'notice',
      );
      return result;
    },

    async previewResourceBundle(path: string): Promise<ResourceBundlePreview> {
      const opened = openResourceBundle(path);
      try {
        const manifest = readBundleManifest(opened.root);
        return {
          manifest,
          conflicts: computeBundleConflicts(manifest, localResourceIndex(bundleStore())),
          pack: managedDependencies.preview(opened.root),
        };
      } finally {
        opened.cleanup();
      }
    },

    /* ── F17 — pacote de projeto ─────────────────────────────────────────────── */

    async exportProjectBundle(projectId, options, destPath): Promise<ProjectBundleExportResult> {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado.');
      const subgraph = projectSubgraph(store, projectId);

      // Fecho dos recursos globais que o caso referencia (§6). O que não estiver instalado
      // aqui vira aviso no manifesto, nunca erro: um caso com uma ferramenta a menos ainda
      // é um caso; um export que falha por isso não serve para nada.
      const unresolved: string[] = [];
      let resources: BundleExportInput | null = null;
      if (options.include_resources !== false) {
        const { persona_ids, template_ids, skill_package_ids, tool_package_ids } = subgraph.references;
        const personas = store.listPersonas().filter((p) => persona_ids.includes(p.persona_id) && p.origin !== 'system');
        const templates = store.listPromptTemplates().filter((t) => template_ids.includes(t.template_id));
        const skillsById = new Map(store.listSkillPackages().map((s) => [s.skill_package_id, s]));
        const toolsById = new Map(store.listToolPackages().map((t) => [t.tool_package_id, t]));

        const skills: BundlePackageSource[] = [];
        for (const id of skill_package_ids) {
          const pkg = skillsById.get(id);
          if (!pkg || !existsSync(pkg.install_path)) {
            unresolved.push(id);
            continue;
          }
          skills.push({
            id,
            name: pkg.name,
            version: pkg.version,
            dir: pkg.install_path,
            content_hash: hashPackageDir(pkg.install_path),
          });
        }
        const tools: BundlePackageSource[] = [];
        for (const id of tool_package_ids) {
          const pkg = toolsById.get(id);
          if (!pkg || !existsSync(pkg.install_path)) {
            unresolved.push(id);
            continue;
          }
          tools.push({
            id,
            name: pkg.name,
            version: pkg.version,
            dir: pkg.install_path,
            content_hash: pkg.hash || hashPackageDir(pkg.install_path),
          });
        }
        for (const id of persona_ids) {
          if (!personas.some((p) => p.persona_id === id) && !store.getPersona(id)) unresolved.push(id);
        }
        for (const id of template_ids) {
          if (!templates.some((t) => t.template_id === id)) unresolved.push(id);
        }

        const total = personas.length + templates.length + skills.length + tools.length;
        resources = total > 0 ? { personas, templates, skills, tools, label: options.label?.trim() ?? '', now: new Date().toISOString() } : null;
      }

      const result = writeProjectBundle(
        {
          subgraph,
          mode: options.mode,
          instructions: readProjectInstructions(project.root_path),
          resources,
          unresolvedReferences: unresolved,
          label: options.label?.trim() ?? '',
          now: new Date().toISOString(),
          includeGit: options.include_git ?? false,
        },
        destPath,
      );

      const c = result.manifest.contents;
      store.pushAudit(
        'project_bundle.export',
        `Projeto "${project.name}" exportado para ${destPath} (modo ${options.mode === 'full' ? 'caso completo' : 'só o caso'}, ` +
          `sigilo ${project.secrecy_profile}): ${c.sessions} conversa(s), ${c.messages} mensagem(ns), ` +
          `${c.audit_events} evento(s) de auditoria` +
          (options.mode === 'full' ? `, ${c.workspace_files} arquivo(s) do workspace` : '') +
          (unresolved.length > 0 ? ` · ${unresolved.length} referência(s) não empacotada(s)` : ''),
        'notice',
        { project_id: projectId },
      );
      return result;
    },

    async estimateProjectBundle(projectId, options): Promise<ProjectBundleContents> {
      // Grava num temporário e mede: é o único jeito honesto de estimar — contar bytes
      // "na mão" divergiria do que o writer produz assim que o layout mudasse. Custa uma
      // escrita descartável, e o modo `full` é justamente onde saber o tamanho antes importa.
      const temp = mkdtempSync(joinPath(tmpdir(), 'pleiades-estimate-'));
      try {
        const result = await backend.exportProjectBundle(
          projectId,
          { mode: options.mode, include_resources: false, include_git: options.include_git },
          joinPath(temp, 'estimativa'),
        );
        return result.manifest.contents;
      } finally {
        rmSync(temp, { recursive: true, force: true });
      }
    },

    async previewProjectBundle(path: string): Promise<ProjectBundlePreview> {
      const opened = openProjectBundle(path);
      try {
        const data = readProjectBundle(opened.root);
        // A identidade continua global, mas o destino da importação é sempre o Workspace ativo.
        const local = store.findProjectAnyWorkspace(data.manifest.project_id);
        const projectExists = !!local;
        const otherWorkspace =
          local && local.workspace_id !== store.activeWorkspaceId() ? local.workspace_id : null;
        let resourceConflicts: ResourceBundleConflict[] = [];
        if (data.resourcesDir) {
          const manifest = readBundleManifest(data.resourcesDir);
          resourceConflicts = computeBundleConflicts(manifest, localResourceIndex(bundleStore()));
        }
        return {
          manifest: data.manifest,
          project_exists: projectExists,
          session_conflicts: computeSessionConflicts(
            {
              getSession: (id) => store.findSessionAnyWorkspace(id) ?? null,
              getMessages: (id) => store.getMessagesAnyWorkspace(id),
            },
            data.sessions,
          ),
          resource_conflicts: resourceConflicts,
          project_policy_diff: local ? projectPolicyDifferences(local, data.project) : [],
          warnings: [
            ...importWarnings(data, projectExists),
            ...(otherWorkspace
              ? [
                  `Este projeto está no workspace "${
                    store.getWorkspace(otherWorkspace)?.name ?? otherWorkspace
                  }". A importação vai movê-lo para o workspace ativo.`,
                ]
              : []),
          ],
        };
      } finally {
        opened.cleanup();
      }
    },

    async importProjectBundle(path, input): Promise<ProjectBundleImportResult> {
      const opened = openProjectBundle(path);
      try {
        const data = readProjectBundle(opened.root);

        // Recursos primeiro: as sessões referenciam personas e ferramentas, e cada pacote
        // do bundle embutido passa pelo MESMO gate da instalação avulsa (F9 §7) — estar
        // dentro de um pacote de projeto não abranda nada.
        let importedResources: ResourceBundleManifestItem[] = [];
        let missingReferences: string[] = [...data.manifest.unresolved_references];
        const errors: { item: string; message: string }[] = [];
        if (data.resourcesDir) {
          const manifest = readBundleManifest(data.resourcesDir);
          const res = importBundleItems(
            bundleStore(),
            data.resourcesDir,
            manifest,
            input.resource_resolutions ?? {},
            (dir, label, type) => {
              if (type === 'knowledge_bundle') gateKnowledgeBundle(dir, undefined, label);
              else gatePackageManifest(dir, label, type === 'skill_package' ? 'Skill' : 'Ferramenta');
            },
          );
          importedResources = res.imported;
          missingReferences = [...new Set([...missingReferences, ...res.missing_references])];
          errors.push(...res.errors.map((e) => ({ item: e.item.name, message: e.message })));
        }

        const outcome = importProjectBundleData(store, data, {
          rootPath: input.root_path,
          targetWorkspaceId: store.activeWorkspaceId(),
          sessionResolutions: input.session_resolutions,
          projectResolution: input.project_resolution,
          writeInstructions: (root, text) => writeProjectInstructions(root, text),
          newSessionId: () => uid('ses'),
        });
        restorePastedImages(opened.root, data, input.root_path);
        if (data.manifest.mode === 'full' && input.restore_workspace_files !== false) {
          restoreWorkspaceFiles(opened.root, input.root_path);
        }

        store.pushAudit(
          'project_bundle.import',
          `Projeto "${data.manifest.project_name}" importado de ${path}: ` +
            `${outcome.importedSessions.length} conversa(s), ${outcome.skippedSessions.length} pulada(s), ` +
            `${outcome.duplicatedSessions.length} duplicada(s), ${importedResources.length} recurso(s)` +
            (outcome.missingDataFiles.length > 0 ? ` · ${outcome.missingDataFiles.length} fonte(s) sem arquivo` : '') +
            (errors.length > 0 ? ` · ${errors.length} erro(s)` : ''),
          errors.length > 0 ? 'warning' : 'notice',
          { project_id: outcome.project.project_id },
        );

        return {
          project: outcome.project,
          imported_sessions: [...outcome.importedSessions, ...outcome.duplicatedSessions],
          skipped_sessions: outcome.skippedSessions,
          imported_resources: importedResources,
          errors,
          missing_data_files: outcome.missingDataFiles,
          missing_references: missingReferences,
        };
      } finally {
        opened.cleanup();
      }
    },

    async importResourceBundle(
      path: string,
      resolutions: Record<string, ResourceBundleConflictResolution>,
    ): Promise<ResourceBundleImportResult> {
      const opened = openResourceBundle(path);
      try {
        const manifest = readBundleManifest(opened.root);
        // Este método só é chamado depois do clique final na UI: é o consentimento
        // explícito para os downloads exibidos no preview. Falha antes de importar
        // recursos se hash/plataforma/dependência obrigatória não conferir.
        const installedDependencies = await managedDependencies.installAndActivate(
          opened.root,
          store.activeWorkspaceId(),
        );
        // Cada skill/ferramenta do bundle passa pela mesma checagem de manifesto da
        // instalação avulsa — receber num arquivo não abranda o gate (F9 §7).
        const result = importBundleItems(bundleStore(), opened.root, manifest, resolutions, (dir, label, type) => {
          // Wiki entra pelo gate do sumário; skill/ferramenta, pelo gate do manifesto.
          if (type === 'knowledge_bundle') {
            const entry = manifest.items.find((i) => i.type === 'knowledge_bundle' && i.name === label)?.entry_file;
            gateKnowledgeBundle(dir, entry, label);
            return;
          }
          gatePackageManifest(dir, label, type === 'skill_package' ? 'Skill' : 'Ferramenta');
        });
        result.managed_dependencies = installedDependencies;
        store.pushAudit(
          'bundle.import',
          `Pacote de recursos importado de ${path}${manifest.generated_by ? ` ("${manifest.generated_by}")` : ''}: ` +
            `${result.imported.length} importado(s), ${result.skipped.length} pulado(s), ${result.errors.length} com erro` +
            (result.missing_references.length > 0
              ? ` · ${result.missing_references.length} referência(s) não encontrada(s)`
              : ''),
          result.errors.length > 0 ? 'warning' : 'notice',
        );
        return result;
      } finally {
        opened.cleanup();
      }
    },

    async listSkillPackages(): Promise<SkillPackage[]> {
      return store.listSkillPackages();
    },
    async installSkillPackage(source) {
      let scan: PromptInjectionScanResult | null = null;
      try {
        const pkg = store.installSkillPackage(source, (dir) => {
          scan = gatePackageManifest(dir, source.location, 'Skill');
        });
        store.pushAudit('skill.install', `Pacote "${pkg.name}" instalado (${source.kind})`, 'notice');
        return { ok: true, pkg, packages: store.listSkillPackages(), scan: scan ?? undefined };
      } catch (err) {
        return {
          ok: false,
          error: (err as Error).message,
          packages: store.listSkillPackages(),
          scan: scan ?? undefined,
        };
      }
    },
    async updateSkillPackage(packageId, source) {
      let scan: PromptInjectionScanResult | null = null;
      const previous = store.listSkillPackages().find((p) => p.skill_package_id === packageId);
      try {
        // Mesmo gate da instalação: o SKILL.md novo vai para o contexto do modelo igual
        // ao da primeira vez, e reprovar aqui deixa a versão antiga no lugar (F8 §7).
        const { pkg, changed } = store.updateSkillPackage(packageId, source, (dir) => {
          const label = source?.location ?? previous?.source?.location ?? previous?.name ?? packageId;
          scan = gatePackageManifest(dir, label, 'Skill');
        });
        store.pushAudit(
          'skill.update',
          changed
            ? `Pacote "${pkg.name}" atualizado (${previous?.version ?? '?'} → ${pkg.version}, ${pkg.source?.kind ?? 'origem gravada'})`
            : `Pacote "${pkg.name}" reinstalado sem mudança de conteúdo (${pkg.version})`,
          'notice',
        );
        return {
          ok: true,
          pkg,
          previous_version: previous?.version,
          changed,
          packages: store.listSkillPackages(),
          scan: scan ?? undefined,
        };
      } catch (err) {
        return {
          ok: false,
          error: (err as Error).message,
          previous_version: previous?.version,
          packages: store.listSkillPackages(),
          scan: scan ?? undefined,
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

    async listToolPackages(): Promise<ToolPackage[]> {
      return store.listToolPackages();
    },
    async installToolPackage(source) {
      let scan: PromptInjectionScanResult | null = null;
      try {
        const pkg = store.installToolPackage(source, (dir) => {
          scan = gatePackageManifest(dir, source.location, 'Ferramenta');
        });
        store.pushAudit(
          'tool.install',
          `Ferramenta "${pkg.name}" instalada (${source.kind}, origem ${pkg.origin}, sha256 ${pkg.hash.slice(0, 12) || 'n/d'})`,
          'notice',
        );
        return { ok: true, pkg, packages: store.listToolPackages(), scan: scan ?? undefined };
      } catch (err) {
        return {
          ok: false,
          error: (err as Error).message,
          packages: store.listToolPackages(),
          scan: scan ?? undefined,
        };
      }
    },
    async setToolPackageEnabled(toolId, enabled) {
      const list = store.setToolPackageEnabled(toolId, enabled);
      store.pushAudit('tool.toggle', `Ferramenta ${toolId} ${enabled ? 'habilitada' : 'desabilitada'}`, 'info');
      return list;
    },
    async removeToolPackage(toolId) {
      const list = store.removeToolPackage(toolId);
      deleteToolSecrets(toolId);
      store.pushAudit('tool.remove', `Ferramenta ${toolId} removida`, 'notice');
      return list;
    },
    async checkToolRequirements(toolId) {
      const pkg = store.listToolPackages().find((p) => p.tool_package_id === toolId);
      if (!pkg) return { ok: false, issues: ['Ferramenta não encontrada.'] };
      return checkToolRequirements(pkg.manifest, augmentedPath(), (dependencyId, executable) =>
        managedDependencies.resolveExecutable(store.activeWorkspaceId(), dependencyId, executable),
      );
    },
    async getToolConfig(toolId) {
      return toolConfigStatus(toolId);
    },
    async setToolConfig(toolId, values, secrets) {
      store.setToolConfigValues(toolId, values);
      if (secrets && Object.keys(secrets).length > 0) setToolSecrets(toolId, secrets);
      store.pushAudit('tool.config', `Configuração da ferramenta ${toolId} atualizada`, 'info');
      return toolConfigStatus(toolId);
    },

    async describeDataFile(projectId, relativePath) {
      const project = store.getProject(projectId);
      if (!project) throw new Error('Projeto não encontrado.');
      // Registro é mecânica interna: garante a view (criando na primeira consulta) e devolve
      // a estrutura. A aba Dados chama isto sob demanda (lazy), ao expandir um arquivo.
      let source = store.listDataSources(projectId).find((d) => d.relative_path === relativePath);
      if (!source) {
        source = await registerView({
          projectId,
          rootPath: project.root_path,
          relativePath,
          sourceId: uid('src'),
        });
        store.addDataSource(source);
        store.pushAudit(
          'data.auto_register',
          `Fonte "${source.view_name}" (${relativePath}) registrada automaticamente (aba Dados)`,
          'info',
          { project_id: projectId },
        );
      }
      return describeFile(source, project.root_path);
    },

    /* ── Base de conhecimento (F3 — wikis OKF; F19 Fase 2 — nível Workspace) ─── */
    async listKnowledgeBundles(projectId: string): Promise<KnowledgeBundle[]> {
      return store.listKnowledgeBundles(projectId);
    },
    async listWorkspaceKnowledgeBundles(): Promise<KnowledgeBundle[]> {
      return store.listWorkspaceKnowledgeBundles();
    },
    /**
     * F19 Fase 2c — leitura ancorada no BUNDLE. `readWorkspaceFile` resolve contra a raiz do
     * projeto, o que deixa de servir quando a wiki é do ambiente. Aqui a raiz sai do dono do
     * bundle, e o caminho é sempre relativo a ela — o leitor não precisa saber de qual nível
     * a página veio.
     */
    async readKnowledgeFile(bundleId: string, relativePath: string): Promise<WorkspaceFileContent> {
      const bundle = store.getKnowledgeBundle(bundleId);
      if (!bundle) {
        return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Wiki não encontrada.' };
      }
      if (isWorkspaceKnowledgeBundle(bundle)) {
        if (bundle.workspace_id !== store.activeWorkspaceId()) {
          return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Esta wiki pertence a outro workspace.' };
        }
        return readMention(workspaceKnowledgeDir(store.activeWorkspaceId(), dataDir()), relativePath);
      }
      const project = bundle.project_id ? store.getProject(bundle.project_id) : null;
      if (!project) {
        return { relative_path: relativePath, ok: false, text: '', truncated: false, reason: 'Projeto da wiki não encontrado.' };
      }
      return readMention(project.root_path, relativePath);
    },
    async registerKnowledgeBundle(input: RegisterKnowledgeBundleInput): Promise<KnowledgeBundle> {
      return registerKnowledgeBundleSync(input);
    },
    async removeKnowledgeBundle(bundleId: string): Promise<void> {
      const bundle = store.getKnowledgeBundle(bundleId);
      store.removeKnowledgeBundle(bundleId);
      store.pushAudit(
        'knowledge.remove',
        `Wiki ${bundle ? `"${bundle.name}" (${knowledgeRootLabel(bundle.root_relative_path, isWorkspaceKnowledgeBundle(bundle) ? 'workspace' : 'project')})` : bundleId} removida do registro (arquivos preservados)`,
        'notice',
        { project_id: bundle?.project_id ?? null },
      );
    },
    async proposeKnowledgePageUpdate(input): Promise<KnowledgePageProposal> {
      const project = store.getProject(input.project_id);
      const bundle = store.getKnowledgeBundle(input.bundle_id);
      if (!project || !bundle) throw new Error('Projeto ou base de conhecimento não encontrado.');
      const { root: bundleRoot } = resolveBundleWriteRoot(bundle, project);
      const wanted = new Set(input.source_message_ids);
      const sourceMessages = store.listSessions()
        .filter((session) => session.project_id === project.project_id)
        .flatMap((session) => store.getMessages(session.session_id))
        .filter((message) => wanted.has(message.message_id) && message.role === 'assistant');
      if (sourceMessages.length === 0) throw new Error('Selecione ao menos uma resposta do assistente.');

      const body = sourceMessages.map((message) => message.content.trim()).filter(Boolean).join('\n\n');
      if (!body) throw new Error('A resposta selecionada está vazia.');
      const firstLine = body.split('\n').find((line) => line.trim()) ?? 'Aprendizado';
      const title = firstLine.replace(/^#+\s*/, '').replace(/[*_`]/g, '').trim().slice(0, 100) || 'Aprendizado';
      const referencedPaths = [...new Set(sourceMessages.flatMap((message) => message.bundle_sources ?? []))];
      const date = new Date().toISOString();
      const target = input.target_relative_path?.trim() || `notes/${date.slice(0, 10)}-${knowledgeSlug(title)}.md`;
      const fullRelativePath = knowledgePagePath(bundle, target);
      const existing = readMention(bundleRoot, fullRelativePath);
      const existingMarkdown = existing.ok ? existing.text : '';
      if (input.mode === 'append_section' && !existing.ok) {
        throw new Error('A página indicada não existe nessa base. Confira o caminho relativo.');
      }
      if (input.mode === 'append_section' && existing.truncated) {
        throw new Error('A página é grande demais para uma inclusão segura pelo revisor. Edite-a diretamente no workspace.');
      }
      const sources = referencedPaths.length > 0
        ? `\n\n## Fontes\n\n${referencedPaths.map((path) => `- \`${path}\``).join('\n')}`
        : '';
      const markdown = input.mode === 'append_section'
        ? `## ${title}\n\n${body}${sources}`
        : `---\ntype: ${input.page_type}\ntitle: ${JSON.stringify(title)}\ntimestamp: ${JSON.stringify(date)}\ntags: ["pleiades", "aprendizado"]\n---\n\n# ${title}\n\n${body}${sources}\n`;
      return {
        target_relative_path: target,
        markdown,
        existing_markdown: existingMarkdown,
        referenced_paths: referencedPaths,
        mode: input.mode,
      };
    },
    async saveKnowledgePageUpdate(input): Promise<SaveKnowledgePageUpdateResult> {
      const project = store.getProject(input.project_id);
      const bundle = store.getKnowledgeBundle(input.bundle_id);
      if (!project || !bundle) throw new Error('Projeto ou base de conhecimento não encontrado.');
      const { root: bundleRoot, isWorkspaceLevel } = resolveBundleWriteRoot(bundle, project);
      if (!input.markdown.trim()) throw new Error('O Markdown revisado não pode ficar vazio.');
      const fullRelativePath = knowledgePagePath(bundle, input.target_relative_path);
      const existing = readMention(bundleRoot, fullRelativePath);
      if (input.mode === 'create_page' && existing.ok) {
        throw new Error('Já existe uma página nesse caminho. Escolha outro caminho ou use “Acrescentar seção”.');
      }
      if (input.mode === 'append_section' && !existing.ok) {
        throw new Error('A página de destino não existe. Use “Criar página”.');
      }
      if (input.mode === 'append_section' && existing.truncated) {
        throw new Error('A página é grande demais para uma inclusão segura pelo revisor. Edite-a diretamente no workspace.');
      }

      const sourceIds = new Set(input.source_message_ids);
      const sourceSession = store.listSessions().find((session) =>
        session.project_id === project.project_id && store.getMessages(session.session_id).some((message) => sourceIds.has(message.message_id)),
      );
      const policy = effectivePromptInjectionPolicy({
        configuredMode: loadSettings().promptInjectionMode ?? DEFAULT_PROMPT_INJECTION_MODE,
        projectSecrecy: project.secrecy_profile,
        inferencePath: sourceSession?.inference_path ?? 'local_only',
        hasUntrustedContent: true,
      });
      const scan = policy.mode === 'off' ? null : scanPromptInjection({
        sourceKind: 'workspace_file',
        sourceLabel: fullRelativePath,
        text: input.markdown,
        mode: policy.mode,
        mandatory: policy.mandatory,
      });
      if (scan?.blocked) {
        store.pushAudit('prompt_injection.block', `Gravação na wiki bloqueada em "${fullRelativePath}" (${summarizeFindings(scan)})`, 'warning', {
          project_id: project.project_id,
          session_id: sourceSession?.session_id ?? null,
        });
        throw new Error(`Gravação bloqueada pela checagem de injeção: ${summarizeFindings(scan)}`);
      }
      if (scan && (scan.risk === 'medium' || scan.risk === 'high') && !input.accept_scan_risk) {
        throw new Error(`CONFIRM_SCAN:${scan.risk}:${summarizeFindings(scan)}`);
      }

      const finalMarkdown = input.mode === 'append_section'
        ? `${existing.text.trimEnd()}\n\n${input.markdown.trim()}\n`
        : input.markdown;
      writeWorkspaceFile(bundleRoot, fullRelativePath, finalMarkdown);

      const logRelativePath = bundle.root_relative_path ? `${bundle.root_relative_path}/log.md` : 'log.md';
      if (workspaceFileExists(bundleRoot, logRelativePath)) {
        const log = readMention(bundleRoot, logRelativePath);
        if (log.ok && !log.truncated) {
          const entry = `- ${new Date().toISOString()} — aprendizado salvo em \`${fullRelativePath}\` a partir da conversa PLEIADES.`;
          writeWorkspaceFile(bundleRoot, logRelativePath, `${log.text.trimEnd()}\n${entry}\n`);
        }
      }
      // F19 Fase 2 §6 — promover um aprendizado ao ambiente inteiro é um ato deliberado, e a
      // trilha precisa distinguir os dois destinos: uma página no caso afeta um caso; uma
      // página no ambiente afeta todos os projetos daquele Workspace, inclusive os futuros.
      // O `workspace_id` do evento já é carimbado pelo store (§6.4 da Fase 1); o que falta é
      // a mensagem dizer em que nível a escrita caiu.
      store.pushAudit(
        'knowledge.save',
        `Aprendizado revisado pelo usuário salvo em ${fullRelativePath}` +
          (isWorkspaceLevel ? ` (wiki do ambiente "${bundle.name}" — vale para todos os projetos deste workspace)` : ''),
        scan?.risk === 'medium' || scan?.risk === 'high' ? 'warning' : 'notice',
        { project_id: project.project_id, session_id: sourceSession?.session_id ?? null },
      );
      // O commit automático é do repositório DO PROJETO. A wiki do ambiente mora em
      // `~/.pleiades/workspaces/<id>/knowledge/`, que não é árvore versionada — commitar o
      // projeto aqui geraria um commit vazio, ou pior, varreria mudanças alheias do caso.
      if (!isWorkspaceLevel && project.git_policy === 'auto_on_approval') {
        try {
          await commitProjectTree(project, `pleiades: salvar aprendizado em ${input.target_relative_path}`);
        } catch (err) {
          store.pushAudit('git.commit_error', `Aprendizado salvo, mas o commit automático falhou: ${(err as Error).message}`, 'warning', {
            project_id: project.project_id,
            session_id: sourceSession?.session_id ?? null,
          });
        }
      }
      return { relative_path: fullRelativePath, scan };
    },

    /* ── Rotinas em batch (F6) ─────────────────────────────────────────────── */
    async listRoutines(): Promise<Routine[]> {
      return store.listRoutines();
    },
    async saveRoutine(input: SaveRoutineInput): Promise<Routine> {
      const project = store.getProject(input.project_id);
      if (!project) throw new Error('Projeto não encontrado.');
      const action = input.action;
      if (action.kind === 'prompt_template') {
        if (!store.listPromptTemplates().some((t) => t.template_id === action.template_id)) {
          throw new Error('Template da rotina não encontrado.');
        }
      } else if (!store.getPersona(action.persona_id)) {
        throw new Error('Persona da rotina não encontrada.');
      }
      const existing = input.routine_id ? store.getRoutine(input.routine_id) : undefined;
      const isUpdate = !!existing;
      // Troca de projeto: a rota da rotina é re-derivada da política do destino, aqui no
      // backend — o renderer não é autoridade sobre isso (§5.1: rotina nunca amplia o que o
      // projeto permite). Um run vivo guarda o projeto e os arquivos que o usuário autorizou;
      // mover a rotina embaixo dele deixaria o run com um pé em cada projeto.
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
      // Nunca amplia permissão (§5.1): a rota da rotina tem de caber no sigilo do projeto e,
      // em tarefa de persona, também no teto dela. O editor já filtra os modelos por isso,
      // mas o gate não pode morar na UI — `saveRoutine` é chamada pelo IPC, e a rota passou a
      // acompanhar o modelo escolhido, então um cliente desatualizado (ou um bug de tela)
      // conseguiria gravar uma rotina que manda dado para fora do que o projeto permite.
      // Roda sobre o `patch` (já reprojetado, quando há troca de projeto): validar o `input`
      // cru reprovaria uma mudança de projeto que o rebase acabou de tornar legítima.
      //
      // O teto da PERSONA não entra aqui de propósito: o harness já o aplica por
      // REBAIXAMENTO ao criar a sessão do item (`createSession` corta a rota para local
      // quando ela cai fora de persona ∩ projeto). Transformar isso em recusa de gravação
      // tornaria insalvável uma rotina que rodaria em segurança — o editor já oferece só os
      // modelos da interseção, que é onde essa restrição pertence.
      const requested = patch.inference_route ?? existing?.inference_route ?? project.default_inference_policy;
      const requestedPath = patch.inference_path ?? (input.routine_id ? existing?.inference_path : null) ?? null;
      // `openai_compat` é o caso em que o MODO não basta: a custódia é declarada por
      // provedor, então a checagem tem de ser feita no endpoint concreto. Zona indeterminável
      // (provedor removido, desabilitado ou suspenso por troca de certificado) reprova —
      // fail-closed, igual ao `isEndpointAllowed`.
      const zone = requestedPath === 'openai_compat' ? providers.zoneForModel(patch.model ?? '') : null;
      const allowed =
        requestedPath === 'openai_compat'
          ? zone !== null && effectiveAllowedZones([project.secrecy_profile]).includes(zone)
          : isModeAllowed(requested, [project.secrecy_profile]);
      if (!allowed) {
        store.pushAudit(
          'routine.save',
          `Rotina "${input.name}" recusada: rota ${requested} excede o sigilo do projeto "${project.name}"`,
          'warning',
          { project_id: project.project_id },
        );
        throw new Error(
          requestedPath === 'openai_compat' && zone === null
            ? 'O servidor OpenAI-compat deste modelo não está utilizável (removido, desabilitado ou suspenso por troca de certificado). Escolha outro modelo.'
            : `A rota "${requested}" não é permitida pelo sigilo do projeto. Escolha um modelo compatível.`,
        );
      }
      // Rota travada na criação (§5.2): nasce da política do projeto; trocar exige editar.
      const routine = store.saveRoutine(patch, project.default_inference_policy);
      store.pushAudit(
        'routine.save',
        moved
          ? `Rotina "${routine.name}" movida do projeto "${fromName}" para "${project.name}" (rota redefinida: ${routine.inference_route})`
          : `Rotina "${routine.name}" ${isUpdate ? 'atualizada' : 'criada'} (rota: ${routine.inference_route})`,
        'notice',
        { project_id: routine.project_id },
      );
      return routine;
    },
    async deleteRoutine(routineId: string): Promise<void> {
      const routine = store.getRoutine(routineId);
      store.deleteRoutine(routineId);
      store.pushAudit('routine.delete', `Rotina ${routine ? `"${routine.name}"` : routineId} removida`, 'notice', {
        project_id: routine?.project_id ?? null,
      });
    },
    async previewBatchInput(projectId: string, input: BatchInput): Promise<string[]> {
      return resolveBatchFiles(projectId, input);
    },
    async startBatchRun(routineId, input, options): Promise<BatchRun> {
      const routine = store.getRoutine(routineId);
      if (!routine) throw new Error('Rotina não encontrada.');
      const files = resolveBatchFiles(routine.project_id, input);
      if (files.length === 0) throw new Error('Nenhum arquivo corresponde ao conjunto de entradas.');
      const skipProcessed = options?.skip_processed !== false;
      // No modo saída em arquivo a idempotência é a existência do resultado no disco;
      // no modo conversa, o histórico de itens bem-sucedidos de runs anteriores.
      const processed = skipProcessed && !routine.output ? store.succeededItemRefs(routineId) : new Set<string>();
      const project = store.getProject(routine.project_id);
      const alreadyOnDisk = (file: string): string | null => {
        if (!routine.output || !skipProcessed || routine.output.on_existing !== 'skip' || !project) return null;
        const outPath = batchOutputPath(file, routine.output);
        return workspaceFileExists(project.root_path, outPath) ? outPath : null;
      };
      const now = new Date().toISOString();
      const runId = uid('brun');
      const items: BatchRunItem[] = files.map((file) => {
        const existing = alreadyOnDisk(file);
        const skip = existing !== null || processed.has(file);
        return {
          item_id: uid('bit'),
          run_id: runId,
          input_ref: file,
          session_id: null,
          status: skip ? 'skipped' : 'pending',
          error: null,
          summary: existing !== null ? `Resultado já existe: ${existing}` : skip ? 'Já processado com sucesso em execução anterior.' : '',
          output_path: existing,
        };
      });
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
          // Congelado aqui: é o número declarado na tela de confirmação, que o clique em
          // Iniciar autoriza. Editar a rotina depois não acelera um run já disparado.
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
      // O ritmo autorizado entra na trilha junto com o alcance: "sobre quantos arquivos"
      // e "quantos ao mesmo tempo" são as duas coisas que o clique em Iniciar aprovou.
      const paceNote = run.max_concurrency > 1 ? `, até ${run.max_concurrency} simultâneos` : '';
      store.pushAudit(
        'routine.run',
        immediate
          ? `Rotina "${routine.name}" disparada sobre ${files.length} arquivo(s) (rota: ${routine.inference_route}${paceNote})`
          : `Rotina "${routine.name}" agendada para ${schedule.kind === 'at' ? schedule.start_at : '?'} — ${files.length} arquivo(s) (rota: ${routine.inference_route}${paceNote})`,
        'notice',
        { project_id: routine.project_id },
      );
      if (immediate) void executeBatchRun(runId);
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
      if (!run || (run.status !== 'running' && run.status !== 'scheduled')) return;
      if (run.status === 'scheduled') {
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
      // Interrompe TODOS os itens em execução (mata subprocesso Pi / aborta request). Os
      // kills disparam juntos, então a garantia de "< 1 s" da spec não depende de quantos
      // itens estavam correndo.
      for (const [sid, scope] of batchActiveSession) {
        if (scope.runId === runId) activeStops.get(sid)?.();
      }
    },
    async resumeBatchRun(runId: string): Promise<BatchRun> {
      const run = store.getBatchRun(runId);
      if (!run) throw new Error('Execução não encontrada.');
      if (run.status === 'scheduled') {
        // "Executar agora" de um run agendado (inclusive vencido com política 'ask').
        beginScheduledRun(runId);
        return store.getBatchRun(runId)!;
      }
      if (run.status !== 'paused') throw new Error('Só execuções pausadas ou agendadas podem ser iniciadas.');
      const updated = store.updateBatchRun(runId, { status: 'running' });
      void executeBatchRun(runId);
      return updated;
    },

    /* ── F13 — applets governados (galeria + sessão de uso) ─────────────────── */
    async listApplets(projectId: string | null): Promise<AppletSummary[]> {
      const session = null; // habilitação por thread é aplicada na UI (session em mãos do renderer)
      void session;
      void projectId;
      return store
        .listToolPackages()
        .filter((pkg) => !!pkg.manifest.applet)
        .map((pkg) => ({
          tool_package_id: pkg.tool_package_id,
          name: pkg.name,
          title: pkg.title,
          description: pkg.description,
          version: pkg.version,
          icon: pkg.manifest.applet?.display?.icon ?? null,
          category: pkg.manifest.applet?.display?.category ?? null,
          permissions: pkg.manifest.permissions,
          has_inference: !!pkg.manifest.applet?.inference,
          enabled: pkg.enabled,
          disabled_reason: pkg.enabled ? null : 'desabilitado em Skills & Ferramentas',
        }));
    },
    async openApplet(
      projectId: string | null,
      appletId: string,
      sessionId?: string | null,
    ): Promise<AppletSessionInfo> {
      const project = projectId ? store.getProject(projectId) : standaloneAppletProject(sessionId ?? null);
      if (!project) throw new Error(projectId ? 'Projeto não encontrado.' : 'Conversa não encontrada.');
      const pkg = store.listToolPackages().find((p) => p.tool_package_id === appletId);
      if (!pkg?.manifest.applet) throw new Error('Applet não encontrado.');
      if (!pkg.enabled) throw new Error('Applet desabilitado em Skills & Ferramentas.');
      // F13 Fase 3 (A7) — pacote adulterado após instalação: hash divergente → não abre.
      if (pkg.hash) {
        const current = hashPackageDir(pkg.install_path);
        if (current !== pkg.hash) {
          store.pushAudit(
            'applet_hash_mismatch',
            `Applet ${pkg.name} NÃO aberto: conteúdo no disco difere do instalado ` +
              `(sha256 ${pkg.hash.slice(0, 12)} → ${current.slice(0, 12)})`,
            'warning',
            { project_id: projectId, session_id: sessionId ?? null },
          );
          throw new Error(
            'O conteúdo deste applet mudou no disco desde a instalação (hash divergente). ' +
              'Reinstale o pacote em Skills & Ferramentas para voltar a abri-lo.',
          );
        }
      }
      setAppletAudit((kind, summary, severity, scope) => store.pushAudit(kind, summary, severity ?? 'info', scope));
      setDeepLinkAudit((kind, summary, severity, scope) => store.pushAudit(kind, summary, severity ?? 'info', scope));
      // Fase 2 — inferência do applet: SEMPRE rota local (o mais restritivo por
      // construção no MVP; rotas institucionais/Pi entram quando a política RF-017
      // for exposta como serviço único). O applet nunca escolhe modelo nem rota.
      setAppletInfer(async (proj, req) => {
        const models = await ollama.listModels().catch(() => []);
        const stored = proj.default_model;
        const model =
          (stored && models.some((m) => m.model_id === stored) ? stored : models[0]?.model_id) ?? null;
        if (!model) throw new Error('Nenhum modelo local (Ollama) disponível para a rota do projeto.');
        const turns = [
          ...(req.system ? [{ role: 'system' as const, content: req.system }] : []),
          ...req.messages,
        ];
        const text = await ollama.chatStream(model, turns as ChatTurn[], () => {});
        return { text, route: 'local_only', model };
      });
      // Interseção §7.4: uses_tools ∩ pacotes habilitados (global + defaults do projeto).
      // A face tool do PRÓPRIO pacote entra pela habilitação como unidade (F13 §16.2):
      // habilitar um pacote de duas faces habilita as duas — o applet pode chamar a
      // própria tool sem constar em default_tool_ids (os gates da tool continuam valendo).
      const available = store
        .listToolPackages()
        .filter(
          (t) =>
            t.enabled &&
            (project.default_tool_ids.includes(t.tool_package_id) ||
              (t.tool_package_id === pkg.tool_package_id && !!t.manifest.execution)),
        );
      return openGovernedApplet(pkg, project, available, (dependencyId, executable) => {
        const entry = managedDependencies.resolveExecutable(store.activeWorkspaceId(), dependencyId, executable);
        const root = managedDependencies.resolveDependencyRoot(store.activeWorkspaceId(), dependencyId);
        return entry && root ? { entry, root } : null;
      });
    },
    async closeApplet(sessionToken: string): Promise<void> {
      closeGovernedApplet(sessionToken);
    },

    async listAuditEvents(): Promise<AuditEvent[]> {
      return store.listAuditEvents();
    },

    async resolvePermission(requestId, decision): Promise<void> {
      pi.resolvePermission(requestId, decision);
      const sessionId = pendingScopeBySession.get(requestId) ?? null;
      pendingScopeBySession.delete(requestId);
      store.pushAudit(
        'permission.' + (decision === 'approved' ? 'grant' : 'deny'),
        `Permissão ${decision === 'approved' ? 'concedida' : 'negada'} (${requestId})`,
        'notice',
        { session_id: sessionId },
      );
    },
    async resolveDiff(proposalId, decisions): Promise<void> {
      const approved = Object.entries(decisions).filter(([, d]) => d === 'approved');
      const sessionId = pendingScopeBySession.get(proposalId) ?? null;
      await pi.applyDiff(proposalId, decisions, (kind, summary) =>
        store.pushAudit(kind, summary, 'notice', { session_id: sessionId }),
      );
      pendingScopeBySession.delete(proposalId);
      store.pushAudit('patch.apply', `Diff ${proposalId}: ${approved.length} arquivo(s) aplicados`, 'notice', {
        session_id: sessionId,
      });
    },

    onHarnessEvent(cb): () => void {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    tapEvents(cb): () => void {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
  };

  // F17 Fase 1 — de que conversa veio cada pendência. `resolvePermission`/`resolveDiff`
  // recebem só o id do pedido, e sem este mapa os eventos de aprovação e de aplicação de
  // diff nasceriam sem escopo — justamente os que mais importam numa trilha pericial. O
  // registro vem do próprio fluxo de eventos, então vale para o Pi real e para o mock.
  listeners.add((e) => {
    if (e.type === 'permission_request') {
      const id = (e.payload as { request_id?: string } | undefined)?.request_id;
      if (id) pendingScopeBySession.set(id, e.session_id);
    } else if (e.type === 'diff_proposal') {
      const id = (e.payload as { proposal_id?: string } | undefined)?.proposal_id;
      if (id) pendingScopeBySession.set(id, e.session_id);
    }
  });

  // F6 — fila de pendências: gate (permissão/diff) durante um item de batch marca AQUELE
  // item como waiting_approval. O item é achado pela sessão que emitiu o evento, não pelo
  // primeiro item com status 'running': com paralelismo há vários, e escolher pelo status
  // marcaria o arquivo errado — auditoria mentirosa, o pior defeito possível numa trilha
  // pericial. O run só muda de status quando o lote inteiro fica sem saída
  // (`refreshRunGateStatus`); a decisão é tomada na conversa do item, pelo badge de
  // aprovações já existente, e o worker daquele item retoma sozinho.
  listeners.add((e) => {
    if (e.type !== 'permission_request' && e.type !== 'diff_proposal') return;
    const scope = batchActiveSession.get(e.session_id);
    if (!scope) return;
    const { runId, itemId } = scope;
    const item = store.listBatchRunItems(runId).find((i) => i.item_id === itemId);
    store.updateBatchRunItem(runId, itemId, { status: 'waiting_approval' });
    const run = store.getBatchRun(runId);
    if (!run) return;
    store.pushAudit(
      'routine.gate',
      `Rotina aguardando aprovação: gate durante o processamento de ${item?.input_ref ?? 'item'}`,
      'warning',
      { project_id: run.project_id, session_id: e.session_id },
    );
    batchRunState.get(runId)?.gatedSessions.add(e.session_id);
    refreshRunGateStatus(runId);
  });

  // Outro lado da ponte local dos provedores OpenAI-compat: o Pi fala com 127.0.0.1 e QUEM
  // chama o servidor do usuário é o cliente do app — com o certificado fixado (F16 §6.3) e a
  // chave do cofre. Registrar aqui, e não no `piHarness`, mantém o registro de provedores
  // como dono único das credenciais e da política.
  setOpenAiCompatForwarder((providerId, payload) => providers.forwardChatCompletion(providerId, payload));

  // Runs agendados que sobreviveram a um fechamento do app.
  armScheduledRunsOnStartup();

  return backend;
}

/**
 * Texto do destino ainda não conectado. O `switch` é EXAUSTIVO de propósito (F16 §5.3): das
 * quatro rotas, duas chegam aqui só quando o destino não está configurado, e `local_only` e
 * `openai_compat` nunca chegam — são tratadas no ramo de streaming. Se um valor novo entrar
 * em `InferencePath`, `assertNever` faz o compilador apontar este ponto, em vez de a rota
 * cair em silêncio num texto genérico.
 */
function pathPlaceholder(path: Session['inference_path']): string {
  const dest = destinationLabel(path);
  return `Este caminho de inferência (**${dest}**) ainda não está conectado neste build. Configure o destino em **Configurações**, ou troque para um modelo **local** (Ollama) para conversar agora — o caminho local já está totalmente funcional, com streaming.`;
}

function destinationLabel(path: Session['inference_path']): string {
  switch (path) {
    case 'pleiades_server':
      return 'o PLEIADES Server';
    case 'pi_provider':
      return 'um provedor autenticado do Pi';
    case 'openai_compat':
      return 'um servidor OpenAI-compat configurado';
    case 'local_only':
      return 'o runtime local';
    default:
      return assertNever(path);
  }
}

/** Falha de compilação se algum valor do enum ficar sem tratamento. */
function assertNever(value: never): never {
  throw new Error(`rota de inferência não tratada: ${String(value)}`);
}


/** Config → view do renderer: descarta tudo que é segredo ou detalhe de transporte (F16 §8.1). */
function toProviderView(config: OpenAiProviderConfig): OpenAiProviderView {
  return {
    id: config.id,
    label: config.label,
    base_url: config.baseUrl,
    trust_zone: config.trustZone,
    enabled: config.enabled,
    runtime: config.runtime,
    // O PEM fica no main; a UI só precisa do fingerprint para o usuário conferir.
    tls_fingerprint: config.tlsFingerprint ?? null,
    suspended_reason: config.suspendedReason ?? null,
    declared_at: config.declaredAt,
    declared_zone_history: config.declaredZoneHistory,
  };
}
