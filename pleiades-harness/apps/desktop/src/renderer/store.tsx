import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Context,
  type ReactNode,
} from 'react';
import type {
  ApprovalScope,
  AuditEvent,
  ChatMessage,
  DataArtifact,
  CreateProjectInput,
  CreateWorkspaceInput,
  DiffProposal,
  FileMention,
  ImageAttachment,
  HarnessEvent,
  ModelEndpoint,
  PermissionRequest,
  Persona,
  Project,
  ProjectMoveResult,
  PromptTemplate,
  SavePersonaInput,
  SavePromptTemplateInput,
  Session,
  ImportableSkill,
  SkillInstallResult,
  SkillUpdateResult,
  SkillInstallSource,
  SkillPackage,
  SystemStatus,
  TemplateDeepLink,
  ToolConfigStatus,
  ToolInstallResult,
  ToolPackage,
  ToolRequirementsResult,
  Workspace,
  WorkspaceDeletionCheck,
} from '@pleiades/contracts';
import { parseDataArtifact } from '@pleiades/contracts';
import { getClient } from './client';

// 'nodo' agrega serviços, inventário de modelos e trilha de atividade em abas de uma tela só.
export type View = 'conversa' | 'personas' | 'prompts' | 'rotinas' | 'nodo' | 'skills' | 'config';

/**
 * Abas da tela "Skills & Ferramentas". Vive no store, e não em `Panels.tsx`, porque o seletor
 * de Workspace da Sidebar precisa abrir a tela JÁ na aba `workspaces` ("Gerenciar workspaces…",
 * F19 §9.4) — a aba é destino de navegação, não estado interno do painel.
 */
export type SkillsTab = 'skills' | 'ferramentas' | 'pacotes' | 'workspaces';

/** Texto (+ menções) que um template pediu para inserir na composer da conversa ativa. */
export interface ComposerInsert {
  text: string;
  mentions: FileMention[];
}
export type Theme = 'light' | 'dark';

/**
 * Densidade da interface. O mesmo app é usado num notebook de 13" em oficina e numa
 * workstation de 27" o dia inteiro; as duas situações não pedem o mesmo respiro.
 * `compact` reescreve a escala de espaçamento em theme.css — não é um segundo layout.
 */
export type Density = 'comfortable' | 'compact';

/**
 * F3 — página aberta no leitor Markdown embutido. Ler uma fonte citada no bloco 📚
 * jogava o usuário para fora do app (`shell.openPath` → Obsidian/editor padrão);
 * o leitor mantém a navegação da wiki dentro da conversa. Só leitura: editar
 * continua sendo trabalho do editor externo.
 */
export interface WikiDocRef {
  projectId: string;
  rootPath: string;
  relativePath: string;
  /**
   * Bundle dono da página (F19 Fase 2c). Quando presente, o leitor lê por
   * `readKnowledgeFile`, que resolve contra a raiz do dono — é o que permite abrir uma
   * página da wiki do ambiente, que está fora da pasta do projeto.
   *
   * Ausente = comportamento da F3: leitura ancorada no projeto. Mantido porque a maioria
   * dos pontos que abrem o leitor (menções, árvore de arquivos) não fala em bundles.
   */
  bundleId?: string;
}

export interface ToolCallView {
  tool_call_id: string;
  tool_name: string;
  arguments_payload: Record<string, unknown>;
  status: 'running' | 'succeeded' | 'failed';
  log_lines: string[];
}
export type PermView = PermissionRequest & { resolved?: 'approved' | 'denied' };
/**
 * `startup_notice` é metadado só de exibição do turno em andamento (qual API e em que
 * diretório o harness rodou). Vive fora de `content` de propósito: não é copiado com a
 * mensagem nem persistido — some ao recarregar, como já acontecia antes.
 */
export type UiMessage = ChatMessage & {
  permission_request_ids: string[];
  artifact_ids: string[];
  startup_notice?: { label: string; cwd: string };
};

interface AppState {
  ready: boolean;
  onboarded: boolean;
  theme: Theme;
  density: Density;
  showAgentSteps: boolean;
  /** Override por conversa do toggle de passos; ausência = seguir a configuração do app. */
  stepsOverrides: Record<string, 'show' | 'hide'>;
  /** F5 fase 3: sugestão proativa de handoff quando o contexto passa de 90% (dispensável). */
  suggestHandoff: boolean;
  view: View;
  /** Aba corrente de "Skills & Ferramentas" — ver `SkillsTab`. */
  skillsTab: SkillsTab;
  status: SystemStatus | null;
  models: ModelEndpoint[];
  /** F19 — todos os Workspaces, inclusive arquivados (a aba de gestão precisa deles). */
  workspaces: Workspace[];
  /** O Workspace ativo. `null` só antes do primeiro carregamento. */
  activeWorkspace: Workspace | null;
  /** Troca de Workspace em andamento: o seletor trava e a tela mostra que está recarregando. */
  switchingWorkspace: boolean;
  /**
   * Seletor de Workspace aberto. Mora no store, e não no componente, porque o atalho de
   * troca rápida (§9.1) vale em qualquer view — e a Sidebar, onde o seletor vive, é
   * desmontada fora da conversa. Abrir pelo atalho também traz o usuário de volta a ela.
   */
  workspacePickerOpen: boolean;
  projects: Project[];
  sessions: Session[];
  skills: SkillPackage[];
  tools: ToolPackage[];
  audit: AuditEvent[];
  templates: PromptTemplate[];
  personas: Persona[];
  /** Consumido pela Composer: texto/menções pendentes vindos de um template. */
  pendingInsert: ComposerInsert | null;
  /** Rascunho pré-preenchido para o editor de templates ("Salvar como template"). */
  templateDraft: SavePromptTemplateInput | null;
  /** Página aberta no leitor Markdown embutido (F3), ou null. */
  wikiDoc: WikiDocRef | null;
  /**
   * Deep link `pleiades://template/...` aguardando a view de Prompts (F2 fase 3).
   * A resolução (achar o template, filtrar os parâmetros) acontece no PromptsPanel,
   * que já tem a lista e o cálculo de campos efetivos.
   */
  pendingDeepLink: TemplateDeepLink | null;
  /** Mensagem do toast global (ex.: "Copiado ✓"), ou null se nenhum ativo. */
  toast: string | null;
  /** IDs de sessão com um turno em andamento — liga o botão "Parar" (qualquer rota de inferência). */
  generatingSessions: Set<string>;
  activeSessionId: string | null;
  messages: Record<string, UiMessage[]>;
  toolCalls: Record<string, ToolCallView>;
  artifacts: Record<string, DataArtifact>;
  perms: Record<string, PermView>;
  diffs: Record<string, DiffProposal>;
  pendingApprovals: number;

