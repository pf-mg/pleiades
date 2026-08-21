import { useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  BarChart3,
  Check,
  ChevronRight,
  Download,
  FileDiff as FileDiffIcon,
  Globe,
  Image as ImageIcon,
  KeyRound,
  ShieldQuestion,
  Table as TableIcon,
  Terminal,
  Upload,
  Wrench,
  X,
} from 'lucide-react';
import type {
  ApprovalScope,
  ChartArtifact,
  DataTableArtifact,
  DiffProposal,
  ImageArtifact,
  PermissionRequest,
} from '@pleiades/contracts';
import type { PermView, ToolCallView } from '../store';
import { Spinner } from './common';
import { VegaChart, type VegaChartHandle } from './VegaChart';

/** Artefato de gráfico Vega-Lite (F4 fase 2): render CSP-safe (VegaChart) + toggle do SQL. */
export function ChartCard({ artifact }: { artifact: ChartArtifact }): JSX.Element {
  const [showSql, setShowSql] = useState(false);
  const [copied, setCopied] = useState(false);
  const chartRef = useRef<VegaChartHandle | null>(null);
  return (
    <div className="data-artifact">
      <div className="tool-head" style={{ borderBottom: '1px solid var(--line)' }}>
        <BarChart3 size={15} color="var(--zone-inst)" />
        <span className="tn">Gráfico</span>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 6, flexShrink: 0 }}>
          <button
            className="btn ghost sm"
            onClick={async () => {
              await chartRef.current?.copyImage();
              setCopied(true);
              window.setTimeout(() => setCopied(false), 1500);
            }}
          >
            {copied ? <Check size={13} /> : <ImageIcon size={13} />} {copied ? 'Copiada' : 'Copiar imagem'}
          </button>
          <button className="btn ghost sm" onClick={() => void chartRef.current?.exportPng()}>
            <Download size={13} /> PNG
          </button>
        </div>
      </div>
      <VegaChart ref={chartRef} spec={artifact.vega_lite_spec as Record<string, unknown>} showActions={false} />
      <div className="data-table-foot">
        <button className="sql-toggle" onClick={() => setShowSql((v) => !v)} aria-expanded={showSql}>
          <ChevronRight size={12} style={{ transform: showSql ? 'rotate(90deg)' : 'none', transition: 'transform .2s' }} />
          SQL
        </button>
      </div>
      {showSql && <pre className="tool-log data-sql">{artifact.sql}</pre>}
    </div>
  );
}

/** Artefato de imagem gerada (F7 — gerar_imagem): render via data URL + toggle do prompt. */
export function ImageCard({ artifact }: { artifact: ImageArtifact }): JSX.Element {
  const [showPrompt, setShowPrompt] = useState(false);
  const [copied, setCopied] = useState(false);

  const copyImage = async (): Promise<void> => {
    const blob = await (await fetch(artifact.data_url)).blob();
    const ClipItem = (window as unknown as { ClipboardItem: typeof ClipboardItem }).ClipboardItem;
    await navigator.clipboard.write([new ClipItem({ [blob.type || 'image/png']: blob })]);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  const exportPng = (): void => {
    const a = document.createElement('a');
    a.href = artifact.data_url;
    a.download = artifact.relative_path.split('/').pop() ?? 'imagem.png';
    a.click();
  };

  return (
    <div className="data-artifact">
      <div className="tool-head" style={{ borderBottom: '1px solid var(--line)' }}>
        <ImageIcon size={15} color="var(--zone-inst)" />
        <span className="tn">Imagem</span>
        <span className="targs">
          {artifact.relative_path}
          {artifact.model ? ` · ${artifact.model}` : ''}
        </span>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 6, flexShrink: 0 }}>
          <button className="btn ghost sm" onClick={() => void copyImage()}>
            {copied ? <Check size={13} /> : <ImageIcon size={13} />} {copied ? 'Copiada' : 'Copiar imagem'}
          </button>
          <button className="btn ghost sm" onClick={exportPng}>
            <Download size={13} /> PNG
          </button>
        </div>
      </div>
      <img
        src={artifact.data_url}
        alt={artifact.prompt}
        style={{ display: 'block', maxWidth: '100%', margin: '0 auto' }}
      />
      <div className="data-table-foot">
        <button className="sql-toggle" onClick={() => setShowPrompt((v) => !v)} aria-expanded={showPrompt}>
          <ChevronRight
            size={12}
            style={{ transform: showPrompt ? 'rotate(90deg)' : 'none', transition: 'transform .2s' }}
          />
          Prompt
        </button>
      </div>
      {showPrompt && <pre className="tool-log data-sql">{artifact.prompt}</pre>}
    </div>
  );
}

const PAGE_SIZE = 50;

