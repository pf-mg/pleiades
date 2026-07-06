import { useEffect, useState } from 'react';
import {
  ChevronRight,
  Database,
  File as FileIcon,
  FolderOpen,
  GitBranch,
  GitCommitHorizontal,
  MessageSquarePlus,
  Plus,
  Puzzle,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Wrench,
} from 'lucide-react';
import type { DataSource, GitProjectState, Project, Session, SkillPackage, ToolPackage, WorkspaceFile } from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp, useActiveSession } from '../store';
import { fileSize } from '../util';
import { WorkspaceFileActions } from './common';

type Tab = 'arquivos' | 'git' | 'dados' | 'skills' | 'tools';

const DATA_EXTS = ['.csv', '.tsv', '.parquet', '.pq', '.xlsx', '.xls', '.sqlite', '.db'];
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
    const c = getClient();
    void c.getGitState(project.project_id).then(setGit);
  }, [project.project_id]);

  return (
    <section className="context">
      <div className="ctx-tabs">
        <Tabs tab={tab} setTab={setTab} />
      </div>
      <div className="ctx-body">
        {tab === 'arquivos' && <FilesTab files={files} project={project} onRefresh={onRefreshFiles} />}
        {tab === 'git' && <GitTab git={git} project={project} />}
        {tab === 'dados' && <DadosTab project={project} files={files} />}
        {tab === 'skills' && <SkillsTab project={project} />}
        {tab === 'tools' && <ToolsTab project={project} />}
      </div>
    </section>
  );
}

