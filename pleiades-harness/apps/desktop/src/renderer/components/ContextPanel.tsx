import { useEffect, useState } from 'react';
import {
  BookOpen,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Database,
  File as FileIcon,
  FolderOpen,
  GitBranch,
  GitCommitHorizontal,
  MessageSquarePlus,
  Puzzle,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Wrench,
} from 'lucide-react';
import { TABULAR_DATA_EXTS, type DataFileSchema, type GitProjectState, type KnowledgeBundle, type Project, type Session, type SkillPackage, type ToolPackage, type WorkspaceFile } from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp, useActiveSession } from '../store';
import { fileSize } from '../util';
import { WorkspaceFileActions } from './common';

type Tab = 'arquivos' | 'git' | 'dados' | 'conhecimento' | 'skills' | 'tools';

const DATA_EXTS = TABULAR_DATA_EXTS;
const PROMPT_EXTS = ['.md', '.txt'];

export function ContextPanel({
  project,
  files,
  onRefreshFiles,
}: {
  project: Project;
  files: WorkspaceFile[];
  onRefreshFiles?: () => void | Promise<void>;
}): JSX.Element {
  const [tab, setTab] = useState<Tab>('arquivos');
  const [git, setGit] = useState<GitProjectState | null>(null);

  useEffect(() => {
    // Recarrega ao trocar de projeto e ao abrir a aba Git (estado pode ter mudado num turno).
    void getClient().getGitState(project.project_id).then(setGit);
  }, [project.project_id, tab]);

  return (
    <section className="context">
      <div className="ctx-tabs">
        <Tabs tab={tab} setTab={setTab} />
      </div>
      <div className="ctx-body">
        {tab === 'arquivos' && <FilesTab files={files} project={project} onRefresh={onRefreshFiles} />}
        {tab === 'git' && <GitTab git={git} project={project} onChanged={setGit} />}
        {tab === 'dados' && <DadosTab project={project} files={files} />}
        {tab === 'conhecimento' && <ConhecimentoTab project={project} files={files} />}
        {tab === 'skills' && <SkillsTab project={project} />}
        {tab === 'tools' && <ToolsTab project={project} />}
      </div>
    </section>
  );
}

function Tabs({ tab, setTab }: { tab: Tab; setTab: (t: Tab) => void }): JSX.Element {
  const items: { id: Tab; label: string; title?: string; Icon: typeof FileIcon }[] = [
    { id: 'arquivos', label: 'Arquivos', Icon: FolderOpen },
    { id: 'git', label: 'Git', Icon: GitBranch },
    { id: 'dados', label: 'Dados', Icon: Database },
    // "Wiki" (não "Conhecimento"): rótulo curto para as 6 abas caberem no painel.
    { id: 'conhecimento', label: 'Wiki', title: 'Conhecimento — wikis OKF do projeto', Icon: BookOpen },
    { id: 'skills', label: 'Skills', Icon: Puzzle },
    { id: 'tools', label: 'Tools', Icon: Wrench },
  ];
  return (
    <>
      {items.map(({ id, label, title, Icon }) => (
        <button key={id} className="ctx-tab" data-active={tab === id} title={title ?? label} onClick={() => setTab(id)}>
          <Icon size={14} /> <span className="ctx-tab-label">{label}</span>
        </button>
      ))}
    </>
  );
}

