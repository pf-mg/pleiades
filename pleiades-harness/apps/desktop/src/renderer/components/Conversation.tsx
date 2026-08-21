import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { AlertTriangle, Bot, ChevronDown, ClipboardCopy, Eye, EyeOff, Folder, Forward, LayoutGrid, Pencil, Trash2} from 'lucide-react';
import {
  effectiveAllowedZones,
  isEndpointAllowed,
  isWorkspaceKnowledgeBundle,
  resolveTurnKnowledgeBundles,
  SYSTEM_TOOL_IDS,
  SYSTEM_PERSONA_ANALISTA_ID,
  SYSTEM_PERSONA_ANALISTA_PUBLICOS_ID,
  TABULAR_DATA_EXTS,
  type AppletSummary,
  type ChatMessage,
  type KnowledgeBundle,
  type Persona,
  type Session,
  type WorkspaceFile,
} from '@pleiades/contracts';
import { useActiveProject, useActiveSession, useApp } from '../store';
import { getClient } from '../client';
import { SECRECY_LABEL, fullTimestamp, isSmallModelForAnalysis, modeForEndpoint, personaColorVar, zoneOfSession } from '../util';
import { PathPill, useEscapeToClose } from './common';
import { Message } from './Message';
import { Composer } from './Composer';
import { ContextPanel, StandaloneContextPanel } from './ContextPanel';
import { ContinuationBanner, HandoffModal } from './Handoff';
import { AppletGalleryOverlay } from './AppletGallery';

const SUGGESTIONS = [
  'Resuma os pontos centrais de um documento',
  'Compare duas versões de um contrato',
  'Extraia entidades (nomes, CNPJ, datas) de um arquivo',
  'Rascunhe um parecer técnico',
];

const ROLE_LABEL: Record<ChatMessage['role'], string> = {
  user: 'Você',
  assistant: 'PLEIADES',
  system: 'Sistema',
};

const STORAGE_LABEL: Record<Session['storage_policy'], string> = {
  clear: 'Registro integral',
  redacted: 'Registro anonimizado',
  encrypted_content: 'Registro criptografado',
};

/** Exportação simples da conversa para Markdown — título + uma seção por turno. */
function conversationToMarkdown(title: string, list: ChatMessage[]): string {
  const turns = list
    .filter((m) => m.content.trim())
    .map((m) => `## ${ROLE_LABEL[m.role]} — ${fullTimestamp(m.created_at)}\n\n${m.content.trim()}`);
  return `# ${title}\n\n${turns.join('\n\n')}\n`;
}

