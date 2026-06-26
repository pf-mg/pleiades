import { useState } from 'react';
import {
  Check,
  FileDiff as FileDiffIcon,
  Globe,
  KeyRound,
  ShieldQuestion,
  Terminal,
  Upload,
  Wrench,
  X,
} from 'lucide-react';
import type { ApprovalScope, DiffProposal, PermissionRequest } from '@pleiades/contracts';
import type { PermView, ToolCallView } from '../store';
import { Spinner } from './common';

export function ToolCallCard({ tc }: { tc: ToolCallView }): JSX.Element {
  const args = Object.entries(tc.arguments_payload)
    .map(([k, v]) => `${k}=${formatArg(v)}`)
    .join('  ');
  return (
    <div className="tool-card">
      <div className="tool-head">
        <Wrench size={15} color="var(--blue)" />
        <span className="tn">{tc.tool_name}</span>
        <span className="targs">{args}</span>
        {tc.status === 'running' ? (
          <Spinner />
        ) : tc.status === 'succeeded' ? (
          <Check size={15} color="var(--green)" />
        ) : (
          <X size={15} color="var(--red)" />
        )}
      </div>
      {tc.log_lines.length > 0 && (
        <pre className="tool-log">
          {tc.log_lines.map((ln, i) => (
            <div className="ln" key={i}>
              {ln}
            </div>
          ))}
        </pre>
      )}
    </div>
  );
}

function formatArg(value: unknown): string {
  if (Array.isArray(value)) return value.map((v) => String(v)).join(' ');
  if (value && typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

const PERM_ICON: Record<PermissionRequest['kind'], typeof Wrench> = {
  command: Terminal,
  network: Globe,
  secret: KeyRound,
  write: FileDiffIcon,
  server_send: Upload,
  export: Upload,
  git_push: Upload,
};

const SCOPES: { id: ApprovalScope; label: string }[] = [
  { id: 'once', label: 'Uma vez' },
  { id: 'session', label: 'Sessão' },
  { id: 'rule', label: 'Regra' },
  { id: 'workspace', label: 'Workspace' },
];

export function PermissionCard({
  perm,
  onResolve,
}: {
  perm: PermView;
  onResolve: (decision: 'approved' | 'denied', scope: ApprovalScope) => void;
}): JSX.Element {
  const [scope, setScope] = useState<ApprovalScope>('once');
  const Icon = PERM_ICON[perm.kind] ?? ShieldQuestion;
  const resolved = perm.resolved;
  return (
    <div className="gate-card" data-resolved={resolved ?? 'pending'}>
      <div className="gate-head">
        <Icon size={16} color="var(--amber)" />
        <span className="gt">
          {resolved === 'approved'
            ? 'Permissão concedida'
            : resolved === 'denied'
              ? 'Permissão negada'
              : 'Aprovação necessária'}
        </span>
        <span className="tag" style={{ marginLeft: 'auto' }}>
          {perm.kind}
        </span>
      </div>
      <div className="gate-body">
        <div className="summary">{perm.summary}</div>
        <dl className="kv">
          {perm.destination && (
            <>
              <dt>Destino</dt>
              <dd>{perm.destination}</dd>
            </>
          )}
          {perm.affected_paths.length > 0 && (
            <>
              <dt>Arquivos</dt>
              <dd className="mono">{perm.affected_paths.join(', ')}</dd>
            </>
          )}
          <dt>Motivo</dt>
          <dd>{perm.reason}</dd>
          {perm.command && (
            <>
              <dt>Comando</dt>
              <dd className="cmd">{perm.command}</dd>
            </>
          )}
        </dl>
        {!resolved && (
          <div className="gate-actions">
            <button className="btn sm" onClick={() => onResolve('approved', scope)}>
              <Check size={14} /> Aprovar
            </button>
            <button className="btn ghost danger sm" onClick={() => onResolve('denied', scope)}>
              <X size={14} /> Negar
            </button>
            <span className="scope">
              <span>Aplicar:</span>
              <span className="seg">
                {SCOPES.map((sc) => (
                  <button key={sc.id} data-on={scope === sc.id} onClick={() => setScope(sc.id)}>
                    {sc.label}
                  </button>
                ))}
              </span>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

export function DiffCard({
  diff,
  onResolve,
}: {
  diff: DiffProposal;
  onResolve: (decisions: Record<string, 'approved' | 'rejected'>) => void;
}): JSX.Element {
  const settled = diff.files.every((f) => f.decision !== 'pending');
  const apply = (decisions: Record<string, 'approved' | 'rejected'>): void => onResolve(decisions);

  const allApprove = (): void =>
    apply(Object.fromEntries(diff.files.map((f) => [f.file_id, 'approved'] as const)));
  const allReject = (): void =>
    apply(Object.fromEntries(diff.files.map((f) => [f.file_id, 'rejected'] as const)));

  return (
    <div className="diff-card">
      <div className="diff-top">
        <FileDiffIcon size={16} color="var(--violet)" />
        <span className="dt">{diff.summary}</span>
        {settled ? (
          <span className="tag">
            <Check size={12} /> resolvido
          </span>
        ) : (
          <span className="tag">{diff.files.length} arquivo(s)</span>
        )}
      </div>

      {diff.files.map((f) => (
        <div className="file-diff" key={f.file_id} data-decision={f.decision}>
          <div className="file-diff-head">
            <span className="tag" style={{ textTransform: 'uppercase', fontSize: 9 }}>
              {f.change === 'create' ? 'novo' : f.change === 'delete' ? 'remove' : 'edita'}
            </span>
            <span className="fp">{f.path}</span>
            <span className="stat add">+{f.additions}</span>
            <span className="stat del">−{f.deletions}</span>
            {!settled && (
              <span className="seg">
                <button
                  data-on={f.decision === 'approved'}
                  onClick={() => apply({ [f.file_id]: 'approved' })}
                >
                  Aprovar
                </button>
                <button
                  data-on={f.decision === 'rejected'}
                  onClick={() => apply({ [f.file_id]: 'rejected' })}
                >
                  Recusar
                </button>
              </span>
            )}
            {settled && (
              <span className="tag" style={{ color: f.decision === 'approved' ? 'var(--green-ink)' : 'var(--red)' }}>
                {f.decision === 'approved' ? 'aplicado' : 'recusado'}
              </span>
            )}
          </div>
          <pre className="diff-lines">
            {f.lines.map((ln, i) => (
              <div className={`dl ${ln.type}`} key={i}>
                <span className="gut">{ln.newLine ?? ln.oldLine ?? ''}</span>
                <span className="txt">{ln.text || ' '}</span>
              </div>
            ))}
          </pre>
        </div>
      ))}

      {!settled && (
        <div className="gate-actions" style={{ padding: '11px 14px' }}>
          <button className="btn sm" onClick={allApprove}>
            <Check size={14} /> Aprovar tudo
          </button>
          <button className="btn ghost danger sm" onClick={allReject}>
            <X size={14} /> Rejeitar tudo
          </button>
          <span className="scope">Nada é gravado antes da aprovação</span>
        </div>
      )}
    </div>
  );
}
