import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { Folder, Pencil, Trash2 } from 'lucide-react';
import type { WorkspaceFile } from '@pleiades/contracts';
import { useActiveProject, useActiveSession, useApp } from '../store';
import { getClient } from '../client';
import { PathPill } from './common';
import { Message } from './Message';
import { Composer } from './Composer';
import { ContextPanel } from './ContextPanel';

const SUGGESTIONS = [
  'Resuma os pontos centrais de um documento',
  'Compare duas versões de um contrato',
  'Extraia entidades (nomes, CNPJ, datas) de um arquivo',
  'Rascunhe um parecer técnico',
];

export function Conversation(): JSX.Element {
  const { messages, activeSessionId, status, deleteSession, sendMessage, patchSession, toolCalls } = useApp();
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
  const [workspaceFiles, setWorkspaceFiles] = useState<WorkspaceFile[]>([]);

  const list = activeSessionId ? messages[activeSessionId] ?? [] : [];
  const latestCompletedAssistantId = latestCompletedAssistantMessageId(list);
  const fileContext = useMemo(
    () => (project ? { rootPath: project.root_path, files: workspaceFiles } : undefined),
    [project?.root_path, workspaceFiles],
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
      <div className="convo" data-haspanel={!!project}>
        <div className="thread">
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
              <div className="meta">
                {project && (
                  <span style={{ display: 'inline-flex', gap: 5, alignItems: 'center' }}>
                    <Folder size={13} /> {project.name}
                  </span>
                )}
                <PathPill path={session.inference_path} xs />
                <span className="tag" style={{ fontSize: 10 }}>
                  armazenamento: {session.storage_policy === 'clear' ? 'claro' : session.storage_policy}
                </span>
              </div>
            </div>
            <div className="convo-actions no-drag">
              <button className="icon-btn" title="Renomear conversa" onClick={openRenameDialog}>
                <Pencil size={16} />
              </button>
              <button className="icon-btn danger" title="Excluir conversa" onClick={() => setConfirmDelete(true)}>
                <Trash2 size={16} />
              </button>
            </div>
          </header>

          <div className="messages" ref={scrollRef}>
            {list.length === 0 ? (
              <div className="empty">
                <div>
                  <h2 className="ee">{project ? `Trabalhando em ${project.name}` : 'Em que posso ajudar?'}</h2>
                  <p>
                    {project
                      ? 'Cite arquivos com @ e peça uma tarefa. Edições e comandos passam por aprovação antes de tocar o disco.'
                      : 'Converse com modelos locais ou remotos. O caminho de inferência fica sempre visível.'}
                  </p>
                  <div className="suggest">
                    {SUGGESTIONS.map((s) => (
                      <button key={s} className="sg" onClick={() => void sendMessage(s, [])}>
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="msg-wrap">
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

          <Composer />
        </div>

        {project && <ContextPanel project={project} files={workspaceFiles} onRefreshFiles={refreshWorkspaceFiles} />}
      </div>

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

function latestCompletedAssistantMessageId(list: { message_id: string; role: string; streaming: boolean }[]): string | null {
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const message = list[i];
    if (message?.role === 'assistant' && !message.streaming) return message.message_id;
  }
  return null;
}