export function Conversation(): JSX.Element {
  const {
    messages,
    activeSessionId,
    status,
    deleteSession,
    insertToComposer,
    patchSession,
    toolCalls,
    personas,
    models,
    skills,
    tools,
    showToast,
    showAgentSteps,
    stepsOverrides,
    setSessionStepsOverride,
  } = useApp();
  const session = useActiveSession();
  const project = useActiveProject();
  const scrollRef = useRef<HTMLDivElement>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const renameInputRef = useRef<HTMLInputElement>(null);
  const lastFileRefreshMessageId = useRef<string | null>(null);
  const [editingTitle, setEditingTitle] = useState(false);
  const [draftTitle, setDraftTitle] = useState('');
  const [showRenameDialog, setShowRenameDialog] = useState(false);
  const [renameTitle, setRenameTitle] = useState('');
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [showHandoff, setShowHandoff] = useState(false);
  const [workspaceFiles, setWorkspaceFiles] = useState<WorkspaceFile[]>([]);
  const [applets, setApplets] = useState<AppletSummary[]>([]);
  const [showApplets, setShowApplets] = useState(false);
  const [knowledgeBundles, setKnowledgeBundles] = useState<KnowledgeBundle[]>([]);
  const [toolConfigIssues, setToolConfigIssues] = useState<Record<string, string[]> | null>(null);

  // Diálogos de confirmação inline: Esc fecha o que estiver aberto. Nunca há dois
  // ao mesmo tempo, então a cadeia de else resolve. O input do diálogo de renomear
  // trata Esc por conta própria com preventDefault — e o hook respeita isso.
  useEscapeToClose(
    () => {
      if (showRenameDialog) setShowRenameDialog(false);
      else if (confirmDiscard) setConfirmDiscard(false);
      else if (confirmDelete) setConfirmDelete(false);
    },
    showRenameDialog || confirmDiscard || confirmDelete,
  );

  // F13 — applets: alimenta o launcher (visível só quando há ≥ 1 instalado). A lista de
  // pacotes com face applet é global, então vale também para conversa avulsa — lá o
  // sandbox do applet é o diretório da própria sessão (ver `standaloneAppletProject`).
  useEffect(() => {
    setApplets([]);
    setShowApplets(false);
    if (!session) return;
    let alive = true;
    void getClient()
      .listApplets(project?.project_id ?? null)
      .then((list) => {
        if (alive) setApplets(list);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.project_id, session?.session_id]);

  const list = activeSessionId ? messages[activeSessionId] ?? [] : [];

  const copyAsMarkdown = async (): Promise<void> => {
    if (!session) return;
    try {
      await navigator.clipboard.writeText(conversationToMarkdown(session.title, list));
      showToast('Conversa copiada como Markdown ✓');
    } catch (err) {
      showToast(`Falha ao copiar: ${(err as Error).message}`);
    }
  };

  const activePersona = session?.persona_id
    ? personas.find((p) => p.persona_id === session.persona_id) ?? null
    : null;

  useEffect(() => {
    let alive = true;
    setKnowledgeBundles([]);
    const projectBundles = project
      ? getClient().listKnowledgeBundles(project.project_id)
      : Promise.resolve([] as KnowledgeBundle[]);
    void Promise.all([projectBundles, getClient().listWorkspaceKnowledgeBundles()])
      .then(([fromProject, fromWorkspace]) => {
        if (alive) setKnowledgeBundles([...fromProject, ...fromWorkspace]);
      })
      .catch(() => { if (alive) setKnowledgeBundles([]); });
    return () => { alive = false; };
  }, [project?.project_id, session?.workspace_id]);

  useEffect(() => {
    let alive = true;
    setToolConfigIssues(null);
    if (!session) return () => { alive = false; };
    const selected = tools.filter((tool) => session.enabled_tool_ids.includes(tool.tool_package_id));
    void Promise.all(selected.map(async (tool) => {
      try {
        const status = await getClient().getToolConfig(tool.tool_package_id);
        return [tool.tool_package_id, status.missing] as const;
      } catch {
        return [tool.tool_package_id, ['configuração indisponível']] as const;
      }
    })).then((entries) => { if (alive) setToolConfigIssues(Object.fromEntries(entries)); });
    return () => { alive = false; };
  }, [session?.session_id, session?.enabled_tool_ids.join('|'), tools]);

  const resourceStatus = useMemo(() => {
    if (!session) return null;
    const issues: string[] = [];
    const skillById = new Map(skills.map((skill) => [skill.skill_package_id, skill]));
    const toolById = new Map(tools.map((tool) => [tool.tool_package_id, tool]));
    let activeSkills = 0;
    let activeTools = 0;

    for (const id of session.enabled_skill_ids) {
      const skill = skillById.get(id);
      if (!skill) issues.push(`Skill ausente: ${id}`);
      else if (!skill.enabled) issues.push(`Skill desabilitada: ${skill.name}`);
      else activeSkills += 1;
    }
    for (const id of session.enabled_tool_ids) {
      if ((SYSTEM_TOOL_IDS as readonly string[]).includes(id)) {
        activeTools += 1;
        continue;
      }
      const tool = toolById.get(id);
      if (!tool) issues.push(`Ferramenta ausente: ${id}`);
      else if (!tool.enabled) issues.push(`Ferramenta desabilitada: ${tool.title}`);
      else if (!tool.manifest.execution) issues.push(`Ferramenta sem face executável: ${tool.title}`);
      else if (toolConfigIssues === null) issues.push(`Verificando configuração: ${tool.title}`);
      else if ((toolConfigIssues[id]?.length ?? 0) > 0) issues.push(`Ferramenta requer configuração: ${tool.title} (${toolConfigIssues[id]!.join(', ')})`);
      else activeTools += 1;
    }

    const activeKnowledge = resolveTurnKnowledgeBundles(
      knowledgeBundles.filter((bundle) => !isWorkspaceKnowledgeBundle(bundle)),
      knowledgeBundles.filter(isWorkspaceKnowledgeBundle),
      activePersona?.knowledge_bundle_ids,
    ).activeBundles;
    if (activePersona && activePersona.knowledge_bundle_ids.length > 0) {
      const available = new Set(knowledgeBundles.map((bundle) => bundle.bundle_id));
      for (const id of activePersona.knowledge_bundle_ids) {
        if (!available.has(id)) issues.push(`Base indisponível nesta conversa: ${id}`);
      }
    }
    return { activeSkills, activeTools, activeKnowledge: activeKnowledge.length, issues };
  }, [session, skills, tools, toolConfigIssues, project, knowledgeBundles, activePersona]);

  // F4 §3.4 — "modo de análise" ativo: persona de sistema "Analista de Dados" (qualquer
  // teto) ou workspace com arquivos tabulares (o registro de views é automático — citar
  // @arquivo ou expandir na aba Dados já habilita a análise ad-hoc, RF-020).
  const hasTabularFiles = useMemo(() => {
    const walk = (nodes: WorkspaceFile[]): boolean =>
      nodes.some(
        (n) =>
          (n.kind === 'file' && TABULAR_DATA_EXTS.some((ext) => n.relative_path.toLowerCase().endsWith(ext))) ||
          (n.kind === 'dir' && !!n.children && walk(n.children)),
      );
    return walk(workspaceFiles);
  }, [workspaceFiles]);
  const analysisModeActive =
    activePersona?.persona_id === SYSTEM_PERSONA_ANALISTA_ID ||
    activePersona?.persona_id === SYSTEM_PERSONA_ANALISTA_PUBLICOS_ID ||
    hasTabularFiles;
  const activeModel = session ? models.find((m) => m.model_id === session.model) : undefined;
  const showSmallModelWarning = analysisModeActive && isSmallModelForAnalysis(activeModel);
  const latestCompletedAssistantId = latestCompletedAssistantMessageId(list);
  const fileContext = useMemo(
    () =>
      project
        ? { rootPath: project.root_path, files: workspaceFiles, projectId: project.project_id }
        : undefined,
    [project?.root_path, project?.project_id, workspaceFiles],
  );

  const completedToolCallCount = useMemo(() => {
    let n = 0;
    for (const m of list)
      for (const id of m.tool_call_ids) {
        const tc = toolCalls[id];
        if (tc && tc.status !== 'running') n += 1;
      }
    return n;
  }, [list, toolCalls]);

  const refreshWorkspaceFiles = useCallback(async (): Promise<void> => {
    if (!project) {
      setWorkspaceFiles([]);
      return;
    }
    try {
      setWorkspaceFiles(await getClient().listWorkspaceFiles(project.project_id));
    } catch {
      setWorkspaceFiles([]);
    }
  }, [project?.project_id]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [list, activeSessionId]);

  useEffect(() => {
    setEditingTitle(false);
    setConfirmDiscard(false);
    setShowRenameDialog(false);
    setConfirmDelete(false);
    setShowHandoff(false);
  }, [activeSessionId]);

  useEffect(() => {
    if (!editingTitle) return;
    titleInputRef.current?.focus();
    titleInputRef.current?.select();
  }, [editingTitle]);

  useEffect(() => {
    if (!showRenameDialog) return;
    renameInputRef.current?.focus();
    renameInputRef.current?.select();
  }, [showRenameDialog]);

  useEffect(() => {
    let alive = true;
    setWorkspaceFiles([]);
    if (!project) return () => {
      alive = false;
    };

    void getClient()
      .listWorkspaceFiles(project.project_id)
      .then((files) => {
        if (alive) setWorkspaceFiles(files);
      })
      .catch(() => {
        if (alive) setWorkspaceFiles([]);
      });

    return () => {
      alive = false;
    };
  }, [project?.project_id]);

  useEffect(() => {
    lastFileRefreshMessageId.current = null;
  }, [activeSessionId, project?.project_id]);

  // Atualiza a lista de arquivos a cada passo concluído pelo harness (debounce
  // curto para agrupar passos em sequência), não só ao final da resposta.
  useEffect(() => {
    if (!project || completedToolCallCount === 0) return;
    const t = setTimeout(() => {
      void refreshWorkspaceFiles();
    }, 300);
    return () => clearTimeout(t);
  }, [completedToolCallCount, project?.project_id, refreshWorkspaceFiles]);

  useEffect(() => {
    if (!project || !latestCompletedAssistantId) return;
    if (lastFileRefreshMessageId.current === latestCompletedAssistantId) return;
    lastFileRefreshMessageId.current = latestCompletedAssistantId;
    void refreshWorkspaceFiles();
  }, [latestCompletedAssistantId, project?.project_id, refreshWorkspaceFiles]);

  if (!session) {
    return (
      <div className="main">
        <div className="empty">
          <div>
            <h2 className="ee">Comece uma conversa</h2>
            <p>
              Escolha uma conversa na barra lateral ou crie uma nova. Anexe um projeto para trabalhar
              sobre arquivos com aprovação a cada passo.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const piDown = status?.pi.state !== 'active';
  const trimmedDraftTitle = draftTitle.trim();
  const trimmedRenameTitle = renameTitle.trim();

  const startInlineRename = (): void => {
    setDraftTitle(session.title);
    setEditingTitle(true);
  };

  const commitInlineRename = async (): Promise<void> => {
    if (!trimmedDraftTitle || trimmedDraftTitle === session.title) {
      setEditingTitle(false);
      return;
    }
    await patchSession({ title: trimmedDraftTitle });
    setEditingTitle(false);
  };

  const cancelInlineRename = (): void => {
    if (draftTitle !== session.title) {
      setConfirmDiscard(true);
      return;
    }
    setEditingTitle(false);
  };

  const onInlineTitleKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === 'Enter') {
      event.preventDefault();
      void commitInlineRename();
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      cancelInlineRename();
    }
  };

  const openRenameDialog = (): void => {
    setRenameTitle(session.title);
    setShowRenameDialog(true);
  };

  const submitRenameDialog = async (): Promise<void> => {
    if (!trimmedRenameTitle || trimmedRenameTitle === session.title) {
      setShowRenameDialog(false);
      return;
    }
    await patchSession({ title: trimmedRenameTitle });
    setShowRenameDialog(false);
  };

  const onRenameDialogKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === 'Enter') {
      event.preventDefault();
      void submitRenameDialog();
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      setShowRenameDialog(false);
    }
  };

  const confirmDeleteSession = async (): Promise<void> => {
    setConfirmDelete(false);
    await deleteSession(session.session_id);
  };

  return (
    <div className="main">
      {/* Painel de contexto existe em toda conversa (Recursos em avulsa) — coluna sempre ativa. */}
      <div className="convo" data-haspanel="true">
        <div className="thread">
          <div className="convo-top">
            <header className="convo-head drag">
              <div className="ct no-drag">
                {editingTitle ? (
                  <input
                    ref={titleInputRef}
                    className="title-editor"
                    value={draftTitle}
                    onChange={(event) => setDraftTitle(event.target.value)}
                    onKeyDown={onInlineTitleKeyDown}
                    aria-label="Renomear conversa"
                  />
                ) : (
                  <button
                    className="convo-title"
                    type="button"
                    title="Clique para renomear"
                    onClick={startInlineRename}
                  >
                    {session.title}
                  </button>
                )}
                <div className="convo-details-row">
                  <div className="meta">
                    {project && (
                      <span style={{ display: 'inline-flex', gap: 5, alignItems: 'center' }}>
                        <Folder size={13} /> {project.name}
                      </span>
                    )}
                    <PersonaHeaderChip
                      session={session}
                      persona={activePersona}
                      locked={list.length > 0}
                    />
                    {resourceStatus && <ResourceStatusChip status={resourceStatus} />}
                    <PathPill path={session.inference_path} zone={zoneOfSession(session, models)} xs />
                    <span
                      className="tag storage-policy-tag"
                      title="Política de armazenamento da conversa"
                    >
                      {STORAGE_LABEL[session.storage_policy]}
                    </span>
                  </div>
                  <div className="convo-actions no-drag">
                {applets.length > 0 && (
                  <button
                    className="icon-btn"
                    data-tip={project ? 'Applets do projeto' : 'Applets'}
                    aria-label={project ? 'Applets do projeto' : 'Applets'}
                    onClick={() => setShowApplets(true)}
                  >
                    <LayoutGrid size={16} />
                  </button>
                )}
                {list.length > 0 && (() => {
                  // Override por conversa do toggle de passos: um clique inverte o estado efetivo.
                  // Quando o resultado coincide com a config do app, o override é limpo e a
                  // conversa volta a seguir o padrão global.
                  const override = stepsOverrides[session.session_id];
                  const visible = override ? override === 'show' : showAgentSteps;
                  const nextVisible = !visible;
                  const next = nextVisible === showAgentSteps ? null : nextVisible ? 'show' : 'hide';
                  const tip = visible
                    ? `Ocultar passos de raciocínio nesta conversa${override ? '' : ' (padrão do app: visíveis)'}`
                    : `Mostrar passos de raciocínio nesta conversa${override ? '' : ' (padrão do app: ocultos)'}`;
                  const Icon = visible ? Eye : EyeOff;
                  return (
                    <button
                      className="icon-btn"
                      data-on={override !== undefined}
                      data-tip={tip}
                      aria-label={tip}
                      onClick={() => setSessionStepsOverride(session.session_id, next)}
                    >
                      <Icon size={16} />
                    </button>
                  );
                })()}
                {list.length > 0 && (
                  <button
                    className="icon-btn"
                    data-tip="Copiar conversa como Markdown"
                    aria-label="Copiar conversa como Markdown"
                    onClick={() => void copyAsMarkdown()}
                  >
                    <ClipboardCopy size={16} />
                  </button>
                )}
                {/* Handoff manual sempre disponível (F5 §9.2), mesmo com o medidor baixo. */}
                {list.length > 0 && (
                  <button
                    className="icon-btn"
                    data-tip="Resumir e continuar em nova conversa"
                    aria-label="Resumir e continuar em nova conversa"
                    onClick={() => setShowHandoff(true)}
                  >
                    <Forward size={16} />
                  </button>
                )}
                <button
                  className="icon-btn"
                  data-tip="Renomear conversa"
                  aria-label="Renomear conversa"
                  onClick={openRenameDialog}
                >
                  <Pencil size={16} />
                </button>
                <button
                  className="icon-btn danger"
                  data-tip="Excluir conversa"
                  data-tip-align="right"
                  aria-label="Excluir conversa"
                  onClick={() => setConfirmDelete(true)}
                >
                  <Trash2 size={16} />
                </button>
                  </div>
                </div>
              </div>
            </header>

            {showSmallModelWarning && (
              <div className="banner small-model-warning">
                <AlertTriangle size={16} />
                <span>
                  <b>{activeModel?.display_name ?? session.model}</b> é um modelo pequeno e pode gerar SQL incorreto
                  para análise de dados — confira os resultados ou troque de modelo no seletor abaixo.
                </span>
              </div>
            )}
          </div>

          <div className="messages" ref={scrollRef}>
            {list.length === 0 ? (
              <div className="empty">
                <div>
                  {activePersona ? (
                    <>
                      <h2 className="ee">
                        {activePersona.icon} {activePersona.name}
                      </h2>
                      <p>{activePersona.description || 'Persona ativa nesta conversa.'}</p>
                    </>
                  ) : (
                    <>
                      <h2 className="ee">{project ? `Trabalhando em ${project.name}` : 'Em que posso ajudar?'}</h2>
                      <p>
                        {project
                          ? 'Cite arquivos com @ e peça uma tarefa. Edições e comandos passam por aprovação antes de tocar o disco.'
                          : 'Converse com modelos locais ou remotos. O caminho de inferência fica sempre visível.'}
                      </p>
                    </>
                  )}
                  <div className="suggest">
                    {(activePersona && activePersona.starter_questions.length > 0
                      ? activePersona.starter_questions
                      : SUGGESTIONS
                    ).map((s) => (
                      <button key={s} className="sg" onClick={() => insertToComposer(s)}>
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="msg-wrap">
                {session.continued_from_session_id && (
                  <ContinuationBanner direction="from" sessionId={session.continued_from_session_id} />
                )}
                {piDown && (
                  <div className="banner">
                    Harness Pi indisponível — operando em chat básico (sem ferramentas/agente).
                  </div>
                )}
                {list.map((m) => (
                  <Message key={m.message_id} m={m} fileContext={fileContext} />
                ))}
              </div>
            )}
          </div>

          {session.continued_to_session_id && (
            <div className="continuation-foot">
              <ContinuationBanner direction="to" sessionId={session.continued_to_session_id} />
            </div>
          )}

          <Composer />
        </div>

        {project ? (
          <ContextPanel project={project} files={workspaceFiles} onRefreshFiles={refreshWorkspaceFiles} />
        ) : (
          <StandaloneContextPanel />
        )}
      </div>

      {showHandoff && <HandoffModal onClose={() => setShowHandoff(false)} />}

      {showApplets && (
        <AppletGalleryOverlay
          project={project ?? null}
          session={session}
          applets={applets}
          onClose={() => setShowApplets(false)}
        />
      )}

      {showRenameDialog && (
        <div className="scrim" onMouseDown={() => setShowRenameDialog(false)}>
          <div
            className="modal compact"
            role="dialog"
            aria-modal="true"
            aria-labelledby="rename-dialog-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="rename-dialog-title">Renomear conversa</h3>
              <p>Dê um nome curto para encontrar esta conversa mais rápido na barra lateral.</p>
            </div>
            <div className="modal-body">
              <div className="form-field">
                <label htmlFor="conversation-title-dialog">Nome da conversa</label>
                <input
                  id="conversation-title-dialog"
                  ref={renameInputRef}
                  type="text"
                  value={renameTitle}
                  onChange={(event) => setRenameTitle(event.target.value)}
                  onKeyDown={onRenameDialogKeyDown}
                  placeholder="Nova conversa"
                />
              </div>
            </div>
            <div className="modal-foot">
              <button className="btn ghost" onClick={() => setShowRenameDialog(false)}>
                Cancelar
              </button>
              <button className="btn" disabled={!trimmedRenameTitle} onClick={() => void submitRenameDialog()}>
                Renomear
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmDiscard && (
        <div className="scrim" onMouseDown={() => setConfirmDiscard(false)}>
          <div
            className="modal compact"
            role="dialog"
            aria-modal="true"
            aria-labelledby="discard-title-change-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="discard-title-change-title">Descartar alteração?</h3>
              <p>O novo título ainda não foi salvo.</p>
            </div>
            <div className="modal-foot">
              <button className="btn ghost" onClick={() => setConfirmDiscard(false)}>
                Continuar editando
              </button>
              <button
                className="btn danger"
                onClick={() => {
                  setConfirmDiscard(false);
                  setEditingTitle(false);
                }}
              >
                Descartar
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmDelete && (
        <div className="scrim" onMouseDown={() => setConfirmDelete(false)}>
          <div
            className="modal compact"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-conversation-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="delete-conversation-title">Excluir conversa?</h3>
              <p>Esta ação remove "{session.title}" e o histórico desta conversa.</p>
            </div>
            <div className="modal-foot">
              <button className="btn ghost" onClick={() => setConfirmDelete(false)}>
                Cancelar
              </button>
              <button className="btn danger" onClick={() => void confirmDeleteSession()}>
                Excluir conversa
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ResourceStatusChip({
  status,
}: {
  status: { activeSkills: number; activeTools: number; activeKnowledge: number; issues: string[] };
}): JSX.Element {
  const summary = `${status.activeSkills} skill(s) · ${status.activeTools} ferramenta(s) · ${status.activeKnowledge} base(s)`;
  const title = status.issues.length > 0
    ? `Recursos efetivamente ativos: ${summary}\n\nPendências:\n${status.issues.map((issue) => `• ${issue}`).join('\n')}`
    : `Recursos efetivamente ativos: ${summary}`;
  return (
    <span
      className="tag"
      style={{
        fontSize: 10,
        display: 'inline-flex',
        gap: 4,
        alignItems: 'center',
        borderColor: status.issues.length > 0 ? 'var(--warn)' : undefined,
      }}
      title={title}
    >
      {status.issues.length > 0 && <AlertTriangle size={10} />}
      Recursos {status.activeSkills}/{status.activeTools}/{status.activeKnowledge}
    </span>
  );
}

/**
 * Chip da persona no cabeçalho da thread (F1 §6.0). Em conversa vazia é um seletor
 * ("Sem persona ▾" → picker); após a primeira mensagem a persona trava e o chip
 * vira apenas informativo — trocar não é possível (governança/auditoria estáveis).
 */
function PersonaHeaderChip({
  session,
  persona,
  locked,
}: {
  session: Session;
  persona: Persona | null;
  locked: boolean;
}): JSX.Element | null {
  const { personas, models, patchSession } = useApp();
  const project = useActiveProject();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  useEffect(() => setOpen(false), [session.session_id]);

  const choose = async (next: Persona | null): Promise<void> => {
    setOpen(false);
    if ((next?.persona_id ?? null) === session.persona_id) return;
    const patch: Partial<Session> = { persona_id: next?.persona_id ?? null };
    if (next) {
      // Alinha o modelo ao teto: usa o padrão da persona se permitido; se o modelo atual
      // ficou acima do teto, cai para o primeiro modelo disponível dentro da interseção.
      // F16: gate por ENDPOINT — a custódia de um provedor OpenAI-compat é declarada nele.
      const profiles = [next.secrecy_ceiling, project?.secrecy_profile];
      const preferred = next.default_model
        ? models.find((m) => m.model_id === next.default_model && m.available && isEndpointAllowed(m, profiles))
        : undefined;
      // O modelo corrente só continua se o SEU endpoint passar no teto novo. Se ele sumiu do
      // inventário não dá para atestar a custódia, então troca-se por um permitido (fail-closed).
      const currentEndpoint = models.find((m) => m.model_id === session.model);
      const currentOk = currentEndpoint ? isEndpointAllowed(currentEndpoint, profiles) : false;
      const fallback = currentOk ? undefined : models.find((m) => m.available && isEndpointAllowed(m, profiles));
      const chosen = preferred ?? fallback;
      if (chosen) {
        patch.model = chosen.model_id;
        patch.provider = chosen.provider;
        patch.inference_path = chosen.inference_path;
        patch.inference_policy = modeForEndpoint(chosen);
      }
    }
    try {
      await patchSession(patch);
    } catch (err) {
      window.alert((err as Error).message);
    }
  };

  const chipStyle = (p: Persona | null): React.CSSProperties =>
    p
      ? {
          borderColor: `color-mix(in srgb, ${personaColorVar(p.color)} 45%, transparent)`,
          background: `color-mix(in srgb, ${personaColorVar(p.color)} 10%, transparent)`,
        }
      : {};

  if (locked) {
    if (!persona) return null;
    return (
      <span
        className="tag"
        style={{ fontSize: 10, ...chipStyle(persona) }}
        title={`Persona ativa · teto: ${SECRECY_LABEL[persona.secrecy_ceiling]} · travada após a primeira mensagem`}
      >
        {persona.icon} {persona.name}
      </span>
    );
  }

  if (personas.length === 0) return null;

  return (
    <span className="selector" ref={ref} style={{ position: 'relative' }}>
      <button
        className="tag"
        style={{ fontSize: 10, cursor: 'pointer', display: 'inline-flex', gap: 4, alignItems: 'center', ...chipStyle(persona) }}
        onClick={() => setOpen((o) => !o)}
        title="Escolher a persona desta conversa (antes da primeira mensagem)"
      >
        {persona ? (
          <>
            {persona.icon} {persona.name}
          </>
        ) : (
          <>
            <Bot size={11} /> Sem persona
          </>
        )}
        <ChevronDown size={11} />
      </button>
      {open && (
        <div className="popover" style={{ width: 320 }}>
          <button className="model-opt" data-active={!persona} onClick={() => void choose(null)}>
            <span className="mo-name">
              <b>Sem persona</b>
              <span className="mo-sub">conversa padrão, sem instruções extras</span>
            </span>
          </button>
          {personas.map((p) => {
            const compatible = effectiveAllowedZones([p.secrecy_ceiling, project?.secrecy_profile]).length > 0;
            return (
              <button
                key={p.persona_id}
                className="model-opt"
                data-active={p.persona_id === session.persona_id}
                disabled={!compatible}
                title={
                  compatible
                    ? p.description || undefined
                    : `Incompatível: o teto da persona não intersecta o perfil do projeto ${project?.name ?? ''}`
                }
                onClick={() => void choose(p)}
              >
                <span style={{ fontSize: 15 }}>{p.icon}</span>
                <span className="mo-name">
                  <b>{p.name}</b>
                  <span className="mo-sub">{SECRECY_LABEL[p.secrecy_ceiling]}</span>
                </span>
              </button>
            );
          })}
        </div>
      )}
    </span>
  );
}

function latestCompletedAssistantMessageId(list: { message_id: string; role: string; streaming: boolean }[]): string | null {
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const message = list[i];
    if (message?.role === 'assistant' && !message.streaming) return message.message_id;
  }
  return null;
}
