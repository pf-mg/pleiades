import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Archive,
  ArchiveRestore,
  ArrowDownAZ,
  ArrowUpDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Clock,
  FolderInput,
  FolderOutput,
  FolderPlus,
  FolderSymlink,
  MoreVertical,
  Pencil,
  Plus,
  Search,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { SecrecyProfile } from '@pleiades/contracts';
import type { Project, ServiceStatus, Session } from '@pleiades/contracts';
import { useApp } from '../store';
import { fullTimestamp, relativeTime, zoneClass, zoneOfSession } from '../util';
import { PathPill, SecrecyDot, StatusDot, useEscapeToClose } from './common';
import { NewProjectModal } from './NewProjectModal';
import { ExportProjectModal, ImportProjectModal } from './ProjectBundle';
import { EditProjectModal } from './EditProjectModal';
import { MoveProjectModal } from './MoveProjectModal';
import { WorkspaceSwitcher } from './Workspaces';
import { BRAND_NAME } from '@shared/brand';

/**
 * Critérios de ordenação da lista de projetos. `access` é o padrão porque a pergunta mais
 * frequente na sidebar é "onde eu estava?", e não "como se chama?".
 *
 * `secrecy` ordena pela cor da bolinha — o `SecrecyDot` que abre cada linha — na ordem
 * declarada do enum `SecrecyProfile`, que vai do mais restrito (só local) ao misto. É a
 * mesma ordem que o seletor de sigilo já apresenta ao criar um projeto.
 */
type ProjectSort = 'access' | 'name' | 'secrecy';

const PROJECT_SORT_OPTIONS: { id: ProjectSort; label: string; hint: string; icon: JSX.Element }[] = [
  { id: 'access', label: 'Por acesso', hint: 'conversa mais recente primeiro', icon: <Clock size={13} /> },
  { id: 'name', label: 'Por nome', hint: 'A–Z', icon: <ArrowDownAZ size={13} /> },
  { id: 'secrecy', label: 'Por sigilo, depois nome', hint: 'na ordem da bolinha', icon: <ShieldCheck size={13} /> },
];

const SECRECY_RANK = SecrecyProfile.options;

const byName = (a: Project, b: Project): number => a.name.localeCompare(b.name, 'pt-BR');

