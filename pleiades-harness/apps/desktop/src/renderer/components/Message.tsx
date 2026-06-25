import { FileText } from 'lucide-react';
import type { ApprovalScope } from '@pleiades/contracts';
import { useApp, type UiMessage } from '../store';
import { Md, PathPill } from './common';
import { DiffCard, PermissionCard, ToolCallCard } from './artifacts';

export function Message({ m }: { m: UiMessage }): JSX.Element {
  const { toolCalls, perms, diffs, resolvePermission, resolveDiff } = useApp();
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
      </div>

      <div className="bubble">
        {waitingGoverned ? (
          <span className="progress-line">
            <span className="spinner" /> Processando no caminho governado…
          </span>
        ) : (
          <>
            <Md>{m.content || ' '}</Md>
            {m.streaming && !governed && <span className="caret" />}
          </>
        )}
      </div>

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
      {!isUser && (m.tool_call_ids.length > 0 || m.permission_request_ids.length > 0 || m.diff_proposal_id) && (
        <div style={{ display: 'grid', gap: 10, marginTop: 2 }}>
          {m.tool_call_ids.map((id) => {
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