  setTheme(t: Theme): void;
  setDensity(d: Density): void;
  setShowAgentSteps(v: boolean): void;
  setSessionStepsOverride(sessionId: string, v: 'show' | 'hide' | null): void;
  setSuggestHandoff(v: boolean): void;
  setView(v: View): void;
  setSkillsTab(t: SkillsTab): void;
  /** Abre "Skills & Ferramentas" já na aba pedida (ex.: "Gerenciar workspaces…"). */
  openSkillsTab(t: SkillsTab): void;
  finishOnboarding(): void;
  selectSession(id: string): void;
  newSession(projectId?: string | null): Promise<void>;
  /** Galeria de Personas → "Conversar em projeto": cria a conversa já vinculada. */
  startPersonaChat(personaId: string, projectId: string): Promise<void>;
  savePersona(input: SavePersonaInput): Promise<Persona>;
  deletePersona(personaId: string): Promise<void>;
  /** Importa personas de um JSON exportado; retorna quantas foram adicionadas. */
  importPersonas(json: string): Promise<number>;
  createProject(input: CreateProjectInput): Promise<Project>;
  updateProject(id: string, patch: Partial<Project>): Promise<Project>;
  /** Muda a pasta do projeto no disco e reaponta o registro (a pasta destino deve estar vazia). */
  moveProject(id: string, destPath: string): Promise<ProjectMoveResult>;
  deleteProject(id: string): Promise<void>;
  sendMessage(content: string, mentions: FileMention[], images?: ImageAttachment[]): Promise<void>;
  /** Interrompe o turno em andamento na sessão indicada (botão "Parar" da Composer). */
  stopGeneration(sessionId: string): Promise<void>;
  deleteMessagesFrom(messageId: string): Promise<void>;
  /** F5 — gera o resumo de transição da conversa ativa e abre a sessão continuação. */
  summarizeAndContinue(): Promise<void>;
  patchSession(patch: Partial<Session>): Promise<void>;
  deleteSession(id: string): Promise<void>;
  refreshStatus(): Promise<void>;
  /** Recarrega a lista de sessões (ex.: sessões criadas pelo runner de rotinas F6). */
  refreshSessions(): Promise<void>;
  refreshModels(): Promise<void>;
  /** Recarrega os pacotes de skills instalados (ex.: arquivos copiados manualmente na pasta). */
  refreshSkills(): Promise<void>;
  /** Recarrega personas, templates, skills e ferramentas (após importar um pacote, F9). */
  refreshResources(): Promise<void>;
  /** Recarrega projetos + conversas + auditoria (F17 — importação de pacote de projeto). */
  refreshProjects(): Promise<void>;
  /** Recarrega os pacotes de ferramentas instalados (ex.: arquivos copiados manualmente na pasta). */
  refreshTools(): Promise<void>;

  /* ── Workspaces (F19) ───────────────────────────────────────────────────── */
  /** Recarrega a lista de Workspaces e o ativo, sem tocar no resto do estado. */
  refreshWorkspaces(): Promise<void>;
  /**
   * Troca o Workspace ativo (§9.2). Zera TODO o estado por sessão antes de recarregar as
   * listas — sobreviver à troca significaria mostrar dados do ambiente anterior dentro do
   * novo. Quem chama é responsável por confirmar com o usuário se há turno em andamento (§9.3).
   */
  switchWorkspace(workspaceId: string): Promise<void>;
  setWorkspacePickerOpen(open: boolean): void;
  createWorkspace(input: CreateWorkspaceInput): Promise<Workspace>;
  updateWorkspace(id: string, patch: Partial<Workspace>): Promise<Workspace>;
  setWorkspaceArchived(id: string, archived: boolean): Promise<Workspace>;
  /** Vistoria da exclusão — não escreve nada. Alimenta o diálogo do §9.4. */
  inspectWorkspaceDeletion(id: string): Promise<WorkspaceDeletionCheck>;
  deleteWorkspace(id: string): Promise<void>;
  /** §7.5 — leva uma capacidade instalada a outro ambiente, sem reinstalar da origem. */
  copySkillToWorkspace(packageId: string, targetWorkspaceId: string): Promise<void>;
  copyToolToWorkspace(packageId: string, targetWorkspaceId: string): Promise<void>;
  /** Em quais Workspaces a capacidade existe, e em que versão. */
  listPackagePresence(
    packageId: string,
    kind: 'skill' | 'tool',
  ): Promise<{ workspace_id: string; version: string }[]>;

  installSkill(source: SkillInstallSource): Promise<SkillInstallResult>;
  /** Reinstala por cima, mantendo a pasta. `source` omitido usa a origem gravada. */
  updateSkill(packageId: string, source?: SkillInstallSource): Promise<SkillUpdateResult>;
  setSkillEnabled(packageId: string, enabled: boolean): Promise<void>;
  removeSkill(packageId: string): Promise<void>;
  listImportableSkills(): Promise<ImportableSkill[]>;
  importSkill(name: string): Promise<void>;
  installTool(source: SkillInstallSource): Promise<ToolInstallResult>;
  setToolEnabled(toolId: string, enabled: boolean): Promise<void>;
  removeTool(toolId: string): Promise<void>;
  checkToolRequirements(toolId: string): Promise<ToolRequirementsResult>;
  getToolConfig(toolId: string): Promise<ToolConfigStatus>;
  setToolConfig(
    toolId: string,
    values: Record<string, string | number | boolean>,
    secrets?: Record<string, string | null>,
  ): Promise<ToolConfigStatus>;
  resolvePermission(id: string, decision: 'approved' | 'denied', scope: ApprovalScope): Promise<void>;
  resolveDiff(proposalId: string, decisions: Record<string, 'approved' | 'rejected'>): Promise<void>;
  reloadAudit(): Promise<void>;