/** Artefato de tabela (F4): colunas tipadas, paginação e ordenação client-side, export CSV. */
export function DataTableCard({ artifact }: { artifact: DataTableArtifact }): JSX.Element {
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState<{ col: number; dir: 'asc' | 'desc' } | null>(null);
  const [showSql, setShowSql] = useState(false);

  const sorted = useMemo(() => {
    if (!sort) return artifact.rows;
    const { col, dir } = sort;
    const factor = dir === 'asc' ? 1 : -1;
    return [...artifact.rows].sort((a, b) => {
      const x = a[col];
      const y = b[col];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      if (typeof x === 'number' && typeof y === 'number') return (x - y) * factor;
      return String(x).localeCompare(String(y), 'pt-BR', { numeric: true }) * factor;
    });
  }, [artifact.rows, sort]);

  const pageCount = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
  const clampedPage = Math.min(page, pageCount - 1);
  const pageRows = sorted.slice(clampedPage * PAGE_SIZE, clampedPage * PAGE_SIZE + PAGE_SIZE);

  const toggleSort = (col: number): void =>
    setSort((s) => (s?.col === col ? { col, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { col, dir: 'asc' }));

  const exportCsv = (): void => {
    const esc = (v: unknown): string => {
      const s = v == null ? '' : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const header = artifact.columns.map((c) => esc(c.name)).join(',');
    const body = artifact.rows.map((r) => r.map(esc).join(',')).join('\n');
    const blob = new Blob([`${header}\n${body}\n`], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'resultado.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="data-artifact">
      <div className="tool-head" style={{ borderBottom: '1px solid var(--line)' }}>
        <TableIcon size={15} color="var(--zone-inst)" />
        <span className="tn">Tabela</span>
        <span className="targs">
          {artifact.total_rows.toLocaleString('pt-BR')} linha(s){artifact.truncated ? ' (truncado)' : ''} ·{' '}
          {artifact.columns.length} coluna(s)
        </span>
        <button className="btn ghost sm" style={{ marginLeft: 'auto' }} onClick={exportCsv}>
          <Download size={13} /> CSV
        </button>
      </div>

      <div className="data-table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              {artifact.columns.map((c, i) => (
                <th key={c.name} onClick={() => toggleSort(i)} title={`${c.name} (${c.type})`}>
                  <span className="dth">
                    {c.name}
                    {sort?.col === i &&
                      (sort.dir === 'asc' ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row, ri) => (
              <tr key={ri}>
                {row.map((cell, ci) => (
                  <td key={ci} className={typeof cell === 'number' ? 'num' : undefined}>
                    {cell == null ? '' : String(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="data-table-foot">
        {pageCount > 1 && (
          <div className="data-pager">
            <button className="btn ghost sm" disabled={clampedPage === 0} onClick={() => setPage(clampedPage - 1)}>
              Anterior
            </button>
            <span>
              {clampedPage + 1} / {pageCount}
            </span>
            <button className="btn ghost sm" disabled={clampedPage >= pageCount - 1} onClick={() => setPage(clampedPage + 1)}>
              Próxima
            </button>
          </div>
        )}
        <button className="sql-toggle" onClick={() => setShowSql((v) => !v)} aria-expanded={showSql}>
          <ChevronRight size={12} style={{ transform: showSql ? 'rotate(90deg)' : 'none', transition: 'transform .2s' }} />
          SQL
        </button>
      </div>
      {showSql && <pre className="tool-log data-sql">{artifact.sql}</pre>}
    </div>
  );
}

export function ToolCallCard({ tc }: { tc: ToolCallView }): JSX.Element {
  const args = Object.entries(tc.arguments_payload)
    .map(([k, v]) => `${k}=${formatArg(v)}`)
    .join('  ');
  return (
    <div className="tool-card">
      <div className="tool-head">
        <Wrench size={15} color="var(--zone-inst)" />
        <span className="tn">{tc.tool_name}</span>
        <span className="targs">{args}</span>
        {tc.status === 'running' ? (
          <Spinner />
        ) : tc.status === 'succeeded' ? (
          <Check size={15} color="var(--accent)" />
        ) : (
          <X size={15} color="var(--danger)" />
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
  // Rotulado "Projeto", e não "Workspace": o escopo sempre valeu pela pasta do projeto, e
  // com a chegada de Workspaces o rótulo antigo prometeria abrangência maior que a real.
  { id: 'project', label: 'Projeto' },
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
        <Icon size={16} color="var(--warn)" />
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
        <FileDiffIcon size={16} color="var(--change)" />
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
              <span className="tag" style={{ color: f.decision === 'approved' ? 'var(--accent-ink)' : 'var(--danger)' }}>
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
