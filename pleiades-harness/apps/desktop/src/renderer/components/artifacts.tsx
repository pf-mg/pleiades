import { useEffect, useMemo, useRef, useState } from 'react';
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
import type { ApprovalScope, ChartArtifact, DataTableArtifact, DiffProposal, PermissionRequest } from '@pleiades/contracts';
import type { PermView, ToolCallView } from '../store';
import { Spinner } from './common';

/** Artefato de gráfico Vega-Lite (F4 fase 2): render via vega-embed, export PNG, fallback tabela. */
export function ChartCard({ artifact }: { artifact: ChartArtifact }): JSX.Element {
  const ref = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<{ toImageURL: (t: string) => Promise<string>; finalize: () => void } | null>(null);
  const [failed, setFailed] = useState(false);
  const [showSql, setShowSql] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      if (!ref.current) return;
      try {
        const [{ default: embed }, { expressionInterpreter }] = await Promise.all([
          import('vega-embed'),
          import('vega-interpreter'),
        ]);
        if (cancelled || !ref.current) return;
        // A CSP do app bloqueia `unsafe-eval`; o Vega compila expressões via new Function().
        // `ast: true` + expressionInterpreter usa um interpretador de AST em vez de eval (CSP-safe).
        const result = await embed(ref.current, artifact.vega_lite_spec as Record<string, unknown>, {
          actions: false,
          renderer: 'canvas',
          ast: true,
          expr: expressionInterpreter,
        });
        viewRef.current = result.view as unknown as typeof viewRef.current;
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
      viewRef.current?.finalize?.();
      viewRef.current = null;
    };
  }, [artifact.vega_lite_spec]);

  const exportPng = async (): Promise<void> => {
    if (!viewRef.current) return;
    const url = await viewRef.current.toImageURL('png');
    const a = document.createElement('a');
    a.href = url;
    a.download = 'grafico.png';
    a.click();
  };

  const chartCanvasBlob = (): Promise<Blob | null> => {
    const canvas = ref.current?.querySelector('canvas');
    if (!canvas) return Promise.resolve(null);
    return new Promise((resolve) => canvas.toBlob((b) => resolve(b), 'image/png'));
  };

  const copyImage = async (): Promise<void> => {
    try {
      const blob = await chartCanvasBlob();
      if (!blob) return;
      // Clipboard API de imagem (Chromium/Electron): grava um ClipboardItem image/png.
      const ClipItem = (window as unknown as { ClipboardItem?: typeof ClipboardItem }).ClipboardItem;
      if (!ClipItem || !navigator.clipboard?.write) return;
      await navigator.clipboard.write([new ClipItem({ 'image/png': blob })]);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* área de transferência indisponível — silencioso, o PNG continua como alternativa */
    }
  };

  // Fallback: se a spec for inválida, mostra os dados embutidos como tabela.
  if (failed) {
    const values = (artifact.vega_lite_spec as { data?: { values?: Record<string, unknown>[] } })?.data?.values ?? [];
    const columns = values[0] ? Object.keys(values[0]).map((name) => ({ name, type: '' })) : [];
    const rows = values.map((v) => columns.map((c) => v[c.name]));
    return (
      <div className="data-artifact">
        <div className="tool-head" style={{ borderBottom: '1px solid var(--line)' }}>
          <BarChart3 size={15} color="var(--amber)" />
          <span className="tn">Gráfico (spec inválida — mostrando dados)</span>
        </div>
        {columns.length > 0 && (
          <DataTableCard
            artifact={{
              kind: 'data_table',
              artifact_id: `${artifact.artifact_id}_fb`,
              columns,
              rows,
              total_rows: rows.length,
              truncated: false,
              sql: artifact.sql,
              source_ids: [],
            }}
          />
        )}
      </div>
    );
  }

  return (
    <div className="data-artifact">
      <div className="tool-head" style={{ borderBottom: '1px solid var(--line)' }}>
        <BarChart3 size={15} color="var(--blue)" />
        <span className="tn">Gráfico</span>
      </div>
      {/* Menu revelado no hover (como o "Copiar mensagem"): copiar imagem + baixar PNG. */}
      <div className="chart-figure">
        <div className="chart-actions">
          <button
            className={`msg-action${copied ? ' copied' : ''}`}
            onClick={(e) => {
              e.currentTarget.blur();
              void copyImage();
            }}
            title={copied ? 'Imagem copiada' : 'Copiar imagem'}
            aria-label={copied ? 'Imagem copiada' : 'Copiar imagem'}
          >
            {copied ? <Check size={14} /> : <ImageIcon size={14} />}
            <span>{copied ? 'Copiada' : 'Copiar imagem'}</span>
          </button>
          <button
            className="msg-action"
            onClick={(e) => {
              e.currentTarget.blur();
              void exportPng();
            }}
            title="Baixar PNG"
            aria-label="Baixar PNG"
          >
            <Download size={14} />
            <span>PNG</span>
          </button>
        </div>
        <div ref={ref} className="chart-embed" />
      </div>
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
        <TableIcon size={15} color="var(--blue)" />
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
