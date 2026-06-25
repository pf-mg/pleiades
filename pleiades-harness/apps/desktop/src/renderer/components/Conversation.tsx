import { useEffect, useRef } from 'react';
import { Folder, Trash2 } from 'lucide-react';
import { useActiveProject, useActiveSession, useApp } from '../store';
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
  const { messages, activeSessionId, status, deleteSession, sendMessage } = useApp();
  const session = useActiveSession();
  const project = useActiveProject();
  const scrollRef = useRef<HTMLDivElement>(null);

  const list = activeSessionId ? messages[activeSessionId] ?? [] : [];

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [list, activeSessionId]);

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

  return (
    <div className="main">
      <div className="convo" data-haspanel={!!project}>
        <div className="thread">
          <header className="convo-head drag">
            <div className="ct no-drag">
              <strong>{session.title}</strong>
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
            <button
              className="icon-btn no-drag"
              title="Excluir conversa"
              onClick={() => void deleteSession(session.session_id)}
            >
              <Trash2 size={16} />
            </button>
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
                  <Message key={m.message_id} m={m} />
                ))}
              </div>
            )}
          </div>

          <Composer />
        </div>

        {project && <ContextPanel project={project} />}
      </div>
    </div>
  );
}