  saveTemplate(input: SavePromptTemplateInput): Promise<PromptTemplate>;
  deleteTemplate(templateId: string): Promise<void>;
  importTemplates(json: string): Promise<number>;
  useTemplate(templateId: string, text: string, mentions: FileMention[]): void;
  /** Insere texto na composer da conversa ativa (ex.: perguntas quebra-gelo), sem enviar. */
  insertToComposer(text: string, mentions?: FileMention[]): void;
  openTemplateEditor(draft: SavePromptTemplateInput): void;
  /** Abre uma página Markdown do projeto no leitor embutido (F3). */
  openWikiDoc(ref: WikiDocRef): void;
  closeWikiDoc(): void;
  clearTemplateDraft(): void;
  clearPendingDeepLink(): void;
  clearPendingInsert(): void;
  /** Mostra o toast global por ~2.2s (ex.: confirmação de cópia). */
  showToast(message: string): void;
}

/**
 * Vite pode recarregar `store.tsx` e seus consumidores em instantes distintos. Se cada
 * avaliação criar outro Context, um hook antigo deixa de enxergar o Provider novo e toda
 * a raiz cai com "useApp must be used within AppProvider". A identidade global sobrevive
 * ao HMR; num processo normal ela continua sendo criada uma única vez.
 */
interface AppContextGlobal {
  __PLEIADES_APP_CONTEXT_V1__?: Context<AppState | null>;
}
const contextGlobal = globalThis as typeof globalThis & AppContextGlobal;
const Ctx = contextGlobal.__PLEIADES_APP_CONTEXT_V1__ ?? createContext<AppState | null>(null);
contextGlobal.__PLEIADES_APP_CONTEXT_V1__ = Ctx;

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error('useApp must be used within AppProvider');
  return v;
}

export function useActiveSession(): Session | null {
  const { sessions, activeSessionId } = useApp();
  return sessions.find((s) => s.session_id === activeSessionId) ?? null;
}

export function useActiveProject(): Project | null {
  const { projects } = useApp();
  const session = useActiveSession();
  if (!session?.project_id) return null;
  return projects.find((p) => p.project_id === session.project_id) ?? null;
}

/** Toggle de passos efetivo da conversa ativa: override local se houver, senão a config do app. */
export function useEffectiveShowAgentSteps(): boolean {
  const { showAgentSteps, stepsOverrides } = useApp();
  const session = useActiveSession();
  const override = session ? stepsOverrides[session.session_id] : undefined;
  return override ? override === 'show' : showAgentSteps;
}

const ls = {
  get: (k: string): string | null => {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set: (k: string, v: string): void => {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* ignore */
    }
  },
};

