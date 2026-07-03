import { useState } from 'react';
import { Check, Copy, FileText } from 'lucide-react';
import type { ApprovalScope } from '@pleiades/contracts';
import { useApp, type UiMessage } from '../store';
import { fullTimestamp, messageTimestamp } from '../util';
import { Md, PathPill, type FileReferenceContext } from './common';
import { DiffCard, PermissionCard, ToolCallCard } from './artifacts';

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

export function Message({
  m,
  fileContext,
}: {
  m: UiMessage;
  fileContext?: FileReferenceContext;
}): JSX.Element {
  const { toolCalls, perms, diffs, showAgentSteps, resolvePermission, resolveDiff } = useApp();
  const isUser = m.role === 'user';
  const governed = m.inference_path === 'pleiades_server' || m.inference_path === 'openshift_ai';
  const waitingGoverned = m.streaming && governed && m.content.length === 0;

  return (
    <div className={`msg ${isUser ? 'user' : 'assistant'}`}>
      <div className="who">
        <span className="av">{isUser ? 'V' : 'P'}</span>
        {isUser ? 'Você' : 'PLEIADES'}
        {!isUser && m.inference_path && <PathPill path={m.inference_path} xs />}
        {!isUser && m.model && (
          <span className="mono" style={{ fontSize: 10.5, color: 'var(--faint)' }}>
            {m.model}
          </span>
        )}
        {m.created_at && (
          <span className="msg-time" title={fullTimestamp(m.created_at)}>
            <span className="msg-time-compact">{messageTimestamp(m.created_at)}</span>
            <span className="msg-time-full">{fullTimestamp(m.created_at)}</span>
          </span>
        )}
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
        </div>
      )}

      {/* file mentions referenced by a user turn (§12A.2A) */}
      {isUser && m.mentions.length > 0 && (
        <div className="mention-chips" style={{ marginBottom: 0 }}>
          {m.mentions.map((mn) => (
            <span className="chip" key={mn.file_id} style={{ cursor: 'default' }}>
              <FileText size={12} /> {mn.relative_path}
            </span>
          ))}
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
    </div>
  );
}