function FilesTab({
  files,
  project,
  onRefresh,
}: {
  files: WorkspaceFile[];
  project: Project;
  onRefresh?: () => void | Promise<void>;
}): JSX.Element {
  const [refreshing, setRefreshing] = useState(false);
  const [expandSignal, setExpandSignal] = useState<{ version: number; open: boolean } | null>(null);
  const canOpenNative = typeof window !== 'undefined' && !!window.pleiades?.openProjectFolder;

  const refresh = async (): Promise<void> => {
    if (!onRefresh || refreshing) return;
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  };

  const openInFileManager = async (): Promise<void> => {
    if (!canOpenNative) return;
    try {
      const result = await window.pleiades?.openProjectFolder(project.root_path);
      if (result && !result.ok) {
        console.warn(`Falha ao abrir pasta do projeto: ${result.error ?? 'erro desconhecido'}`);
      }
    } catch (err) {
      console.warn(`Falha ao abrir pasta do projeto: ${(err as Error).message}`);
    }
  };

  const expandAll = (): void => setExpandSignal((prev) => ({ version: (prev?.version ?? 0) + 1, open: true }));
  const collapseAll = (): void => setExpandSignal((prev) => ({ version: (prev?.version ?? 0) + 1, open: false }));

  return (
    <div>
      <div className="ctx-section-title eyebrow ctx-files-head">
        <span className="ctx-files-path">{project.root_path}</span>
      </div>
      <div className="ctx-files-actions">
        <button
          type="button"
          className="ctx-files-refresh ctx-files-refresh--always"
          onClick={collapseAll}
          data-tip="Recolher todas as pastas"
          data-tip-align="right"
          aria-label="Recolher todas as pastas"
        >
          <ChevronsDownUp size={13} />
        </button>
        <button
          type="button"
          className="ctx-files-refresh ctx-files-refresh--always"
          onClick={expandAll}
          data-tip="Expandir todas as pastas"
          data-tip-align="right"
          aria-label="Expandir todas as pastas"
        >
          <ChevronsUpDown size={13} />
        </button>
        <button
          type="button"
          className="ctx-files-refresh ctx-files-refresh--always"
          onClick={openInFileManager}
          disabled={!canOpenNative}
          data-tip={canOpenNative ? 'Abrir pasta do projeto no navegador de arquivos' : 'Disponível no app desktop'}
          data-tip-align="right"
          aria-label="Abrir pasta do projeto no navegador de arquivos"
        >
          <FolderOpen size={13} />
        </button>
        {onRefresh && (
          <button
            type="button"
            className="ctx-files-refresh ctx-files-refresh--always"
            onClick={refresh}
            disabled={refreshing}
            data-tip="Recarregar lista de arquivos"
            data-tip-align="right"
            aria-label="Recarregar lista de arquivos"
          >
            <RefreshCw size={13} className={refreshing ? 'spin' : undefined} />
          </button>
        )}
      </div>
      {files.map((f) => (
        <TreeNode key={f.file_id} node={f} depth={0} project={project} expandSignal={expandSignal} />
      ))}
      <p style={{ color: 'var(--faint)', fontSize: 11.5, marginTop: 14, lineHeight: 1.5 }}>
        Cite arquivos com <span className="mono">@</span> no compositor. O agente só acessa esta pasta;
        nada fora dela sem permissão explícita.
      </p>
    </div>
  );
}

function TreeNode({
  node,
  depth,
  project,
  expandSignal,
}: {
  node: WorkspaceFile;
  depth: number;
  project: Project;
  expandSignal?: { version: number; open: boolean } | null;
}): JSX.Element {
  const [open, setOpen] = useState(depth < 1);
  const { insertToComposer } = useApp();

  useEffect(() => {
    if (expandSignal) setOpen(expandSignal.open);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expandSignal?.version]);

  const loadPrompt = async (): Promise<void> => {
    const res = await getClient().readWorkspaceFile(project.project_id, node.relative_path);
    if (!res.ok) {
      window.alert(`Não foi possível carregar "${node.name}": ${res.reason ?? 'erro desconhecido'}`);
      return;
    }
    insertToComposer(res.text);
  };

  if (node.kind === 'more') {
    return (
      <div className="tree-node tree-more" aria-hidden="true">
        <span style={{ width: 13, flex: '0 0 auto' }} />
        <span className="fname" style={{ color: 'var(--faint)', fontStyle: 'italic' }}>
          {node.name}
        </span>
      </div>
    );
  }
  if (node.kind === 'dir') {
    return (
      <div>
        <div
          className="tree-node tree-dir"
          role="button"
          tabIndex={0}
          onClick={() => setOpen((o) => !o)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              setOpen((o) => !o);
            }
          }}
        >
          <ChevronRight
            size={13}
            className="chev"
            style={{ transform: open ? 'rotate(90deg)' : 'none', transition: 'transform .2s', color: 'var(--faint)' }}
          />
          <FolderOpen size={14} color="var(--amber)" />
          <span className="fname">{node.name}</span>
          <WorkspaceFileActions
            className="tree-node-actions"
            rootPath={project.root_path}
            relativePath={node.relative_path}
            kind="dir"
          />
        </div>
        {open && node.children && (
          <div className="tree-children">
            {node.children.map((c) => (
              <TreeNode key={c.file_id} node={c} depth={depth + 1} project={project} expandSignal={expandSignal} />
            ))}
          </div>
        )}
      </div>
    );
  }
  const isPrompt = PROMPT_EXTS.some((ext) => node.name.toLowerCase().endsWith(ext));

  return (
    <div className="tree-node tree-file" title={node.relative_path}>
      <span style={{ width: 13, flex: '0 0 auto' }} />
      <FileIcon size={14} color="var(--muted)" />
      <span className="fname">{node.name}</span>
      <span className="fsize">{fileSize(node.size_bytes)}</span>
      <span className="tree-node-actions">
        {isPrompt && (
          <button
            type="button"
            className="file-ref-action"
            title="Carregar como prompt no compositor"
            aria-label={`Carregar ${node.name} como prompt`}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              void loadPrompt();
            }}
          >
            <MessageSquarePlus size={13} />
          </button>
        )}
        <WorkspaceFileActions className="tree-node-actions-inner" rootPath={project.root_path} relativePath={node.relative_path} />
      </span>
    </div>
  );
}

