import { useState } from 'react';
import { BookMarked, BookOpen, Check, Copy, FileText, Paperclip, Trash2 } from 'lucide-react';
import type { ApprovalScope } from '@pleiades/contracts';
import { ImageThumb } from '../imageAttachments';
import { useActiveSession, useApp, useEffectiveShowAgentSteps, type UiMessage } from '../store';
import { durationBetween, fullTimestamp, messageTimestamp, personaColorVar } from '../util';
import { Md, PathPill, WorkspaceFileActions, type FileReferenceContext } from './common';
import { ChartCard, DataTableCard, DiffCard, ImageCard, PermissionCard, ToolCallCard } from './artifacts';

function CopyButton({ text }: { text: string }): JSX.Element {
  const [copied, setCopied] = useState(false);
  const copy = async (): Promise<void> => {
    let ok = false;
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      // Fallback for contexts where the async Clipboard API is blocked
      // (e.g. unfocused document): copy via a temporary selection.
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.top = '-9999px';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch {
        ok = false;
      }
    }
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }
  };
  return (
    <button
      className={`msg-action${copied ? ' copied' : ''}`}
      onClick={(e) => {
        // Drop focus so :focus-within no longer pins the action bar open after the click —
        // it then hides when the pointer leaves, like Claude/ChatGPT.
        e.currentTarget.blur();
        void copy();
      }}
      title={copied ? 'Copiado' : 'Copiar mensagem'}
      aria-label={copied ? 'Copiado' : 'Copiar mensagem'}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
      <span>{copied ? 'Copiado' : 'Copiar'}</span>
    </button>
  );
}

// Usuário: hora de envio. Assistente: hora de término (quando disponível) + duração
// do processamento; durante o streaming não mostra nada para não sugerir término.
function MessageTime({ m, isUser }: { m: UiMessage; isUser: boolean }): JSX.Element | null {
  if (isUser) {
    if (!m.created_at) return null;
    return (
      <span className="msg-time" title={fullTimestamp(m.created_at)}>
        <span className="msg-time-compact">{messageTimestamp(m.created_at)}</span>
        <span className="msg-time-full">{fullTimestamp(m.created_at)}</span>
      </span>
    );
  }

  if (m.streaming) return null;
  const endedAt = m.completed_at ?? m.created_at;
  if (!endedAt) return null;
  const duration = m.completed_at ? durationBetween(m.created_at, m.completed_at) : '';
  const suffix = duration ? ` · ${duration}` : '';
  return (
    <span
      className="msg-time"
      title={`Concluída em ${fullTimestamp(endedAt)}${duration ? ` · processamento: ${duration}` : ''}`}
    >
      <span className="msg-time-compact">{`${messageTimestamp(endedAt)}${suffix}`}</span>
      <span className="msg-time-full">{`${fullTimestamp(endedAt)}${suffix}`}</span>
    </span>
  );
}