export function AppProvider({ children }: { children: ReactNode }): JSX.Element {
  const client = useMemo(() => getClient(), []);

  const [ready, setReady] = useState(false);
  const [onboarded, setOnboarded] = useState(ls.get('pleiades.onboarded') === '1');
  const [theme, setThemeState] = useState<Theme>((ls.get('pleiades.theme') as Theme) || 'light');
  const [density, setDensityState] = useState<Density>((ls.get('pleiades.density') as Density) || 'comfortable');
  const [showAgentSteps, setShowAgentStepsState] = useState<boolean>(ls.get('pleiades.show_agent_steps') !== '0');
  const [stepsOverrides, setStepsOverridesState] = useState<Record<string, 'show' | 'hide'>>(() => {
    try {
      const raw = ls.get('pleiades.show_agent_steps.overrides');
      const parsed: unknown = raw ? JSON.parse(raw) : null;
      if (!parsed || typeof parsed !== 'object') return {};
      const out: Record<string, 'show' | 'hide'> = {};
      for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
        if (v === 'show' || v === 'hide') out[k] = v;
      }
      return out;
    } catch {
      return {};
    }
  });
  const [suggestHandoff, setSuggestHandoffState] = useState<boolean>(ls.get('pleiades.suggest_handoff') !== '0');
  const [view, setView] = useState<View>('conversa');
  const [skillsTab, setSkillsTab] = useState<SkillsTab>('skills');

  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [models, setModels] = useState<ModelEndpoint[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWorkspace, setActiveWorkspaceState] = useState<Workspace | null>(null);
  const [switchingWorkspace, setSwitchingWorkspace] = useState(false);
  const [workspacePickerOpen, setWorkspacePickerOpen] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [skills, setSkills] = useState<SkillPackage[]>([]);
  const [tools, setTools] = useState<ToolPackage[]>([]);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [templates, setTemplates] = useState<PromptTemplate[]>([]);
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [pendingInsert, setPendingInsert] = useState<ComposerInsert | null>(null);
  const [templateDraft, setTemplateDraft] = useState<SavePromptTemplateInput | null>(null);
  const [wikiDoc, setWikiDoc] = useState<WikiDocRef | null>(null);
  const [pendingDeepLink, setPendingDeepLink] = useState<TemplateDeepLink | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  /** Sessões com um turno em andamento — liga o botão "Parar" da Composer independente do
   *  caminho de inferência (Pi/Ollama/Server têm semânticas de `streaming` diferentes). */
  const [generatingSessions, setGeneratingSessions] = useState<Set<string>>(new Set());

  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Record<string, UiMessage[]>>({});
  const [toolCalls, setToolCalls] = useState<Record<string, ToolCallView>>({});
  const [artifacts, setArtifacts] = useState<Record<string, DataArtifact>>({});
  const [perms, setPerms] = useState<Record<string, PermView>>({});
  const [diffs, setDiffs] = useState<Record<string, DiffProposal>>({});

  const currentMsg = useRef<Record<string, string>>({});

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.setAttribute('data-density', density);
  }, [density]);

  const setTheme = useCallback((t: Theme) => {
    setThemeState(t);
    ls.set('pleiades.theme', t);
  }, []);

  const setDensity = useCallback((d: Density) => {
    setDensityState(d);
    ls.set('pleiades.density', d);
  }, []);

  const setShowAgentSteps = useCallback((v: boolean) => {
    setShowAgentStepsState(v);
    ls.set('pleiades.show_agent_steps', v ? '1' : '0');
  }, []);

  const setSessionStepsOverride = useCallback((sessionId: string, v: 'show' | 'hide' | null) => {
    setStepsOverridesState((prev) => {
      const next = { ...prev };
      if (v === null) delete next[sessionId];
      else next[sessionId] = v;
      ls.set('pleiades.show_agent_steps.overrides', JSON.stringify(next));
      return next;
    });
  }, []);

  const setSuggestHandoff = useCallback((v: boolean) => {
    setSuggestHandoffState(v);
    ls.set('pleiades.suggest_handoff', v ? '1' : '0');
  }, []);

  const finishOnboarding = useCallback(() => {
    setOnboarded(true);
    ls.set('pleiades.onboarded', '1');
  }, []);

  const openSkillsTab = useCallback((t: SkillsTab) => {
    setSkillsTab(t);
    setView('skills');
  }, []);

  // Troca rápida de Workspace (§9.1). Cmd/Ctrl+Shift+E: `W` fecharia a janela no Electron e
  // `K` já é convenção de paleta de comandos, que este app não tem — mas pode vir a ter.
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (e.key.toLowerCase() !== 'e' || !e.shiftKey || !(e.metaKey || e.ctrlKey)) return;
      e.preventDefault();
      setView('conversa');
      setWorkspacePickerOpen(true);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // Initial load.
  useEffect(() => {
    let alive = true;
    void (async () => {
      const [st, md, pj, se, sk, tl, au, tpl, ps, ws, aws] = await Promise.all([
        client.getSystemStatus(),
        client.listModels(),
        client.listProjects(),
        client.listSessions(),
        client.listSkillPackages(),
        client.listToolPackages(),
        client.listAuditEvents(),
        client.listPromptTemplates(),
        client.listPersonas(),
        client.listWorkspaces(true),
        client.getActiveWorkspace(),
      ]);
      if (!alive) return;
      setStatus(st);
      setModels(md);
      setWorkspaces(ws);
      setActiveWorkspaceState(aws);
      setProjects(pj);
      setSessions(se);
      setSkills(sk);
      setTools(tl);
      setAudit(au);
      setTemplates(tpl);
      setPersonas(ps);
      const first = se[0]?.session_id ?? null;
      setActiveSessionId(first);
      if (first) {
        const msgs = await client.getMessages(first);
        setArtifacts((prev) => ({ ...prev, ...collectArtifacts(msgs) }));
        setMessages((m) => ({ ...m, [first]: msgs.map(toUi) }));
      }
      setReady(true);
    })();
    return () => {
      alive = false;
    };
  }, [client]);

  // Deep link pleiades:// (F2 fase 3). Drena o pendente na montagem — cobre o cold
  // start, em que o link chega antes do renderer existir — e a cada aviso do main.
  // Só o Electron tem a ponte; no preview:web não há esquema de protocolo.
  useEffect(() => {
    const bridge = window.pleiades;
    if (!bridge) return;
    let alive = true;
    const drain = (): void => {
      void bridge.consumeDeepLink().then((link) => {
        if (!alive || !link) return;
        setPendingDeepLink(link);
        setView('prompts');
      });
    };
    drain();
    const off = bridge.onDeepLink(drain);
    return () => {
      alive = false;
      off();
    };
  }, []);

  // Live harness events (RF-008 → UI).
  useEffect(() => {
    const off = client.onHarnessEvent((e: HarnessEvent) => handleEvent(e));
    return off;

    function handleEvent(e: HarnessEvent): void {
      const sid = e.session_id;
      switch (e.type) {
        case 'message': {
          const p = e.payload as {
            message_id: string;
            content?: string;
            role?: string;
            streaming?: boolean;
            model?: string;
            inference_path?: ChatMessage['inference_path'];
            bundle_sources?: string[];
            startup_notice?: { label: string; cwd: string };
          };
          setMessages((all) => {
            const list = all[sid] ? [...all[sid]!] : [];
            const idx = list.findIndex((m) => m.message_id === p.message_id);
            if (idx === -1) {
              currentMsg.current[sid] = p.message_id;
              list.push({
                message_id: p.message_id,
                session_id: sid,
                role: 'assistant',
                content: p.content ?? '',
                mentions: [],
                model: p.model,
                inference_path: p.inference_path,
                streaming: p.streaming ?? false,
                created_at: e.timestamp,
                tool_call_ids: [],
                diff_proposal_id: null,
                permission_request_ids: [],
                artifact_ids: [],
                startup_notice: p.startup_notice,
              });
            } else {
              const next = { ...list[idx]! };
              if (typeof p.content === 'string') next.content = p.content;
              if (p.startup_notice) next.startup_notice = p.startup_notice;
              // F3 — bloco 📚 Fontes: chega num evento próprio ao final do turno agêntico.
              if (Array.isArray(p.bundle_sources)) next.bundle_sources = p.bundle_sources;
              list[idx] = next;
            }
            return { ...all, [sid]: list };
          });
          break;
        }
        case 'token': {
          const p = e.payload as { message_id: string; text: string };
          setMessages((all) => {
            const list = all[sid] ? [...all[sid]!] : [];
            const idx = list.findIndex((m) => m.message_id === p.message_id);
            if (idx >= 0) list[idx] = { ...list[idx]!, content: list[idx]!.content + p.text };
            return { ...all, [sid]: list };
          });
          break;
        }
        case 'tool_call_start': {
          const tc = e.payload as ToolCallView & { arguments_payload: Record<string, unknown> };
          setToolCalls((m) => ({
            ...m,
            [tc.tool_call_id]: {
              tool_call_id: tc.tool_call_id,
              tool_name: tc.tool_name,
              arguments_payload: tc.arguments_payload,
              status: 'running',
              log_lines: [],
            },
          }));
          attachToCurrent(sid, (msg) => {
            if (!msg.tool_call_ids.includes(tc.tool_call_id))
              msg.tool_call_ids = [...msg.tool_call_ids, tc.tool_call_id];
          });
          break;
        }
        case 'tool_call_end': {
          const p = e.payload as {
            tool_call_id: string;
            status: ToolCallView['status'];
            log_lines: string[];
          };
          setToolCalls((m) => {
            const prev = m[p.tool_call_id];
            if (!prev) return m;
            return { ...m, [p.tool_call_id]: { ...prev, status: p.status, log_lines: p.log_lines } };
          });
          break;
        }
        case 'artifact': {
          const p = e.payload as { tool_call_id: string; artifact: unknown };
          const artifact = parseDataArtifact(p.artifact);
          if (!artifact) break;
          setArtifacts((m) => ({ ...m, [artifact.artifact_id]: artifact }));
          attachToCurrent(sid, (msg) => {
            if (!msg.artifact_ids.includes(artifact.artifact_id))
              msg.artifact_ids = [...msg.artifact_ids, artifact.artifact_id];
          });
          break;
        }
        case 'permission_request': {
          const req = e.payload as PermissionRequest;
          setPerms((m) => ({ ...m, [req.request_id]: req }));
          attachToCurrent(sid, (msg) => {
            msg.permission_request_ids = [...msg.permission_request_ids, req.request_id];
          });
          break;
        }
        case 'diff_proposal': {
          const dp = e.payload as DiffProposal;
          setDiffs((m) => ({ ...m, [dp.proposal_id]: dp }));
          attachToCurrent(sid, (msg) => {
            msg.diff_proposal_id = dp.proposal_id;
          });
          break;
        }
        case 'done': {
          const p = e.payload as { message_id: string };
          setMessages((all) => {
            const list = all[sid] ? [...all[sid]!] : [];
            const idx = list.findIndex((m) => m.message_id === p.message_id);
            if (idx >= 0)
              list[idx] = { ...list[idx]!, streaming: false, completed_at: e.timestamp };
            return { ...all, [sid]: list };
          });
          delete currentMsg.current[sid];
          setGeneratingSessions((prev) => {
            if (!prev.has(sid)) return prev;
            const next = new Set(prev);
            next.delete(sid);
            return next;
          });
          // refresh sessions order (last_activity_at) + audit
          void client.listSessions().then(setSessions);
          break;
        }
        case 'error':
          break;
      }
    }

    function attachToCurrent(sid: string, mutate: (m: UiMessage) => void): void {
      const mid = currentMsg.current[sid];
      if (!mid) return;
      setMessages((all) => {
        const list = all[sid] ? [...all[sid]!] : [];
        const idx = list.findIndex((m) => m.message_id === mid);
        if (idx >= 0) {
          const copy = { ...list[idx]! };
          mutate(copy);
          list[idx] = copy;
        }
        return { ...all, [sid]: list };
      });
    }
  }, [client]);

  const selectSession = useCallback(
    (id: string) => {
      setActiveSessionId(id);
      setView('conversa');
      if (!messages[id]) {
        void client.getMessages(id).then((m) => {
          setArtifacts((prev) => ({ ...prev, ...collectArtifacts(m) }));
          setMessages((all) => ({ ...all, [id]: m.map(toUi) }));
        });
      }
    },
    [client, messages],
  );

  const newSession = useCallback(
    async (projectId?: string | null) => {
      const s = await client.createSession({ project_id: projectId ?? null });
      setSessions((prev) => [s, ...prev]);
      setMessages((m) => ({ ...m, [s.session_id]: [] }));
      setActiveSessionId(s.session_id);
      setView('conversa');
    },
    [client],
  );

  const startPersonaChat = useCallback(
    async (personaId: string, projectId: string) => {
      const s = await client.createSession({ persona_id: personaId, project_id: projectId });
      setSessions((prev) => [s, ...prev]);
      setMessages((m) => ({ ...m, [s.session_id]: [] }));
      setActiveSessionId(s.session_id);
      setView('conversa');
      // last_used_at da persona mudou no backend.
      void client.listPersonas().then(setPersonas);
    },
    [client],
  );

  const savePersona = useCallback(
    async (input: SavePersonaInput): Promise<Persona> => {
      const persona = await client.savePersona(input);
      setPersonas(await client.listPersonas());
      void reloadAudit();
      return persona;
    },
    [client],
  );

  const deletePersona = useCallback(
    async (personaId: string) => {
      await client.deletePersona(personaId);
      setPersonas((list) => list.filter((p) => p.persona_id !== personaId));
      void reloadAudit();
    },
    [client],
  );

  const createProject = useCallback(
    async (input: CreateProjectInput): Promise<Project> => {
      const p = await client.createProject(input);
      setProjects((prev) => [...prev, p]);
      return p;
    },
    [client],
  );

  const updateProject = useCallback(
    async (id: string, patch: Partial<Project>): Promise<Project> => {
      const p = await client.updateProject(id, patch);
      setProjects((prev) => prev.map((proj) => (proj.project_id === id ? p : proj)));
      return p;
    },
    [client],
  );

  const moveProject = useCallback(
    async (id: string, destPath: string): Promise<ProjectMoveResult> => {
      const result = await client.moveProject(id, destPath);
      setProjects((prev) => prev.map((proj) => (proj.project_id === id ? result.project : proj)));
      void reloadAudit();
      return result;
    },
    [client],
  );

  const deleteProject = useCallback(
    async (id: string): Promise<void> => {
      await client.deleteProject(id);
      setProjects((prev) => prev.filter((proj) => proj.project_id !== id));
      setSessions((prev) => {
        const next = prev.filter((s) => s.project_id !== id);
        if (activeSessionId && !next.some((s) => s.session_id === activeSessionId)) {
          setActiveSessionId(next[0]?.session_id ?? null);
        }
        return next;
      });
    },
    [activeSessionId, client],
  );

  const sendMessage = useCallback(
    async (content: string, mentions: FileMention[], images: ImageAttachment[] = []) => {
      const sid = activeSessionId;
      if (!sid) return;
      const userMsg: UiMessage = {
        message_id: `local_${Date.now()}`,
        session_id: sid,
        role: 'user',
        content,
        mentions,
        ...(images.length > 0 ? { images } : {}),
        streaming: false,
        created_at: new Date().toISOString(),
        tool_call_ids: [],
        diff_proposal_id: null,
        permission_request_ids: [],
        artifact_ids: [],
      };
      setMessages((all) => ({ ...all, [sid]: [...(all[sid] ?? []), userMsg] }));
      setGeneratingSessions((prev) => new Set(prev).add(sid));
      await client.sendMessage({ session_id: sid, content, mentions, ...(images.length > 0 ? { images } : {}) });
    },
    [activeSessionId, client],
  );

  const stopGeneration = useCallback(
    async (sessionId: string) => {
      await client.stopGeneration(sessionId);
    },
    [client],
  );

  const summarizeAndContinue = useCallback(async () => {
    const sid = activeSessionId;
    if (!sid) return;
    const { from, to } = await client.summarizeAndContinue(sid);
    const msgs = await client.getMessages(to.session_id);
    setSessions((prev) => [to, ...prev.map((s) => (s.session_id === from.session_id ? from : s))]);
    setArtifacts((prev) => ({ ...prev, ...collectArtifacts(msgs) }));
    setMessages((all) => ({ ...all, [to.session_id]: msgs.map(toUi) }));
    setActiveSessionId(to.session_id);
    setView('conversa');
    void client.listAuditEvents().then(setAudit);
  }, [activeSessionId, client]);

  const deleteMessagesFrom = useCallback(
    async (messageId: string) => {
      const sid = activeSessionId;
      if (!sid) return;
      const current = messages[sid] ?? [];
      const idx = current.findIndex((m) => m.message_id === messageId);
      let targetId = messageId;

      if (messageId.startsWith('local_') && idx >= 0) {
        const persisted = await client.getMessages(sid);
        targetId = persisted[idx]?.message_id ?? messageId;
      }

      const remaining = await client.deleteMessagesFrom(sid, targetId);
      setArtifacts((prev) => ({ ...prev, ...collectArtifacts(remaining) }));
      setMessages((all) => ({ ...all, [sid]: remaining.map(toUi) }));
      void client.listSessions().then(setSessions);
      void client.listAuditEvents().then(setAudit);
    },
    [activeSessionId, client, messages],
  );

  const patchSession = useCallback(
    async (patch: Partial<Session>) => {
      if (!activeSessionId) return;
      const updated = await client.updateSession(activeSessionId, patch);
      setSessions((prev) => prev.map((s) => (s.session_id === updated.session_id ? updated : s)));
    },
    [activeSessionId, client],
  );

  const deleteSession = useCallback(
    async (id: string) => {
      // rascunho do composer da sessão excluída não deve sobrar no storage,
      // e imagens coladas ainda não enviadas não devem sobrar no disco
      // (descarte antes do deleteSession: o fallback por origin do backend
      // precisa da sessão ainda existente para resolver o caminho)
      try {
        const key = `pleiades.composer-draft.${id}`;
        const raw = localStorage.getItem(key);
        if (raw) {
          const draft = JSON.parse(raw) as { images?: { image_id: string; relative_path: string }[] };
          for (const img of draft.images ?? []) {
            void client.discardPastedImage(img.image_id, { session_id: id, relative_path: img.relative_path });
          }
        }
        localStorage.removeItem(key);
      } catch {
        /* storage indisponível/corrompido: sem rascunho a limpar */
      }
      await client.deleteSession(id);
      setSessionStepsOverride(id, null);
      setSessions((prev) => {
        const next = prev.filter((s) => s.session_id !== id);
        if (activeSessionId === id) setActiveSessionId(next[0]?.session_id ?? null);
        return next;
      });
    },
    [activeSessionId, client, setSessionStepsOverride],
  );

  const refreshStatus = useCallback(async () => {
    setStatus(await client.getSystemStatus());
  }, [client]);

  const refreshSessions = useCallback(async () => {
    setSessions(await client.listSessions());
  }, [client]);

  const refreshModels = useCallback(async () => {
    setModels(await client.refreshModels());
  }, [client]);

  const refreshSkills = useCallback(async () => {
    setSkills(await client.listSkillPackages());
  }, [client]);

  const refreshTools = useCallback(async () => {
    setTools(await client.listToolPackages());
  }, [client]);

  /**
   * Recarrega projetos, conversas e auditoria. Usado pela importação de pacote de projeto
   * (F17), que traz um caso inteiro de uma vez — sem isto a Sidebar só mostraria o projeto
   * novo depois de reabrir o app.
   */
  const refreshProjects = useCallback(async () => {
    const [pj, se, au] = await Promise.all([
      client.listProjects(),
      client.listSessions(),
      client.listAuditEvents(),
    ]);
    setProjects(pj);
    setSessions(se);
    setAudit(au);
  }, [client]);

  /**
   * Recarrega os quatro tipos de recurso de uma vez. Usado pela importação de pacote
   * (F9), que pode mexer em todos eles num único fluxo.
   */
  const refreshResources = useCallback(async () => {
    const [ps, tpl, sk, tl] = await Promise.all([
      client.listPersonas(),
      client.listPromptTemplates(),
      client.listSkillPackages(),
      client.listToolPackages(),
    ]);
    setPersonas(ps);
    setTemplates(tpl);
    setSkills(sk);
    setTools(tl);
  }, [client]);

  const reloadAudit = useCallback(async () => {
    setAudit(await client.listAuditEvents());
  }, [client]);

  /* ── Workspaces (F19) ─────────────────────────────────────────────────────
   * `listWorkspaces(true)` sempre: a aba de gestão precisa dos arquivados, e o seletor
   * filtra na exibição. Uma lista só evita duas fontes de verdade divergindo. */
  const refreshWorkspaces = useCallback(async () => {
    const [list, active] = await Promise.all([client.listWorkspaces(true), client.getActiveWorkspace()]);
    setWorkspaces(list);
    setActiveWorkspaceState(active);
  }, [client]);

  /**
   * A troca é UMA operação: ativar → zerar → recarregar → escolher conversa. Estado parcial
   * no meio disso é o bug difícil que o §9.2 antecipa, então a zeragem acontece toda junta,
   * antes de qualquer `await` de recarga.
   */
  const switchWorkspace = useCallback(
    async (workspaceId: string) => {
      if (workspaceId === activeWorkspace?.workspace_id) return;
      setSwitchingWorkspace(true);
      try {
        const ws = await client.setActiveWorkspace(workspaceId);

        // Tudo o que é por sessão morre aqui — inclusive o rastro de qual mensagem estava
        // recebendo tokens, que é um ref e não seria limpo por re-render.
        currentMsg.current = {};
        setActiveSessionId(null);
        setMessages({});
        setToolCalls({});
        setArtifacts({});
        setPerms({});
        setDiffs({});
        setGeneratingSessions(new Set());
        setPendingInsert(null);
        setTemplateDraft(null);
        setPendingDeepLink(null);
        setWikiDoc(null);
        setActiveWorkspaceState(ws);

        const [pj, se, sk, tl, au, tpl, ps, list] = await Promise.all([
          client.listProjects(),
          client.listSessions(),
          client.listSkillPackages(),
          client.listToolPackages(),
          client.listAuditEvents(),
          client.listPromptTemplates(),
          client.listPersonas(),
          client.listWorkspaces(true),
        ]);
        setProjects(pj);
        setSessions(se);
        setSkills(sk);
        setTools(tl);
        setAudit(au);
        setTemplates(tpl);
        setPersonas(ps);
        setWorkspaces(list);

        // Restaura a conversa: a mais recente do novo ambiente, como no boot.
        const first = se[0]?.session_id ?? null;
        setActiveSessionId(first);
        if (first) {
          const msgs = await client.getMessages(first);
          setArtifacts((prev) => ({ ...prev, ...collectArtifacts(msgs) }));
          setMessages((m) => ({ ...m, [first]: msgs.map(toUi) }));
        }
      } finally {
        setSwitchingWorkspace(false);
      }
    },
    [activeWorkspace?.workspace_id, client],
  );

  const createWorkspace = useCallback(
    async (input: CreateWorkspaceInput): Promise<Workspace> => {
      const ws = await client.createWorkspace(input);
      setWorkspaces(await client.listWorkspaces(true));
      void reloadAudit();
      return ws;
    },
    [client, reloadAudit],
  );

  const updateWorkspace = useCallback(
    async (id: string, patch: Partial<Workspace>): Promise<Workspace> => {
      const ws = await client.updateWorkspace(id, patch);
      setWorkspaces((list) => list.map((w) => (w.workspace_id === id ? ws : w)));
      setActiveWorkspaceState((cur) => (cur?.workspace_id === id ? ws : cur));
      return ws;
    },
    [client],
  );

  const setWorkspaceArchived = useCallback(
    async (id: string, archived: boolean): Promise<Workspace> => {
      const ws = await client.setWorkspaceArchived(id, archived);
      setWorkspaces((list) => list.map((w) => (w.workspace_id === id ? ws : w)));
      void reloadAudit();
      return ws;
    },
    [client, reloadAudit],
  );

  const inspectWorkspaceDeletion = useCallback(
    (id: string) => client.inspectWorkspaceDeletion(id),
    [client],
  );

  const deleteWorkspace = useCallback(
    async (id: string) => {
      await client.deleteWorkspace(id);
      setWorkspaces((list) => list.filter((w) => w.workspace_id !== id));
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const copySkillToWorkspace = useCallback(
    async (packageId: string, targetWorkspaceId: string) => {
      // A cópia é para OUTRO ambiente: a lista visível (a do ativo) não muda.
      await client.copySkillPackageToWorkspace(packageId, targetWorkspaceId);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const copyToolToWorkspace = useCallback(
    async (packageId: string, targetWorkspaceId: string) => {
      await client.copyToolPackageToWorkspace(packageId, targetWorkspaceId);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const listPackagePresence = useCallback(
    (packageId: string, kind: 'skill' | 'tool') => client.listPackagePresence(packageId, kind),
    [client],
  );

  const installSkill = useCallback(
    async (source: SkillInstallSource): Promise<SkillInstallResult> => {
      const result = await client.installSkillPackage(source);
      setSkills(result.packages);
      void reloadAudit();
      return result;
    },
    [client, reloadAudit],
  );

  const updateSkill = useCallback(
    async (packageId: string, source?: SkillInstallSource): Promise<SkillUpdateResult> => {
      const result = await client.updateSkillPackage(packageId, source);
      setSkills(result.packages);
      void reloadAudit();
      return result;
    },
    [client, reloadAudit],
  );

  const setSkillEnabled = useCallback(
    async (packageId: string, enabled: boolean) => {
      setSkills((list) =>
        list.map((s) => (s.skill_package_id === packageId ? { ...s, enabled } : s)),
      );
      const updated = await client.setSkillPackageEnabled(packageId, enabled);
      setSkills(updated);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const removeSkill = useCallback(
    async (packageId: string) => {
      const updated = await client.removeSkillPackage(packageId);
      setSkills(updated);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const listImportableSkills = useCallback(() => client.listImportableSkills(), [client]);

  const importSkill = useCallback(
    async (name: string) => {
      const updated = await client.importSkill(name);
      setSkills(updated);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const installTool = useCallback(
    async (source: SkillInstallSource): Promise<ToolInstallResult> => {
      const result = await client.installToolPackage(source);
      setTools(result.packages);
      void reloadAudit();
      return result;
    },
    [client, reloadAudit],
  );

  const setToolEnabled = useCallback(
    async (toolId: string, enabled: boolean) => {
      setTools((list) =>
        list.map((t) => (t.tool_package_id === toolId ? { ...t, enabled } : t)),
      );
      const updated = await client.setToolPackageEnabled(toolId, enabled);
      setTools(updated);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const removeTool = useCallback(
    async (toolId: string) => {
      const updated = await client.removeToolPackage(toolId);
      setTools(updated);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const checkToolRequirements = useCallback(
    (toolId: string) => client.checkToolRequirements(toolId),
    [client],
  );

  const getToolConfig = useCallback((toolId: string) => client.getToolConfig(toolId), [client]);

  const setToolConfig = useCallback(
    async (toolId: string, values: Record<string, string | number | boolean>, secrets?: Record<string, string | null>) => {
      const status = await client.setToolConfig(toolId, values, secrets);
      void reloadAudit();
      return status;
    },
    [client, reloadAudit],
  );

  const resolvePermission = useCallback(
    async (id: string, decision: 'approved' | 'denied', scope: ApprovalScope) => {
      setPerms((m) => (m[id] ? { ...m, [id]: { ...m[id]!, resolved: decision } } : m));
      await client.resolvePermission(id, decision, scope);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const resolveDiff = useCallback(
    async (proposalId: string, decisions: Record<string, 'approved' | 'rejected'>) => {
      setDiffs((m) => {
        const dp = m[proposalId];
        if (!dp) return m;
        return {
          ...m,
          [proposalId]: {
            ...dp,
            files: dp.files.map((f) => ({ ...f, decision: decisions[f.file_id] ?? f.decision })),
          },
        };
      });
      await client.resolveDiff(proposalId, decisions);
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const saveTemplate = useCallback(
    async (input: SavePromptTemplateInput): Promise<PromptTemplate> => {
      const tpl = await client.savePromptTemplate(input);
      setTemplates(await client.listPromptTemplates());
      void reloadAudit();
      return tpl;
    },
    [client, reloadAudit],
  );

  const deleteTemplate = useCallback(
    async (templateId: string) => {
      await client.deletePromptTemplate(templateId);
      setTemplates((list) => list.filter((t) => t.template_id !== templateId));
      void reloadAudit();
    },
    [client, reloadAudit],
  );

  const importPersonas = useCallback(
    async (json: string): Promise<number> => {
      const before = personas.length;
      const list = await client.importPersonas(json);
      setPersonas(list);
      void reloadAudit();
      return list.length - before;
    },
    [client, reloadAudit, personas.length],
  );

  const importTemplates = useCallback(
    async (json: string): Promise<number> => {
      const before = templates.length;
      const list = await client.importPromptTemplates(json);
      setTemplates(list);
      void reloadAudit();
      return list.length - before;
    },
    [client, reloadAudit, templates.length],
  );

  /** Entrega o corpo preenchido à Composer da conversa ativa e registra o uso. */
  const useTemplate = useCallback(
    (templateId: string, text: string, mentions: FileMention[]) => {
      setPendingInsert({ text, mentions });
      setView('conversa');
      setTemplates((list) =>
        list.map((t) => (t.template_id === templateId ? { ...t, usage_count: t.usage_count + 1 } : t)),
      );
      void client.markTemplateUsed(templateId);
    },
    [client],
  );

  const insertToComposer = useCallback((text: string, mentions: FileMention[] = []) => {
    setPendingInsert({ text, mentions });
  }, []);

  const openTemplateEditor = useCallback((draft: SavePromptTemplateInput) => {
    setTemplateDraft(draft);
    setView('prompts');
  }, []);

  const openWikiDoc = useCallback((ref: WikiDocRef) => setWikiDoc(ref), []);
  const closeWikiDoc = useCallback(() => setWikiDoc(null), []);

  const clearTemplateDraft = useCallback(() => setTemplateDraft(null), []);
  const clearPendingDeepLink = useCallback(() => setPendingDeepLink(null), []);
  const clearPendingInsert = useCallback(() => setPendingInsert(null), []);

  const toastTimerRef = useRef<number | null>(null);
  const showToast = useCallback((message: string) => {
    setToast(message);
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      toastTimerRef.current = null;
    }, 2200);
  }, []);

  const pendingApprovals =
    Object.values(perms).filter((p) => !p.resolved).length +
    Object.values(diffs).filter((d) => d.files.some((f) => f.decision === 'pending')).length;

  const value: AppState = {
    ready,
    onboarded,
    theme,
    density,
    showAgentSteps,
    stepsOverrides,
    suggestHandoff,
    view,
    skillsTab,
    status,
    models,
    workspaces,
    activeWorkspace,
    switchingWorkspace,
    workspacePickerOpen,
    projects,
    sessions,
    skills,
    tools,
    audit,
    templates,
    personas,
    pendingInsert,
    templateDraft,
    wikiDoc,
    pendingDeepLink,
    toast,
    generatingSessions,
    activeSessionId,
    messages,
    toolCalls,
    artifacts,
    perms,
    diffs,
    pendingApprovals,
    setTheme,
    setDensity,
    setShowAgentSteps,
    setSessionStepsOverride,
    setSuggestHandoff,
    setView,
    setSkillsTab,
    openSkillsTab,
    finishOnboarding,
    selectSession,
    newSession,
    startPersonaChat,
    savePersona,
    deletePersona,
    importPersonas,
    createProject,
    updateProject,
    moveProject,
    deleteProject,
    sendMessage,
    stopGeneration,
    deleteMessagesFrom,
    summarizeAndContinue,
    patchSession,
    deleteSession,
    refreshStatus,
    refreshSessions,
    refreshModels,
    refreshSkills,
    refreshTools,
    refreshResources,
    refreshProjects,
    refreshWorkspaces,
    switchWorkspace,
    setWorkspacePickerOpen,
    createWorkspace,
    updateWorkspace,
    setWorkspaceArchived,
    inspectWorkspaceDeletion,
    deleteWorkspace,
    copySkillToWorkspace,
    copyToolToWorkspace,
    listPackagePresence,
    installSkill,
    updateSkill,
    setSkillEnabled,
    removeSkill,
    listImportableSkills,
    importSkill,
    installTool,
    setToolEnabled,
    removeTool,
    checkToolRequirements,
    getToolConfig,
    setToolConfig,
    resolvePermission,
    resolveDiff,
    reloadAudit,
    saveTemplate,
    deleteTemplate,
    importTemplates,
    useTemplate,
    insertToComposer,
    openTemplateEditor,
    openWikiDoc,
    closeWikiDoc,
    clearTemplateDraft,
    clearPendingDeepLink,
    clearPendingInsert,
    showToast,
  };

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

function toUi(m: ChatMessage): UiMessage {
  // Artefatos (tabelas/gráficos, F4) persistidos com a mensagem voltam como artifact_ids;
  // o dicionário `artifacts` do estado é populado no carregamento (ver hydrateArtifacts).
  const artifactIds = (m.artifacts ?? [])
    .map(parseDataArtifact)
    .filter((a): a is DataArtifact => a !== null)
    .map((a) => a.artifact_id);
  return { ...m, permission_request_ids: [], artifact_ids: [...new Set(artifactIds)] };
}

/** Extrai os artefatos persistidos de mensagens carregadas, para o dicionário do estado. */
function collectArtifacts(msgs: ChatMessage[]): Record<string, DataArtifact> {
  const out: Record<string, DataArtifact> = {};
  for (const m of msgs) {
    for (const candidate of m.artifacts ?? []) {
      const artifact = parseDataArtifact(candidate);
      if (artifact) out[artifact.artifact_id] = artifact;
    }
  }
  return out;
}