function GitTab({
  git,
  project,
  onChanged,
}: {
  git: GitProjectState | null;
  project: Project;
  onChanged: (g: GitProjectState | null) => void;
}): JSX.Element {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = async (): Promise<void> => {
    onChanged(await getClient().getGitState(project.project_id));
  };

  const doInit = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      onChanged(await getClient().gitInit(project.project_id));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const doCommit = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      await getClient().gitCommit(project.project_id);
      await refresh();
    } catch (err) {
      setError((err as Error).message);
      await refresh().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  if (!git || !git.is_git_repo) {
    return (
      <div className="card" style={{ textAlign: 'center' }}>
        <p style={{ color: 'var(--muted)' }}>Sem repositório Git nesta pasta.</p>
        <button className="btn ghost sm" style={{ marginTop: 10 }} disabled={busy} onClick={() => void doInit()}>
          {busy ? 'Inicializando…' : 'Inicializar repositório'}
        </button>
        {error && (
          <p style={{ color: 'var(--red, #b3462f)', fontSize: 12, marginTop: 8 }}>{error}</p>
        )}
      </div>
    );
  }
  const s = git.working_tree_status;
  const dirty = s.staged + s.unstaged + s.untracked > 0;
  return (
    <div>
      <div className="git-row">
        <span className="gk">Branch</span>
        <span className="gv" style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
          <GitBranch size={13} color="var(--green)" /> {git.current_branch}
        </span>
      </div>
      {git.remotes.map((r) => (
        <div className="git-row" key={r.name}>
          <span className="gk">{r.name}</span>
          <span className="gv">{r.url}</span>
        </div>
      ))}
      <div className="git-row">
        <span className="gk">Política</span>
        <span className="gv">{git.commit_policy === 'manual' ? 'commit manual' : 'commit automático a cada resposta'}</span>
      </div>
      {git.behind != null && git.behind > 0 && (
        <p style={{ color: 'var(--red, #b3462f)', fontSize: 12, marginTop: 8, lineHeight: 1.5 }}>
          O remoto está <b>{git.behind} commit(s) à frente</b> — um pull é recomendado antes de continuar o trabalho.
        </p>
      )}

      <div className="wt-stat">
        <div className="wt">
          <b>{s.staged}</b>
          <span>staged</span>
        </div>
        <div className="wt">
          <b>{s.unstaged}</b>
          <span>modificados</span>
        </div>
        <div className="wt">
          <b>{s.untracked}</b>
          <span>novos</span>
        </div>
      </div>

      <button className="btn subtle sm" style={{ width: '100%' }} disabled={!dirty || busy} onClick={() => void doCommit()}>
        <GitCommitHorizontal size={14} /> {busy ? 'Commitando…' : dirty ? 'Commitar alterações' : 'Árvore limpa'}
      </button>
      {error && <p style={{ color: 'var(--red, #b3462f)', fontSize: 12, marginTop: 8 }}>{error}</p>}
      <p style={{ color: 'var(--faint)', fontSize: 11.5, marginTop: 12, lineHeight: 1.5 }}>
        {git.last_commit_hash && (
          <>
            Último commit <span className="mono">{git.last_commit_hash}</span>.{' '}
          </>
        )}
        <b>push</b>, rebase e reset exigem confirmação explícita.
      </p>
    </div>
  );
}

/** Which Session array holds the thread override for a given skill kind (§12A.5). */
const SESSION_FIELD_BY_KIND: Record<SkillPackage['kind'], keyof Pick<Session, 'enabled_skill_ids' | 'enabled_workflow_ids' | 'enabled_tool_ids'>> = {
  skill: 'enabled_skill_ids',
  workflow: 'enabled_workflow_ids',
  tool_bundle: 'enabled_tool_ids',
};