export function Message({
  m,
  fileContext,
}: {
  m: UiMessage;
  fileContext?: FileReferenceContext;
}): JSX.Element {
  const {
    toolCalls,
    artifacts,
    perms,
    diffs,
    resolvePermission,
    resolveDiff,
    openTemplateEditor,
    deleteMessagesFrom,
    messages,
    personas,
  } = useApp();
  const session = useActiveSession();
  const showAgentSteps = useEffectiveShowAgentSteps();
  // Selo da persona (F1 §6): a persona trava antes da primeira mensagem, então toda
  // resposta da sessão foi gerada sob ela. O hash (persistido por mensagem) identifica
  // a VERSÃO do prompt no tooltip; durante o streaming ele ainda não está disponível.
  const withPersona = !!session?.persona_id;
  const persona = withPersona ? personas.find((p) => p.persona_id === session!.persona_id) ?? null : null;
  const isUser = m.role === 'user';
  const sessionMessages = session ? messages[session.session_id] ?? [] : [];
  const messageIndex = sessionMessages.findIndex((msg) => msg.message_id === m.message_id);
  const deleteCount = messageIndex >= 0 ? sessionMessages.length - messageIndex : 0;
  const governed = m.inference_path === 'pleiades_server' || m.inference_path === 'openshift_ai';
  const waitingGoverned = m.streaming && governed && m.content.length === 0;

  // Resumo de transição (F5 §5.4): primeira mensagem da sessão continuada, com estilo
  // distinto — não é fala do assistente nem do usuário.
  if (m.role === 'system') {
    return (
      <div className="msg system">
        <div className="handoff-note">
          <div className="hn-head eyebrow">Resumo de transição</div>
          <Md fileContext={fileContext}>{m.content}</Md>
        </div>
      </div>
    );
  }

  return (
    <div className={`msg ${isUser ? 'user' : 'assistant'}`}>
      <div className="who">
        <span className="av">{isUser ? 'V' : 'P'}</span>
        {isUser ? 'Você' : 'PLEIADES'}
        {!isUser && m.inference_path && <PathPill path={m.inference_path} xs />}
        {!isUser && withPersona && (
          <span
            className="tag"
            style={{
              fontSize: 10,
              borderColor: persona ? `color-mix(in srgb, ${personaColorVar(persona.color)} 45%, transparent)` : undefined,
              background: persona ? `color-mix(in srgb, ${personaColorVar(persona.color)} 10%, transparent)` : undefined,
            }}
            title={
              m.persona_prompt_hash
                ? `Resposta gerada com persona · versão do prompt: sha256 ${m.persona_prompt_hash.slice(0, 12)}…`
                : 'Resposta gerada com persona'
            }
          >
            {persona ? `${persona.icon} ${persona.name}` : 'persona'}
          </span>
        )}
        {!isUser && m.model && (
          <span className="mono" style={{ fontSize: 10.5, color: 'var(--faint)' }}>
            {m.model}
          </span>
        )}
        <MessageTime m={m} isUser={isUser} />
      </div>

      <div className="bubble">
        {waitingGoverned ? (
          <span className="progress-line">
            <span className="spinner" /> Processando no caminho governado…
          </span>
        ) : (
          <>
            <Md fileContext={fileContext}>{m.content || ' '}</Md>
            {m.streaming && !governed && <span className="caret" />}
          </>
        )}
      </div>

      {!m.streaming && !waitingGoverned && m.content.trim().length > 0 && (
        <div className="msg-actions">
          <CopyButton text={m.content} />
          {isUser && (
            <>
              <button
                className="msg-action"
                title="Salvar como template de prompt"
                aria-label="Salvar como template de prompt"
                onClick={(e) => {
                  e.currentTarget.blur();
                  openTemplateEditor({ title: '', body: m.content });
                }}
              >
                <BookOpen size={14} />
                <span>Salvar template</span>
              </button>
              <button
                className="msg-action danger"
                title="Apagar esta mensagem e tudo que veio depois"
                aria-label="Apagar mensagens a partir daqui"
                onClick={(e) => {
                  e.currentTarget.blur();
                  const total = deleteCount || 1;
                  const ok = window.confirm(
                    `Apagar ${total} mensagem(ns) e resposta(s) a partir deste ponto? Esta ação não pode ser desfeita.`,
                  );
                  if (ok) void deleteMessagesFrom(m.message_id);
                }}
              >
                <Trash2 size={14} />
                <span>Apagar daqui</span>
              </button>
            </>
          )}
        </div>
      )}

      {/* F11 — imagens coladas enviadas com o turno (miniatura + preview ao clicar) */}
      {isUser && (m.images?.length ?? 0) > 0 && (
        <div className="field-attachments" style={{ padding: 0 }}>
          {(m.images ?? []).map((img) => (
            <ImageThumb key={img.image_id} sessionId={m.session_id} img={img} />
          ))}
        </div>
      )}

      {/* file mentions referenced by a user turn (§12A.2A) */}
      {isUser && m.mentions.length > 0 && (
        <div className="mention-chips" style={{ marginBottom: 0 }}>
          {m.mentions.map((mn) => (
            // `file-ref` dá o posicionamento do menu flutuante de ações (mesmo padrão dos
            // caminhos inline em crases nas respostas), ancorado no hover/focus do chip.
            <span
              className="chip file-ref"
              key={mn.file_id}
              style={{ cursor: 'default' }}
              title={mn.attach ? 'Conteúdo foi anexado a esta mensagem' : 'Só referência — conteúdo não foi enviado'}
            >
              {mn.attach ? <Paperclip size={12} /> : <FileText size={12} />} {mn.relative_path}
              {fileContext && (
                <WorkspaceFileActions rootPath={fileContext.rootPath} relativePath={mn.relative_path} />
              )}
            </span>
          ))}
        </div>
      )}

      {/* F3 — 📚 Fontes: arquivos da base de conhecimento efetivamente lidos no turno */}
      {!isUser && !m.streaming && (m.bundle_sources?.length ?? 0) > 0 && (
        <div style={{ marginTop: 2 }}>
          <div className="eyebrow" style={{ display: 'flex', alignItems: 'center', gap: 5, marginBottom: 4 }}>
            <BookMarked size={12} /> Fontes
          </div>
          <div className="mention-chips" style={{ marginBottom: 0 }}>
            {m.bundle_sources!.map((p) => (
              <span
                className="chip file-ref"
                key={p}
                style={{ cursor: 'default' }}
                title="Arquivo da base de conhecimento consultado neste turno"
              >
                <FileText size={12} /> {p}
                {fileContext && (
                  <WorkspaceFileActions rootPath={fileContext.rootPath} relativePath={p} />
                )}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* agentic artifacts attached to an assistant turn */}
      {!isUser && ((showAgentSteps && m.tool_call_ids.length > 0) || m.permission_request_ids.length > 0 || m.diff_proposal_id) && (
        <div style={{ display: 'grid', gap: 10, marginTop: 2 }}>
          {showAgentSteps &&
            m.tool_call_ids.map((id) => {
              const tc = toolCalls[id];
              return tc ? <ToolCallCard key={id} tc={tc} /> : null;
            })}
          {m.permission_request_ids.map((id) => {
            const perm = perms[id];
            return perm ? (
              <PermissionCard
                key={id}
                perm={perm}
                onResolve={(d: 'approved' | 'denied', scope: ApprovalScope) =>
                  void resolvePermission(id, d, scope)
                }
              />
            ) : null;
          })}
          {m.diff_proposal_id && diffs[m.diff_proposal_id] && (
            <DiffCard
              diff={diffs[m.diff_proposal_id]!}
              onResolve={(decisions) => void resolveDiff(m.diff_proposal_id!, decisions)}
            />
          )}
        </div>
      )}

      {/* F4 — artefatos de dados (tabela/gráfico): saída PRIMÁRIA, sempre visível (não sob showAgentSteps) */}
      {!isUser && m.artifact_ids.length > 0 && (
        <div style={{ display: 'grid', gap: 10, marginTop: 8 }}>
          {m.artifact_ids.map((id) => {
            const a = artifacts[id];
            if (!a) return null;
            if (a.kind === 'data_table') return <DataTableCard key={id} artifact={a} />;
            if (a.kind === 'image') return <ImageCard key={id} artifact={a} />;
            return <ChartCard key={id} artifact={a} />;
          })}
        </div>
      )}
    </div>
  );
}