export function Sidebar(): JSX.Element {
  const {
    projects,
    sessions,
    activeSessionId,
    selectSession,
    newSession,
    deleteProject,
    deleteSession,
    updateProject,
    status,
  } = useApp();
  const [query, setQuery] = useState('');
  const [showArchived, setShowArchived] = useState(() => {
    try {
      return localStorage.getItem('pleiades.show_archived') === '1';
    } catch {
      return false;
    }
  });
  // Grupos começam COLAPSADOS por padrão; o estado persiste em localStorage porque o
  // Sidebar é desmontado ao trocar de view (senão a preferência resetaria a cada aba).
  const [open, setOpenState] = useState<Record<string, boolean>>(() => {
    try {
      const raw = localStorage.getItem('pleiades.projects_open');
      const parsed = raw ? (JSON.parse(raw) as Record<string, boolean>) : {};
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch {
      return {};
    }
  });
  const [standaloneOpen, setStandaloneOpen] = useState(() => {
    try {
      return localStorage.getItem('pleiades.standalone_open') === '1';
    } catch {
      return false;
    }
  });
  const [sort, setSortState] = useState<ProjectSort>(() => {
    try {
      const saved = localStorage.getItem('pleiades.projects_sort');
      return PROJECT_SORT_OPTIONS.some((o) => o.id === saved) ? (saved as ProjectSort) : 'access';
    } catch {
      return 'access';
    }
  });
  const [showNew, setShowNew] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [movingProject, setMovingProject] = useState<Project | null>(null);
  const [exportingProject, setExportingProject] = useState<Project | null>(null);
  const [importingProject, setImportingProject] = useState(false);
  const [deletingProject, setDeletingProject] = useState<Project | null>(null);
  const [archivingProject, setArchivingProject] = useState<Project | null>(null);
  const [deletingSession, setDeletingSession] = useState<Session | null>(null);
  const footRef = useRef<HTMLDivElement>(null);

  // Diálogos de confirmação inline: Esc cancela o que estiver aberto.
  useEscapeToClose(
    () => {
      if (deletingProject) setDeletingProject(null);
      else if (archivingProject) setArchivingProject(null);
      else if (deletingSession) setDeletingSession(null);
    },
    !!deletingProject || !!archivingProject || !!deletingSession,
  );

  // Publica a altura de repouso do rodapé de status (--sidebar-foot-h) para o composer poder
  // espelhá-la de volta — os dois docks inferiores (sidebar-foot e composer) ficam com a mesma
  // altura (o maior dos dois), então seus topos ficam alinhados. Ver efeito simétrico em Composer.
  useEffect(() => {
    const el = footRef.current;
    if (!el) return;
    const publish = (): void => {
      document.documentElement.style.setProperty('--sidebar-foot-h', `${el.getBoundingClientRect().height}px`);
    };
    publish();
    const ro = new ResizeObserver(publish);
    ro.observe(el);
    return () => ro.disconnect();
  }, [status]);

  const toggleShowArchived = (): void => {
    setShowArchived((v) => {
      try {
        localStorage.setItem('pleiades.show_archived', v ? '0' : '1');
      } catch {
        /* preferência não crítica */
      }
      return !v;
    });
  };

  const setOpen = (update: (prev: Record<string, boolean>) => Record<string, boolean>): void => {
    setOpenState((prev) => {
      const next = update(prev);
      try {
        localStorage.setItem('pleiades.projects_open', JSON.stringify(next));
      } catch {
        /* preferência não crítica */
      }
      return next;
    });
  };

  const setSort = (next: ProjectSort): void => {
    setSortState(next);
    try {
      localStorage.setItem('pleiades.projects_sort', next);
    } catch {
      /* preferência não crítica */
    }
  };

  const toggleStandalone = (): void => {
    setStandaloneOpen((v) => {
      try {
        localStorage.setItem('pleiades.standalone_open', v ? '0' : '1');
      } catch {
        /* preferência não crítica */
      }
      return !v;
    });
  };

  // projeto dono da conversa ativa (null = avulsa ou nada ativo) — usado para
  // destacar o cabeçalho do projeto e garantir que o grupo esteja expandido
  const activeProjectId = useMemo(
    () => sessions.find((s) => s.session_id === activeSessionId)?.project_id ?? null,
    [sessions, activeSessionId],
  );

  // ao trocar a conversa ativa, expande o grupo que a contém para que ela fique visível
  useEffect(() => {
    if (!activeSessionId) return;
    if (activeProjectId) {
      setOpen((o) => (o[activeProjectId] ? o : { ...o, [activeProjectId]: true }));
    } else {
      setStandaloneOpen((v) => {
        if (v) return v;
        try {
          localStorage.setItem('pleiades.standalone_open', '1');
        } catch {
          /* preferência não crítica */
        }
        return true;
      });
    }
  }, [activeSessionId, activeProjectId]);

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
  const archivedCount = useMemo(() => projects.filter((p) => p.archived).length, [projects]);

  // Último acesso = conversa mais recente do projeto. Deliberadamente sobre TODAS as
  // conversas, não sobre as filtradas pela busca: digitar no campo de busca não pode
  // reordenar a lista debaixo do cursor.
  const lastAccessByProject = useMemo(() => {
    const map: Record<string, number> = {};
    for (const s of sessions) {
      if (!s.project_id) continue;
      const at = Date.parse(s.last_activity_at);
      if (Number.isFinite(at) && at > (map[s.project_id] ?? 0)) map[s.project_id] = at;
    }
    return map;
  }, [sessions]);

  const visibleProjects = useMemo(() => {
    const list = showArchived ? [...projects] : projects.filter((p) => !p.archived);
    // Todo critério cai no nome como desempate: sem isso, projetos empatados (nunca
    // abertos, ou de mesmo sigilo) trocariam de lugar a cada render.
    if (sort === 'name') return list.sort(byName);
    if (sort === 'secrecy') {
      return list.sort(
        (a, b) =>
          SECRECY_RANK.indexOf(a.secrecy_profile) - SECRECY_RANK.indexOf(b.secrecy_profile) || byName(a, b),
      );
    }
    return list.sort(
      (a, b) => (lastAccessByProject[b.project_id] ?? 0) - (lastAccessByProject[a.project_id] ?? 0) || byName(a, b),
    );
  }, [projects, showArchived, sort, lastAccessByProject]);

  return (
    <aside className="sidebar">
      <div className="sidebar-head drag">
        <span className="kicker eyebrow no-drag">{BRAND_NAME}</span>
        <h1 className="no-drag">PLEIADES</h1>
      </div>

      <div className="sidebar-actions">
        {/* F19 §9.1 — acima da lista de projetos: é onde o usuário já olha para se localizar,
            e é coerente com a hierarquia Workspace → Projeto → Conversa que a Sidebar desenha. */}
        <WorkspaceSwitcher />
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
        <div className="group-label">
          <button
            className="group-toggle"
            data-open={standaloneOpen || !!q}
            title={standaloneOpen ? 'Colapsar conversas avulsas' : 'Expandir conversas avulsas'}
            aria-label={standaloneOpen ? 'Colapsar conversas avulsas' : 'Expandir conversas avulsas'}
            aria-expanded={standaloneOpen || !!q}
            onClick={toggleStandalone}
          >
            <ChevronRight size={14} className="chev" />
            <span className="eyebrow">Conversas avulsas</span>
          </button>
          {standalone.length > 0 && <span className="count">{standalone.length}</span>}
          <button
            className="group-action"
            data-tip="Nova conversa avulsa"
            data-tip-align="right"
            aria-label="Nova conversa avulsa"
            onClick={() => {
              if (!standaloneOpen) toggleStandalone();
              void newSession(null);
            }}
          >
            <Plus size={15} />
          </button>
        </div>
        {/* busca ativa força a lista aberta para não esconder resultados */}
        <div className="project-children" data-open={standaloneOpen || !!q}>
          <div>
            {standalone.map((s) => (
              <SessionRow
                key={s.session_id}
                s={s}
                active={s.session_id === activeSessionId}
                onClick={() => selectSession(s.session_id)}
                menu={<SessionMenuButton session={s} onDelete={() => setDeletingSession(s)} />}
              />
            ))}
          </div>
        </div>

        <div className="group-label">
          <span className="eyebrow">Projetos</span>
          <ProjectSortButton sort={sort} onChange={setSort} />
          <button
            className="group-action"
            data-tip="Colapsar todos"
            aria-label="Colapsar todos os projetos"
            onClick={() => setOpen(() => Object.fromEntries(visibleProjects.map((p) => [p.project_id, false])))}
          >
            <ChevronsDownUp size={15} />
          </button>
          <button
            className="group-action"
            data-tip="Expandir todos"
            aria-label="Expandir todos os projetos"
            onClick={() => setOpen(() => Object.fromEntries(visibleProjects.map((p) => [p.project_id, true])))}
          >
            <ChevronsUpDown size={15} />
          </button>
          {/* F17 — importar caso vindo de outra instalação, irmão de "adicionar projeto". */}
          <button
            className="group-action"
            data-tip="Importar projeto de um pacote"
            data-tip-align="right"
            aria-label="Importar projeto"
            onClick={() => setImportingProject(true)}
          >
            <FolderInput size={15} />
          </button>
          <button
            className="group-action"
            data-tip="Adicionar projeto (pasta)"
            data-tip-align="right"
            aria-label="Adicionar projeto"
            onClick={() => setShowNew(true)}
          >
            <FolderPlus size={15} />
          </button>
        </div>

        {visibleProjects.map((p) => {
          // padrão colapsado; busca ativa força a abertura para não esconder resultados
          const isOpen = (open[p.project_id] ?? false) || !!q;
          const items = byProject[p.project_id] ?? [];
          if (q && items.length === 0 && !p.name.toLowerCase().includes(q)) return null;
          return (
            <div className="project" key={p.project_id} data-archived={p.archived || undefined}>
              <div className="project-row">
                <button
                  className="project-head"
                  data-open={isOpen}
                  data-active={p.project_id === activeProjectId || undefined}
                  onClick={() => setOpen((o) => ({ ...o, [p.project_id]: !isOpen }))}
                >
                  <ChevronRight size={14} className="chev" />
                  <SecrecyDot profile={p.secrecy_profile} />
                  <span className="pname" title={`${p.name} · Pasta: ${p.root_path}`}>
                    {p.name}
                    {p.archived && <span className="archived-tag"> (arquivado)</span>}
                  </span>
                  <span className="count">{items.length}</span>
                </button>
                <ProjectMenuButton
                  project={p}
                  onEdit={() => setEditingProject(p)}
                  onMove={() => setMovingProject(p)}
                  onExport={() => setExportingProject(p)}
                  onArchive={() => setArchivingProject(p)}
                  onDelete={() => setDeletingProject(p)}
                />
                <button
                  className="project-new"
                  data-tip="Nova conversa neste projeto"
                  data-tip-align="right"
                  aria-label={`Nova conversa em ${p.name}`}
                  onClick={() => {
                    setOpen((o) => ({ ...o, [p.project_id]: true }));
                    void newSession(p.project_id);
                  }}
                >
                  <Plus size={15} />
                </button>
              </div>
              <div className="project-children" data-open={isOpen}>
                <div>
                  {items.map((s) => (
                    <SessionRow
                      key={s.session_id}
                      s={s}
                      active={s.session_id === activeSessionId}
                      onClick={() => selectSession(s.session_id)}
                      menu={<SessionMenuButton session={s} onDelete={() => setDeletingSession(s)} />}
                    />
                  ))}
                </div>
              </div>
            </div>
          );
        })}

        {archivedCount > 0 && (
          <div className="show-archived-dock">
            <label className="show-archived-toggle">
              <input type="checkbox" checked={showArchived} onChange={toggleShowArchived} />
              Mostrar projetos arquivados ({archivedCount})
            </label>
          </div>
        )}
      </div>

      <div className="sidebar-foot" ref={footRef}>
        {status && (
          /* Rola a partir da 6ª linha: o número de provedores é aberto (F16) e o rodapé não
             pode crescer indefinidamente — o teto vive em --stat-rows-max (app.css). */
          <div className="sidebar-foot-list">
            <StatusFootRow name="Nodo" detail={status.node.detail} state={status.node.state} />
            <StatusFootRow name="Servidor" detail={status.server.detail} state={status.server.state} />
            <StatusFootRow name="Ollama" detail={status.ollama.detail} state={status.ollama.state} />
            {/* F16 — uma linha por provedor OpenAI-compat configurado. */}
            {(status.providers ?? []).map((prov) => (
              <StatusFootRow key={prov.provider_id} name={prov.label} detail={prov.detail} state={prov.state} />
            ))}
            <StatusFootRow name="Assinaturas" detail={status.pi.detail} state={status.pi.state} />
          </div>
        )}
      </div>

      {showNew && (
        <NewProjectModal
          onClose={() => setShowNew(false)}
          onCreated={(projectId) => setOpen((o) => ({ ...o, [projectId]: true }))}
        />
      )}
      {editingProject && <EditProjectModal project={editingProject} onClose={() => setEditingProject(null)} />}
      {movingProject && <MoveProjectModal project={movingProject} onClose={() => setMovingProject(null)} />}
      {exportingProject && (
        <ExportProjectModal project={exportingProject} onClose={() => setExportingProject(null)} />
      )}
      {importingProject && <ImportProjectModal onClose={() => setImportingProject(false)} />}
      {deletingProject && (
        <div className="scrim" onMouseDown={() => setDeletingProject(null)}>
          <div
            className="modal compact"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-project-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="delete-project-title">Excluir projeto?</h3>
              <p>Esta ação remove "{deletingProject.name}" e todas as conversas associadas a ele.</p>
            </div>
            <div className="modal-foot">
              <button className="btn ghost" onClick={() => setDeletingProject(null)}>
                Cancelar
              </button>
              <button
                className="btn danger"
                onClick={() => {
                  const id = deletingProject.project_id;
                  setDeletingProject(null);
                  void deleteProject(id);
                }}
              >
                Excluir projeto
              </button>
            </div>
          </div>
        </div>
      )}
      {deletingSession && (
        <div className="scrim" onMouseDown={() => setDeletingSession(null)}>
          <div
            className="modal compact"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-session-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="delete-session-title">Excluir conversa?</h3>
              <p>Esta ação remove "{deletingSession.title}" permanentemente.</p>
            </div>
            <div className="modal-foot">
              <button className="btn ghost" onClick={() => setDeletingSession(null)}>
                Cancelar
              </button>
              <button
                className="btn danger"
                onClick={() => {
                  const id = deletingSession.session_id;
                  setDeletingSession(null);
                  void deleteSession(id);
                }}
              >
                Excluir conversa
              </button>
            </div>
          </div>
        </div>
      )}
      {archivingProject && (
        <div className="scrim" onMouseDown={() => setArchivingProject(null)}>
          <div
            className="modal compact"
            role="dialog"
            aria-modal="true"
            aria-labelledby="archive-project-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="archive-project-title">
                {archivingProject.archived ? 'Desarquivar projeto?' : 'Arquivar projeto?'}
              </h3>
              <p>
                {archivingProject.archived
                  ? `"${archivingProject.name}" volta a aparecer na lista de projetos.`
                  : `"${archivingProject.name}" fica oculto da lista de projetos (as conversas são preservadas). Você pode mostrá-lo de novo a qualquer momento.`}
              </p>
            </div>
            <div className="modal-foot">
              <button className="btn ghost" onClick={() => setArchivingProject(null)}>
                Cancelar
              </button>
              <button
                className="btn primary"
                onClick={() => {
                  const id = archivingProject.project_id;
                  const archived = !archivingProject.archived;
                  setArchivingProject(null);
                  void updateProject(id, { archived });
                }}
              >
                {archivingProject.archived ? 'Desarquivar projeto' : 'Arquivar projeto'}
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}

/**
 * Ícone "Ordenar projetos" no cabeçalho do grupo. A preferência é do usuário e persiste em
 * localStorage, como "Mostrar arquivados" e o estado de expansão — a sidebar é desmontada
 * ao trocar de aba, e sem isso a escolha se perderia a cada ida às Configurações.
 */
function ProjectSortButton({
  sort,
  onChange,
}: {
  sort: ProjectSort;
  onChange: (next: ProjectSort) => void;
}): JSX.Element {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const active = PROJECT_SORT_OPTIONS.find((o) => o.id === sort);

  return (
    // `position: static` de propósito: quem ancora o popover é o `.group-label`, para ele
    // alinhar pela borda direita do cabeçalho em vez da do ícone (ver app.css).
    <div className="project-menu" style={{ position: 'static' }} ref={ref}>
      <button
        className="group-action"
        data-tip={`Ordenar projetos · ${active?.label ?? ''}`}
        aria-label="Ordenar projetos"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <ArrowUpDown size={15} />
      </button>
      {open && (
        <div className="popover project-menu-popover" style={{ width: 232 }} role="menu">
          {PROJECT_SORT_OPTIONS.map((option) => (
            <button
              key={option.id}
              className="model-opt"
              role="menuitemradio"
              aria-checked={option.id === sort}
              data-active={option.id === sort}
              onClick={() => {
                setOpen(false);
                onChange(option.id);
              }}
            >
              {option.icon}
              <span className="mo-name">
                <b>{option.label}</b>
                <span className="mo-sub">{option.hint}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Menu flutuante (⋮) com "Editar"/"Mover"/"Arquivar"/"Excluir" — some por padrão, aparece no hover da linha. */
function ProjectMenuButton({
  project,
  onEdit,
  onMove,
  onExport,
  onArchive,
  onDelete,
}: {
  project: Project;
  onEdit: () => void;
  onMove: () => void;
  onExport: () => void;
  onArchive: () => void;
  onDelete: () => void;
}): JSX.Element {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  return (
    <div className="project-menu" ref={ref}>
      <button
        className="project-menu-trigger"
        data-tip="Mais ações"
        data-tip-align="right"
        aria-label={`Mais ações em ${project.name}`}
        onClick={() => setOpen((o) => !o)}
      >
        <MoreVertical size={14} />
      </button>
      {open && (
        <div className="popover project-menu-popover">
          <button
            className="model-opt"
            onClick={() => {
              setOpen(false);
              onEdit();
            }}
          >
            <Pencil size={13} /> Editar projeto
          </button>
          <button
            className="model-opt"
            onClick={() => {
              setOpen(false);
              onMove();
            }}
          >
            <FolderSymlink size={13} /> Mover projeto…
          </button>
          <button
            className="model-opt"
            onClick={() => {
              setOpen(false);
              onExport();
            }}
          >
            <FolderOutput size={13} /> Exportar projeto…
          </button>
          <button
            className="model-opt"
            onClick={() => {
              setOpen(false);
              onArchive();
            }}
          >
            {project.archived ? <ArchiveRestore size={13} /> : <Archive size={13} />}
            {project.archived ? 'Desarquivar projeto' : 'Arquivar projeto'}
          </button>
          <button
            className="model-opt danger"
            onClick={() => {
              setOpen(false);
              onDelete();
            }}
          >
            <Trash2 size={13} /> Excluir projeto
          </button>
        </div>
      )}
    </div>
  );
}

/** Menu flutuante (⋮) da conversa (avulsa ou de projeto) — mesmo padrão auto-esconde do ProjectMenuButton. */
function SessionMenuButton({ session, onDelete }: { session: Session; onDelete: () => void }): JSX.Element {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  return (
    <div className="project-menu session-menu" ref={ref}>
      <button
        className="project-menu-trigger"
        data-tip="Mais ações"
        data-tip-align="right"
        aria-label={`Mais ações em ${session.title}`}
        onClick={() => setOpen((o) => !o)}
      >
        <MoreVertical size={14} />
      </button>
      {open && (
        <div className="popover project-menu-popover">
          <button
            className="model-opt danger"
            onClick={() => {
              setOpen(false);
              onDelete();
            }}
          >
            <Trash2 size={13} /> Excluir conversa
          </button>
        </div>
      )}
    </div>
  );
}

const SERVICE_STATE_LABEL: Record<ServiceStatus, string> = {
  active: 'Ativo',
  degraded: 'Degradado',
  disconnected: 'Desconectado',
  blocked: 'Bloqueado',
  unavailable: 'Indisponível',
  registering: 'Conectando…',
  unconfigured: 'Não configurado',
};

function StatusFootRow({ name, detail, state }: { name: string; detail: string; state: ServiceStatus }): JSX.Element {
  const fullStatus = `${name} · ${detail}`;
  return (
    <div className="stat-item" title={fullStatus} aria-label={fullStatus}>
      <StatusDot state={state} />
      <span className="service-name">{name}</span>
      <span className="service-state">{SERVICE_STATE_LABEL[state]}</span>
    </div>
  );
}

function SessionRow({
  s,
  active,
  onClick,
  menu,
}: {
  s: Session;
  active: boolean;
  onClick: () => void;
  menu?: React.ReactNode;
}): JSX.Element {
  // A custódia de uma conversa em `openai_compat` só existe no endpoint, não na sessão.
  const { models } = useApp();
  const zone = zoneOfSession(s, models);
  return (
    <div
      className={`session-row ${zoneClass(zone)}`}
      data-active={active}
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onClick();
        }
      }}
    >
      <span className="stitle" title={s.title}>
        {s.continued_from_session_id && (
          <span className="chain" title="Continuação de outra conversa (resumo de transição)">
            ⤷{' '}
          </span>
        )}
        {s.title}
      </span>
      {/* cliques no menu não devem selecionar a conversa */}
      {menu && (
        <span className="srow-menu" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
          {menu}
        </span>
      )}
      <span className="stime" title={`Última atividade: ${fullTimestamp(s.last_activity_at)}`}>
        {relativeTime(s.last_activity_at)}
      </span>
      <span className="spath">
        <PathPill path={s.inference_path} zone={zone} xs />
        <span
          className="mono"
          style={{ fontSize: 10.5, color: 'var(--faint)' }}
          title={`Modelo: ${s.model}`}
        >
          {s.model}
        </span>
      </span>
    </div>
  );
}