const PROJECT_FIELD_BY_KIND: Record<SkillPackage['kind'], keyof Pick<Project, 'default_skill_ids' | 'default_workflow_ids' | 'default_tool_ids'>> = {
  skill: 'default_skill_ids',
  workflow: 'default_workflow_ids',
  tool_bundle: 'default_tool_ids',
};

function SkillsTab({ project }: { project: Project }): JSX.Element {
  const { skills, patchSession, refreshSkills } = useApp();
  const session = useActiveSession();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const toggle = async (sk: SkillPackage, enabled: boolean): Promise<void> => {
    if (!session) return;
    const field = SESSION_FIELD_BY_KIND[sk.kind];
    const current = session[field];
    const next = enabled
      ? [...new Set([...current, sk.skill_package_id])]
      : current.filter((id) => id !== sk.skill_package_id);
    setBusyId(sk.skill_package_id);
    try {
      await patchSession({ [field]: next } as Partial<Session>);
    } finally {
      setBusyId(null);
    }
  };

  const refresh = async (): Promise<void> => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await refreshSkills();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div>
      <div className="ctx-section-title eyebrow ctx-files-head">
        <span className="ctx-files-path">Herança da thread (§12A.5)</span>
        <button
          type="button"
          className="ctx-files-refresh ctx-files-refresh--always"
          onClick={() => void refresh()}
          disabled={refreshing}
          data-tip="Recarregar skills instaladas (ex.: arquivos copiados manualmente)"
          data-tip-align="right"
          aria-label="Recarregar skills instaladas"
        >
          <RefreshCw size={13} className={refreshing ? 'spin' : undefined} />
        </button>
      </div>
      {!session && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5, lineHeight: 1.5 }}>
          Abra ou crie uma conversa para selecionar skills nesta thread.
        </p>
      )}
      {skills.length === 0 && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5, lineHeight: 1.5 }}>
          Nenhum pacote instalado. Instale em <b>Skills</b> (painel lateral) para usá-los aqui.
        </p>
      )}
      {skills.map((sk) => {
        const inherited = (project[PROJECT_FIELD_BY_KIND[sk.kind]] as string[]).includes(sk.skill_package_id);
        const enabled = !!session && session[SESSION_FIELD_BY_KIND[sk.kind]].includes(sk.skill_package_id);
        const overridden = !!session && enabled !== inherited;
        const disabled = !session || busyId === sk.skill_package_id || !sk.enabled;
        return (
          <div className="skill-row" key={sk.skill_package_id}>
            <div className="si">
              <b>{sk.name}</b>
              <div className="sm">
                <span className="mono">{sk.version}</span>
                <span className="tag" style={{ fontSize: 10 }}>
                  {sk.kind}
                </span>
                {!sk.enabled ? (
                  <span style={{ color: 'var(--amber-ink)' }}>desabilitado globalmente</span>
                ) : overridden ? (
                  <span style={{ color: 'var(--amber-ink)' }}>{enabled ? 'ativado na thread' : 'desativado na thread'}</span>
                ) : inherited ? (
                  <span style={{ color: 'var(--green-ink)' }}>herdado do projeto</span>
                ) : null}
              </div>
            </div>
            <button
              type="button"
              className="toggle"
              data-on={enabled}
              disabled={disabled}
              title={
                !sk.enabled
                  ? 'Pacote desabilitado globalmente em Skills'
                  : enabled
                    ? 'Ativo nesta thread — clique para desativar'
                    : 'Inativo — clique para ativar nesta thread'
              }
              aria-label={`${enabled ? 'Desativar' : 'Ativar'} ${sk.name} nesta thread`}
              onClick={() => void toggle(sk, !enabled)}
            />
          </div>
        );
      })}
    </div>
  );
}

/** Coleta arquivos tabulares do workspace (para o seletor de registro de fontes). */
function collectDataFiles(nodes: WorkspaceFile[], acc: WorkspaceFile[] = []): WorkspaceFile[] {
  for (const n of nodes) {
    if (n.kind === 'file' && DATA_EXTS.some((ext) => n.relative_path.toLowerCase().endsWith(ext))) acc.push(n);
    if (n.kind === 'dir' && n.children) collectDataFiles(n.children, acc);
  }
  return acc;
}

type SchemaState = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ok'; schema: DataFileSchema };