function Tabs({ tab, setTab }: { tab: Tab; setTab: (t: Tab) => void }): JSX.Element {
  const items: { id: Tab; label: string; Icon: typeof FileIcon }[] = [
    { id: 'arquivos', label: 'Arquivos', Icon: FolderOpen },
    { id: 'git', label: 'Git', Icon: GitBranch },
    { id: 'dados', label: 'Dados', Icon: Database },
    { id: 'skills', label: 'Skills', Icon: Puzzle },
    { id: 'tools', label: 'Tools', Icon: Wrench },
  ];
  return (
    <>
      {items.map(({ id, label, Icon }) => (
        <button key={id} className="ctx-tab" data-active={tab === id} onClick={() => setTab(id)}>
          <Icon size={14} /> {label}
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

  return (
    <div>
      <div className="ctx-section-title eyebrow ctx-files-head">
        <span className="ctx-files-path">{project.root_path}</span>
        <button
          type="button"
          className="ctx-files-refresh ctx-files-refresh--always"
          onClick={openInFileManager}
          disabled={!canOpenNative}
          title={canOpenNative ? 'Abrir pasta do projeto no navegador de arquivos' : 'Disponível no app desktop'}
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
            title="Recarregar lista de arquivos"
            aria-label="Recarregar lista de arquivos"
          >
            <RefreshCw size={13} className={refreshing ? 'spin' : undefined} />
          </button>
        )}
      </div>
      {files.map((f) => (
        <TreeNode key={f.file_id} node={f} depth={0} project={project} />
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
}: {
  node: WorkspaceFile;
  depth: number;
  project: Project;
}): JSX.Element {
  const [open, setOpen] = useState(depth < 1);
  const { insertToComposer } = useApp();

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
              <TreeNode key={c.file_id} node={c} depth={depth + 1} project={project} />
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

function GitTab({ git, project }: { git: GitProjectState | null; project: Project }): JSX.Element {
  if (!git || !git.is_git_repo) {
    return (
      <div className="card" style={{ textAlign: 'center' }}>
        <p style={{ color: 'var(--muted)' }}>Sem repositório Git nesta pasta.</p>
        <button className="btn ghost sm" style={{ marginTop: 10 }}>
          Inicializar repositório
        </button>
      </div>
    );
  }
  const dirty = git.working_tree_status.unstaged + git.working_tree_status.untracked > 0;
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
        <span className="gv">{git.commit_policy === 'manual' ? 'commit manual' : 'auto após aprovação'}</span>
      </div>

      <div className="wt-stat">
        <div className="wt">
          <b>{git.working_tree_status.staged}</b>
          <span>staged</span>
        </div>
        <div className="wt">
          <b>{git.working_tree_status.unstaged}</b>
          <span>modificados</span>
        </div>
        <div className="wt">
          <b>{git.working_tree_status.untracked}</b>
          <span>novos</span>
        </div>
      </div>

      <button className="btn subtle sm" style={{ width: '100%' }} disabled={!dirty}>
        <GitCommitHorizontal size={14} /> {dirty ? 'Revisar e commitar' : 'Árvore limpa'}
      </button>
      <p style={{ color: 'var(--faint)', fontSize: 11.5, marginTop: 12, lineHeight: 1.5 }}>
        Último commit <span className="mono">{git.last_commit_hash}</span>. <b>push</b>, rebase e reset
        exigem confirmação explícita.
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
  const { skills, patchSession } = useApp();
  const session = useActiveSession();
  const [busyId, setBusyId] = useState<string | null>(null);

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

  return (
    <div>
      <div className="ctx-section-title eyebrow">Herança da thread (§12A.5)</div>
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

/** F4 — fontes de dados registradas no DuckDB do projeto: registrar/atualizar/remover. */
function DadosTab({ project, files }: { project: Project; files: WorkspaceFile[] }): JSX.Element {
  const [sources, setSources] = useState<DataSource[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [pickQuery, setPickQuery] = useState('');
  // Busca no backend (fora de `files`, que a aba Arquivos trunca por pasta) — projetos com
  // centenas/milhares de arquivos podem ter fontes de dados fora dessa fatia truncada.
  const [pickResults, setPickResults] = useState<WorkspaceFile[] | null>(null);

  const load = (): void => {
    void getClient()
      .listDataSources(project.project_id)
      .then(setSources)
      .catch((e) => setError((e as Error).message));
  };
  useEffect(load, [project.project_id]);

  useEffect(() => {
    if (!picking) {
      setPickResults(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      void getClient()
        .searchWorkspaceFiles(project.project_id, pickQuery)
        .then((results) => {
          if (alive) setPickResults(results);
        });
    }, 150);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [picking, pickQuery, project.project_id]);

  const candidates = collectDataFiles(pickResults ?? files).filter(
    (f) => !(sources ?? []).some((s) => s.relative_path === f.relative_path),
  );

  const register = async (relativePath: string): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      await getClient().registerDataSource(project.project_id, relativePath);
      setPicking(false);
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (sourceId: string): Promise<void> => {
    setBusy(true);
    try {
      await getClient().removeDataSource(sourceId);
      load();
    } finally {
      setBusy(false);
    }
  };

  const refresh = async (sourceId: string): Promise<void> => {
    setBusy(true);
    try {
      await getClient().refreshDataSource(sourceId);
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="ctx-section-title eyebrow row-between" style={{ display: 'flex', alignItems: 'center' }}>
        <span>Fontes de dados</span>
        <button className="btn ghost sm" onClick={() => setPicking((v) => !v)} disabled={busy}>
          <Plus size={13} /> Registrar
        </button>
      </div>

      {picking && (
        <div className="card" style={{ marginBottom: 8 }}>
          <input
            type="text"
            autoFocus
            value={pickQuery}
            onChange={(e) => setPickQuery(e.target.value)}
            placeholder="Buscar por nome ou caminho…"
            style={{ width: '100%', marginBottom: 8 }}
          />
          {candidates.length === 0 ? (
            <p style={{ color: 'var(--faint)', fontSize: 11.5, margin: 0 }}>
              {pickQuery.trim()
                ? 'Nenhum arquivo tabular encontrado com esse termo.'
                : 'Nenhum arquivo CSV/Parquet/XLSX/SQLite disponível no workspace (ou já registrado).'}
            </p>
          ) : (
            candidates.map((f) => (
              <button
                key={f.file_id}
                className="ds-pick"
                disabled={busy}
                onClick={() => void register(f.relative_path)}
                title={`Registrar ${f.relative_path}`}
              >
                <Database size={12} /> <span className="mono">{f.relative_path}</span>
              </button>
            ))
          )}
        </div>
      )}

      {error && <div className="card" style={{ color: 'var(--red)', fontSize: 12 }}>{error}</div>}

      {sources && sources.length === 0 && !picking && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5, lineHeight: 1.5 }}>
          Nenhuma fonte registrada. Registre um arquivo tabular do workspace para consultá-lo em linguagem
          natural — o modelo gera o SQL e o harness executa localmente.
        </p>
      )}

      {(sources ?? []).map((s) => (
        <div className="skill-row" key={s.source_id}>
          <div className="si">
            <b className="mono" style={{ fontSize: 12.5 }}>{s.view_name}</b>
            <div className="sm" style={{ minWidth: 0 }}>
              <span className="tag" style={{ fontSize: 10, flex: '0 0 auto' }}>{s.format}</span>
              <span
                title={s.relative_path}
                style={{
                  color: 'var(--muted)',
                  flex: '1 1 auto',
                  minWidth: 0,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {s.relative_path}
              </span>
              {s.row_count != null && (
                <span style={{ color: 'var(--faint)', flex: '0 0 auto' }}>
                  {s.row_count.toLocaleString('pt-BR')} linhas
                </span>
              )}
            </div>
          </div>
          <div style={{ display: 'flex', gap: 6, alignSelf: 'flex-end' }}>
            <button className="icon-btn" title="Reindexar" onClick={() => void refresh(s.source_id)} disabled={busy}>
              <RefreshCw size={14} />
            </button>
            <button className="icon-btn danger" title="Remover" onClick={() => void remove(s.source_id)} disabled={busy}>
              <Trash2 size={14} />
            </button>
          </div>
        </div>
      ))}

      <p style={{ color: 'var(--faint)', fontSize: 11.5, marginTop: 12, lineHeight: 1.5, display: 'flex', gap: 6 }}>
        <ShieldCheck size={14} style={{ flexShrink: 0, marginTop: 1 }} />
        As consultas rodam em DuckDB local (somente leitura). Com fontes registradas, as ferramentas de
        análise ficam disponíveis ao modelo mesmo sem a persona "Analista de Dados".
      </p>
    </div>
  );
}

/** F7 — ferramentas instaladas: herança do projeto + sobrescrita por thread (como SkillsTab). */
function ToolsTab({ project }: { project: Project }): JSX.Element {
  const { tools, patchSession } = useApp();
  const session = useActiveSession();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [showNative, setShowNative] = useState(false);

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

  return (
    <div>
      <div className="ctx-section-title eyebrow">Ferramentas ativas</div>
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
