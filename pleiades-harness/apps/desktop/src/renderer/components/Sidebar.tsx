import { useMemo, useState } from 'react';
import { ChevronRight, FolderPlus, Plus, Search } from 'lucide-react';
import type { ServiceStatus, Session } from '@pleiades/contracts';
import { useApp } from '../store';
import { relativeTime, pathClass } from '../util';
import { PathPill, SecrecyDot, StatusDot } from './common';
import { NewProjectModal } from './NewProjectModal';

export function Sidebar(): JSX.Element {
  const { projects, sessions, activeSessionId, selectSession, newSession, status } = useApp();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState<Record<string, boolean>>({ proj_marola: true, proj_acervo: true });
  const [showNew, setShowNew] = useState(false);

  const q = query.trim().toLowerCase();
  const match = (s: Session): boolean => !q || s.title.toLowerCase().includes(q);

  const standalone = useMemo(
    () => sessions.filter((s) => !s.project_id && match(s)),
    [sessions, q],
  );
  const byProject = useMemo(() => {
    const map: Record<string, Session[]> = {};
    for (const s of sessions) if (s.project_id && match(s)) (map[s.project_id] ??= []).push(s);
    return map;
  }, [sessions, q]);

  return (
    <aside className="sidebar">
      <div className="sidebar-head drag">
        <span className="kicker eyebrow no-drag">Harness · Pi</span>
        <h1 className="no-drag">PLEIADES</h1>
        <p className="sub no-drag">Conversa, projetos e harness agentico</p>
      </div>

      <div className="sidebar-actions">
        <button className="btn" onClick={() => void newSession(null)}>
          <Plus size={16} /> Nova conversa
        </button>
        <div className="search">
          <Search size={15} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar conversas…"
            aria-label="Buscar conversas"
          />
        </div>
      </div>

      <div className="sidebar-scroll">
        {standalone.length > 0 && (
          <>
            <div className="group-label">
              <span className="eyebrow">Conversas avulsas</span>
              <span className="count">{standalone.length}</span>
            </div>
            {standalone.map((s) => (
              <SessionRow
                key={s.session_id}
                s={s}
                active={s.session_id === activeSessionId}
                onClick={() => selectSession(s.session_id)}
              />
            ))}
          </>
        )}

        <div className="group-label">
          <span className="eyebrow">Projetos</span>
          <button
            className="icon-btn"
            style={{ width: 22, height: 22 }}
            title="Adicionar projeto (pasta)"
            onClick={() => setShowNew(true)}
          >
            <FolderPlus size={15} />
          </button>
        </div>

        {projects.map((p) => {
          const isOpen = open[p.project_id] ?? true;
          const items = byProject[p.project_id] ?? [];
          if (q && items.length === 0 && !p.name.toLowerCase().includes(q)) return null;
          return (
            <div className="project" key={p.project_id}>
              <button
                className="project-head"
                data-open={isOpen}
                onClick={() => setOpen((o) => ({ ...o, [p.project_id]: !isOpen }))}
              >
                <ChevronRight size={14} className="chev" />
                <SecrecyDot profile={p.secrecy_profile} />
                <span className="pname" title={p.root_path}>
                  {p.name}
                </span>
                <span className="count">{items.length}</span>
              </button>
              <div className="project-children" data-open={isOpen}>
                <div>
                  <button
                    className="session-row"
                    style={{ color: 'var(--muted)' }}
                    onClick={() => void newSession(p.project_id)}
                  >
                    <span className="stitle" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                      <Plus size={13} /> Nova conversa no projeto
                    </span>
                  </button>
                  {items.map((s) => (
                    <SessionRow
                      key={s.session_id}
                      s={s}
                      active={s.session_id === activeSessionId}
                      onClick={() => selectSession(s.session_id)}
                    />
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="sidebar-foot">
        {status && (
          <>
            <StatusFootRow label={statusLabel('Nodo', status.node.detail)} state={status.node.state} />
            <StatusFootRow label={statusLabel('Servidor', status.server.detail)} state={status.server.state} />
            <StatusFootRow label={statusLabel('Ollama', status.ollama.detail)} state={status.ollama.state} />
            <StatusFootRow label={statusLabel('Harness Pi', status.pi.detail)} state={status.pi.state} />
          </>
        )}
      </div>

      {showNew && <NewProjectModal onClose={() => setShowNew(false)} />}
    </aside>
  );
}

function statusLabel(name: string, detail: string): string {
  return `${name} · ${detail}`;
}

function StatusFootRow({ label, state }: { label: string; state: ServiceStatus }): JSX.Element {
  return (
    <div className="stat-item" title={label}>
      <StatusDot state={state} />
      <span className="label">{label}</span>
    </div>
  );
}

function SessionRow({
  s,
  active,
  onClick,
}: {
  s: Session;
  active: boolean;
  onClick: () => void;
}): JSX.Element {
  return (
    <button className={`session-row ${pathClass(s.inference_path)}`} data-active={active} onClick={onClick}>
      <span className="stitle">{s.title}</span>
      <span className="stime">{relativeTime(s.last_activity_at)}</span>
      <span className="spath">
        <PathPill path={s.inference_path} xs />
        <span className="mono" style={{ fontSize: 10.5, color: 'var(--faint)' }}>
          {s.model}
        </span>
      </span>
    </button>
  );
}