/**
 * F4 — navegador de dados: lista os arquivos tabulares que o app enxerga no workspace e mostra
 * a estrutura (colunas/tipos/linhas) sob demanda, ao expandir. Não existe "registro" manual:
 * a view DuckDB é criada/atualizada automaticamente pelo backend (menção @ ou expansão aqui).
 */
function DadosTab({ project, files }: { project: Project; files: WorkspaceFile[] }): JSX.Element {
  const [query, setQuery] = useState('');
  // Busca no backend (fora de `files`, que a aba Arquivos trunca por pasta) — projetos com
  // centenas/milhares de arquivos podem ter dados fora dessa fatia truncada.
  const [searchResults, setSearchResults] = useState<WorkspaceFile[] | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [schemas, setSchemas] = useState<Record<string, SchemaState>>({});

  useEffect(() => {
    if (!query.trim()) {
      setSearchResults(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      void getClient()
        .searchWorkspaceFiles(project.project_id, query)
        .then((results) => {
          if (alive) setSearchResults(results);
        });
    }, 150);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [query, project.project_id]);

  const candidates = collectDataFiles(searchResults ?? files);

  const loadSchema = (relativePath: string): void => {
    setSchemas((prev) => ({ ...prev, [relativePath]: { kind: 'loading' } }));
    void getClient()
      .describeDataFile(project.project_id, relativePath)
      .then((schema) => setSchemas((prev) => ({ ...prev, [relativePath]: { kind: 'ok', schema } })))
      .catch((e) =>
        setSchemas((prev) => ({ ...prev, [relativePath]: { kind: 'error', message: (e as Error).message } })),
      );
  };

  const toggle = (relativePath: string): void => {
    const opening = !expanded[relativePath];
    setExpanded((prev) => ({ ...prev, [relativePath]: opening }));
    const state = schemas[relativePath];
    if (opening && (!state || state.kind === 'error')) loadSchema(relativePath);
  };

  return (
    <div>
      <div className="ctx-section-title eyebrow">Dados do workspace</div>

      <input
        type="text"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Buscar por nome ou caminho…"
        style={{ width: '100%', marginBottom: 8 }}
      />

      {candidates.length === 0 && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5, lineHeight: 1.5 }}>
          {query.trim()
            ? 'Nenhum arquivo tabular encontrado com esse termo.'
            : 'Nenhum arquivo CSV/Parquet/XLSX/SQLite no workspace. Adicione um arquivo de dados à pasta do projeto para analisá-lo.'}
        </p>
      )}

      {candidates.map((f) => {
        const open = !!expanded[f.relative_path];
        const state = schemas[f.relative_path];
        return (
          <div key={f.file_id} style={{ marginBottom: 4 }}>
            <button
              className="ds-pick"
              onClick={() => toggle(f.relative_path)}
              title={f.relative_path}
              style={{ width: '100%' }}
            >
              <ChevronRight
                size={12}
                style={{ flexShrink: 0, transform: open ? 'rotate(90deg)' : 'none', transition: 'transform 0.12s' }}
              />
              <Database size={12} style={{ flexShrink: 0 }} />
              <span className="mono" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {f.relative_path}
              </span>
            </button>
            {open && (
              <div className="card" style={{ margin: '4px 0 8px 18px', fontSize: 11.5 }}>
                {(!state || state.kind === 'loading') && (
                  <span style={{ color: 'var(--faint)' }}>Lendo estrutura…</span>
                )}
                {state?.kind === 'error' && (
                  <span style={{ color: 'var(--red)' }}>Não foi possível ler a estrutura: {state.message}</span>
                )}
                {state?.kind === 'ok' &&
                  state.schema.tables.map((t) => (
                    <div key={t.name} style={{ marginBottom: 6 }}>
                      <div style={{ display: 'flex', gap: 6, alignItems: 'baseline', flexWrap: 'wrap' }}>
                        <b className="mono" style={{ fontSize: 12 }}>{t.name}</b>
                        <span className="tag" style={{ fontSize: 10 }}>{state.schema.format}</span>
                        {t.row_count != null && (
                          <span style={{ color: 'var(--faint)' }}>{t.row_count.toLocaleString('pt-BR')} linhas</span>
                        )}
                      </div>
                      <div style={{ color: 'var(--muted)', lineHeight: 1.6 }}>
                        {t.columns.map((c) => (
                          <span key={c.name} style={{ marginRight: 10, whiteSpace: 'nowrap', display: 'inline-block' }}>
                            <span className="mono">{c.name}</span>{' '}
                            <span style={{ color: 'var(--faint)' }}>{c.type.toLowerCase()}</span>
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
              </div>
            )}
          </div>
        );
      })}

      <p style={{ color: 'var(--faint)', fontSize: 11.5, marginTop: 12, lineHeight: 1.5, display: 'flex', gap: 6 }}>
        <ShieldCheck size={14} style={{ flexShrink: 0, marginTop: 1 }} />
        Cite um arquivo com @ na conversa para analisá-lo — o modelo gera SQL e o harness executa em
        DuckDB local (somente leitura), sem passo de configuração.
      </p>
    </div>
  );
}

/** Achata os diretórios da árvore em caminhos relativos (sugestões do registro de wiki). */
function collectDirPaths(nodes: WorkspaceFile[], acc: string[] = []): string[] {
  for (const n of nodes) {
    if (n.kind === 'dir') {
      acc.push(n.relative_path);
      if (n.children) collectDirPaths(n.children, acc);
    }
  }
  return acc;
}

/**
 * F3 — aba Conhecimento: wikis OKF do projeto. Registrar aponta uma pasta do workspace
 * com index.md na raiz (validação mínima D6, feita no backend com erro acionável);
 * a wiki registrada fica ativa automaticamente nas conversas do projeto (D1).
 */
function ConhecimentoTab({ project, files }: { project: Project; files: WorkspaceFile[] }): JSX.Element {
  const [bundles, setBundles] = useState<KnowledgeBundle[] | null>(null);
  const [relPath, setRelPath] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [loadError, setLoadError] = useState<string | null>(null);

  const reload = async (): Promise<void> => {
    try {
      setBundles(await getClient().listKnowledgeBundles(project.project_id));
      setLoadError(null);
    } catch (err) {
      setBundles([]);
      setLoadError((err as Error).message);
    }
  };

  useEffect(() => {
    setBundles(null);
    setError(null);
    setLoadError(null);
    void getClient()
      .listKnowledgeBundles(project.project_id)
      .then(setBundles)
      .catch((err) => {
        setBundles([]);
        setLoadError((err as Error).message);
      });
  }, [project.project_id]);

  const register = async (): Promise<void> => {
    if (!relPath.trim() || busy) return;
    setBusy(true);
    setError(null);
    const input = {
      project_id: project.project_id,
      root_relative_path: relPath,
      name,
    };
    try {
      await getClient().registerKnowledgeBundle(input);
      setRelPath('');
      setName('');
      await reload();
    } catch (err) {
      const message = (err as Error).message;
      if (message.startsWith('Pasta não encontrada no projeto:')) {
        const rel = relPath.trim();
        const ok = window.confirm(
          `A pasta "${rel}" ainda não existe no projeto. Criar a pasta com um index.md inicial e registrar como wiki?`,
        );
        if (ok) {
          try {
            await getClient().registerKnowledgeBundle({ ...input, create_if_missing: true });
            setRelPath('');
            setName('');
            await reload();
            return;
          } catch (createErr) {
            setError((createErr as Error).message);
            return;
          }
        }
      }
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (bundle: KnowledgeBundle): Promise<void> => {
    const ok = window.confirm(
      `Remover a wiki "${bundle.name}" do projeto? Os arquivos em ${bundle.root_relative_path}/ não serão apagados.`,
    );
    if (!ok) return;
    await getClient().removeKnowledgeBundle(bundle.bundle_id);
    await reload();
  };

  const dirs = collectDirPaths(files);

  return (
    <div>
      <div className="ctx-section-title eyebrow">Wikis do projeto</div>

      {bundles === null && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5 }}>Carregando…</p>
      )}
      {loadError && (
        <div className="card" style={{ textAlign: 'center', marginBottom: 8 }}>
          <p style={{ color: 'var(--red, #b3462f)', fontSize: 12, lineHeight: 1.5 }}>
            Não foi possível carregar as wikis: {loadError}
          </p>
          <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => void reload()}>
            Tentar de novo
          </button>
        </div>
      )}
      {bundles?.length === 0 && !loadError && (
        <div className="card kb-empty">
          <BookOpen size={20} />
          <p>
            Nenhuma wiki registrada. Aponte uma pasta Markdown do projeto — como{' '}
            <span className="mono">docs/wiki</span> ou <span className="mono">.llm-wiki</span> — e o
            assistente passa a consultá-la nas conversas.
          </p>
        </div>
      )}
      {bundles?.map((b) => (
        <div className="card kb-card" key={b.bundle_id}>
          <div className="kb-card-head">
            <BookOpen size={14} className="kb-card-icon" />
            <b className="kb-card-name" title={b.name}>{b.name}</b>
            <span className="kb-card-actions">
              <WorkspaceFileActions
                className="tree-node-actions-inner"
                rootPath={project.root_path}
                relativePath={b.root_relative_path}
                kind="dir"
              />
              <button
                type="button"
                className="file-ref-action"
                title="Remover a wiki do projeto (arquivos preservados)"
                aria-label={`Remover a wiki ${b.name}`}
                onClick={() => void remove(b)}
              >
                <Trash2 size={13} />
              </button>
            </span>
          </div>
          <div className="mono kb-card-path" title={b.root_relative_path}>
            {b.root_relative_path}/
          </div>
          <div className="kb-card-meta">
            <span>{b.doc_count} {b.doc_count === 1 ? 'página' : 'páginas'}</span>
            <span>·</span>
            <span>desde {new Date(b.registered_at).toLocaleDateString('pt-BR')}</span>
            <span className="tag">
              {b.validation.status === 'unvalidated' ? 'não validada' : b.validation.status}
            </span>
          </div>
        </div>
      ))}

      <div className="ctx-section-title eyebrow" style={{ marginTop: 16 }}>Adicionar wiki</div>
      <div className="kb-form">
        <input
          type="text"
          list="kb-dir-suggestions"
          value={relPath}
          onChange={(e) => setRelPath(e.target.value)}
          placeholder="Pasta no projeto (ex.: docs/wiki)"
        />
        <datalist id="kb-dir-suggestions">
          {dirs.map((d) => (
            <option key={d} value={d} />
          ))}
        </datalist>
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Nome (opcional)"
        />
        <button
          className="btn subtle sm"
          disabled={!relPath.trim() || busy}
          onClick={() => void register()}
        >
          <BookOpen size={14} /> {busy ? 'Registrando…' : 'Registrar wiki'}
        </button>
        <p className="kb-form-hint">
          Se a pasta não existir, o app pode criar um esqueleto com <span className="mono">index.md</span>.
        </p>
        {error && <p className="kb-form-error">{error}</p>}
      </div>

      <p className="ctx-footnote">
        <ShieldCheck size={14} />
        <span>
          O assistente consulta a wiki pelo <span className="mono">index.md</span>, cita os
          arquivos lidos no bloco 📚 Fontes e avisa quando a resposta não está na base.
        </span>
      </p>
    </div>
  );
}

/** F7 — ferramentas instaladas: herança do projeto + sobrescrita por thread (como SkillsTab). */
function ToolsTab({ project }: { project: Project }): JSX.Element {
  const { tools, patchSession, refreshTools } = useApp();
  const session = useActiveSession();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [showNative, setShowNative] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const toggle = async (tool: ToolPackage, enabled: boolean): Promise<void> => {
    if (!session) return;
    const next = enabled
      ? [...new Set([...session.enabled_tool_ids, tool.tool_package_id])]
      : session.enabled_tool_ids.filter((id) => id !== tool.tool_package_id);
    setBusyId(tool.tool_package_id);
    try {
      await patchSession({ enabled_tool_ids: next });
    } finally {
      setBusyId(null);
    }
  };

  const refresh = async (): Promise<void> => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await refreshTools();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div>
      <div className="ctx-section-title eyebrow ctx-files-head">
        <span className="ctx-files-path">Ferramentas ativas</span>
        <button
          type="button"
          className="ctx-files-refresh ctx-files-refresh--always"
          onClick={() => void refresh()}
          disabled={refreshing}
          data-tip="Recarregar ferramentas instaladas (ex.: arquivos copiados manualmente)"
          data-tip-align="right"
          aria-label="Recarregar ferramentas instaladas"
        >
          <RefreshCw size={13} className={refreshing ? 'spin' : undefined} />
        </button>
      </div>
      {!session && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5, lineHeight: 1.5 }}>
          Abra ou crie uma conversa para selecionar ferramentas nesta thread.
        </p>
      )}
      {tools.length === 0 && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5, lineHeight: 1.5 }}>
          Nenhuma ferramenta instalada. Instale em <b>Skills & Ferramentas</b> (painel lateral) para usá-las aqui.
        </p>
      )}
      {tools.map((tool) => {
        const inherited = project.default_tool_ids.includes(tool.tool_package_id);
        const enabled = !!session && session.enabled_tool_ids.includes(tool.tool_package_id);
        const overridden = !!session && enabled !== inherited;
        const disabled = !session || busyId === tool.tool_package_id || !tool.enabled;
        const risky = tool.manifest.permissions.network || tool.manifest.permissions.filesystem === 'workspace_write';
        return (
          <div className="skill-row" key={tool.tool_package_id}>
            <div className="si">
              <b className="mono" style={{ fontSize: 12.5 }}>{tool.name}</b>
              <div className="sm">
                <span className="mono">{tool.version}</span>
                {risky && (
                  <span className="tag" style={{ fontSize: 10, color: 'var(--amber-ink)' }}>
                    {tool.manifest.permissions.network ? 'rede' : 'escrita'}
                  </span>
                )}
                {!tool.enabled ? (
                  <span style={{ color: 'var(--amber-ink)' }}>desabilitada globalmente</span>
                ) : overridden ? (
                  <span style={{ color: 'var(--amber-ink)' }}>{enabled ? 'ativada na thread' : 'desativada na thread'}</span>
                ) : inherited ? (
                  <span style={{ color: 'var(--green-ink)' }}>herdada do projeto</span>
                ) : null}
              </div>
            </div>
            <button
              type="button"
              className="toggle"
              data-on={enabled}
              disabled={disabled}
              title={
                !tool.enabled
                  ? 'Ferramenta desabilitada globalmente em Skills & Ferramentas'
                  : enabled
                    ? 'Ativa nesta thread — clique para desativar'
                    : 'Inativa — clique para ativar nesta thread'
              }
              aria-label={`${enabled ? 'Desativar' : 'Ativar'} ${tool.name} nesta thread`}
              onClick={() => void toggle(tool, !enabled)}
            />
          </div>
        );
      })}

      <button
        type="button"
        className="ctx-section-title eyebrow"
        style={{ marginTop: 14, display: 'flex', gap: 4, alignItems: 'center', background: 'none', border: 0, padding: 0, cursor: 'pointer' }}
        onClick={() => setShowNative((v) => !v)}
        aria-expanded={showNative}
      >
        <ChevronRight
          size={12}
          style={{ transform: showNative ? 'rotate(90deg)' : 'none', transition: 'transform .2s' }}
        />
        Ferramentas do Pi (nativas) — perfil {profileLabel(project.permission_profile)}
      </button>
      {showNative && <NativeToolsList project={project} />}

      <p style={{ color: 'var(--faint)', fontSize: 11.5, marginTop: 12, lineHeight: 1.5, display: 'flex', gap: 6 }}>
        <ShieldCheck size={14} style={{ flexShrink: 0, marginTop: 1 }} />
        O modelo solicita a chamada; quem executa é o harness, validando argumentos contra o manifesto e
        bloqueando caminhos fora do workspace.
      </p>
    </div>
  );
}

/** Políticas das ferramentas nativas do Pi (exibição — controladas pelo perfil do projeto). */
function NativeToolsList({ project }: { project: Project }): JSX.Element {
  const native = [
    { name: 'ler_arquivo', scope: 'workspace', danger: false, on: true },
    { name: 'buscar', scope: 'workspace', danger: false, on: true },
    { name: 'aplicar_patch', scope: 'workspace · aprovação', danger: false, on: project.write_policy !== 'denied' },
    { name: 'rodar_comando', scope: 'allowlist · aprovação', danger: false, on: project.command_policy !== 'denied' },
    { name: 'acesso_rede', scope: 'bloqueado por padrão', danger: true, on: project.network_policy !== 'blocked' },
    { name: 'remover_arquivo', scope: 'destrutivo · bloqueado', danger: true, on: false },
  ];
  return (
    <div>
      {native.map((t) => (
        <div className="skill-row" key={t.name}>
          <div className="si">
            <b className="mono" style={{ fontSize: 12.5 }}>
              {t.name}
            </b>
            <div className="sm">
              <span style={{ color: t.danger ? 'var(--red)' : 'var(--muted)' }}>{t.scope}</span>
            </div>
          </div>
          <span
            className="toggle"
            data-on={t.on}
            data-locked={t.danger && !t.on}
            title={t.danger && !t.on ? 'Bloqueado por política' : ''}
          />
        </div>
      ))}
    </div>
  );
}

function profileLabel(p: Project['permission_profile']): string {
  return p === 'conservative' ? 'Conservador' : p === 'trusted_workspace' ? 'Workspace confiável' : 'Leitura livre';
}
