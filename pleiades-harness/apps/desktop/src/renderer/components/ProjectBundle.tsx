/**
 * Pacote de projeto — telas de exportar e importar (F17 Fase 2).
 * Spec: `docs/feature-f17-exportacao-importacao-de-projeto.md` §10.
 *
 * Irmãs das telas da F9 (`ResourceBundle.tsx`), no mesmo padrão visual e com o mesmo
 * vocabulário de conflito. A diferença de fundo: lá a unidade é o recurso e o risco é
 * duplicar um kit; aqui a unidade é o caso, e o risco é sobrescrever conversa — por isso o
 * default de cada conflito puxa para preservar o que está nesta máquina.
 *
 * Pontos de entrada: menu ⋮ do projeto na Sidebar (exportar) e o rodapé de projetos
 * (importar), ao lado de "Novo projeto".
 */
import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileArchive,
  FolderOpen,
  FolderTree,
  MessagesSquare,
  Package,
  ShieldAlert,
  Upload,
  X,
} from 'lucide-react';
import type {
  Project,
  ProjectBundleConflictResolution,
  ProjectBundleContents,
  ProjectBundleImportResult,
  ProjectBundleMode,
  ProjectBundlePreview,
  ProjectBundleSessionConflict,
} from '@pleiades/contracts';
import { getClient, isElectron } from '../client';
import { useApp } from '../store';
import { slugify } from '../util';
import { useEscapeToClose } from './common';

const RESOLUTION_LABEL: Record<ProjectBundleConflictResolution, string> = {
  skip: 'Manter a daqui',
  overwrite: 'Trazer do pacote',
  duplicate: 'Ficar com as duas',
};

/** Perfis em que o conteúdo das conversas não deveria circular sem o usuário saber. */
const SIGILO_SENSIVEL = new Set(['local_strict', 'institutional_internal']);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} kB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function DesktopOnlyNotice({ acao }: { acao: string }): JSX.Element | null {
  if (isElectron) return null;
  return (
    <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 14, fontSize: 12 }}>
      <Package size={16} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>Pré-visualização no navegador: {acao} só funciona no aplicativo desktop.</span>
    </div>
  );
}

function ContentsSummary({ contents, mode }: { contents: ProjectBundleContents; mode: ProjectBundleMode }): JSX.Element {
  const parts = [
    `${contents.sessions} conversa(s)`,
    `${contents.messages} mensagem(ns)`,
    `${contents.audit_events} evento(s) de auditoria`,
  ];
  if (contents.data_sources > 0) parts.push(`${contents.data_sources} fonte(s) de dados`);
  if (contents.knowledge_bundles > 0) parts.push(`${contents.knowledge_bundles} wiki(s)`);
  if (contents.routines > 0) parts.push(`${contents.routines} rotina(s)`);
  if (contents.pasted_images > 0) parts.push(`${contents.pasted_images} imagem(ns) colada(s)`);
  if (mode === 'full') parts.push(`${contents.workspace_files} arquivo(s) do workspace`);
  return (
    <span>
      {parts.join(' · ')} — <b>{formatBytes(contents.total_bytes)}</b>
    </span>
  );
}

/* ── Exportar ─────────────────────────────────────────────────────────────── */

export function ExportProjectModal({ project, onClose }: { project: Project; onClose: () => void }): JSX.Element {
  useEscapeToClose(onClose);
  const [mode, setMode] = useState<ProjectBundleMode>('metadata');
  const [includeResources, setIncludeResources] = useState(true);
  const [includeGit, setIncludeGit] = useState(false);
  const [label, setLabel] = useState('');
  const [estimate, setEstimate] = useState<ProjectBundleContents | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ path: string; contents: ProjectBundleContents } | null>(null);

  const sensivel = SIGILO_SENSIVEL.has(project.secrecy_profile);

  // Estimativa ao vivo: no modo "caso completo" é ela que evita o usuário descobrir o
  // tamanho só depois de esperar a gravação de uma pasta de vários GB.
  useEffect(() => {
    if (!isElectron || done) return;
    let alive = true;
    setEstimating(true);
    void getClient()
      .estimateProjectBundle(project.project_id, { mode, include_git: includeGit })
      .then((c) => {
        if (alive) setEstimate(c);
      })
      .catch(() => {
        if (alive) setEstimate(null);
      })
      .finally(() => {
        if (alive) setEstimating(false);
      });
    return () => {
      alive = false;
    };
  }, [project.project_id, mode, includeGit, done]);

  const save = async (): Promise<void> => {
    setError(null);
    const suggested = `${slugify(project.name, 'projeto-pleiades')}.zip`;
    const dest = await window.pleiades?.selectBundleDestination?.(suggested);
    if (!dest) return;
    setBusy(true);
    try {
      const result = await getClient().exportProjectBundle(
        project.project_id,
        { mode, include_resources: includeResources, include_git: includeGit, label },
        dest,
      );
      setDone({ path: result.path, contents: result.manifest.contents });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const modeCard = (value: ProjectBundleMode, title: string, hint: string): JSX.Element => (
    <label
      className="card"
      style={{
        display: 'flex',
        gap: 10,
        alignItems: 'flex-start',
        padding: '10px 12px',
        cursor: 'pointer',
        borderColor: mode === value ? 'var(--green)' : undefined,
      }}
    >
      <input type="radio" checked={mode === value} onChange={() => setMode(value)} style={{ marginTop: 3 }} />
      <span>
        <b style={{ fontSize: 13 }}>{title}</b>
        <p style={{ margin: '2px 0 0', fontSize: 12, color: 'var(--muted)' }}>{hint}</p>
      </span>
    </label>
  );

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(680px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head" style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h3 style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <FolderTree size={17} /> Exportar projeto
            </h3>
            <p>
              Leva o caso "{project.name}" para outra instalação: configurações, instruções,
              conversas e trilha de auditoria. Credenciais e caminhos desta máquina nunca entram no pacote.
            </p>
          </div>
          <button className="icon-btn" aria-label="Fechar" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {done ? (
            <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
              <CheckCircle2 size={18} style={{ color: 'var(--ok, #2e7d32)', flexShrink: 0, marginTop: 2 }} />
              <div style={{ fontSize: 13 }}>
                <b>Projeto exportado.</b>
                <p style={{ margin: '4px 0 0', fontSize: 12 }}>
                  <ContentsSummary contents={done.contents} mode={mode} />
                </p>
                <p style={{ margin: '4px 0 0', fontSize: 12, wordBreak: 'break-all', color: 'var(--muted)' }}>{done.path}</p>
              </div>
            </div>
          ) : (
            <>
              <DesktopOnlyNotice acao="gravar o pacote" />

              <span className="eyebrow">O que levar</span>
              <div className="stack" style={{ gap: 6, margin: '6px 0 16px' }}>
                {modeCard(
                  'metadata',
                  'Só o caso',
                  'Configurações, instruções, conversas, auditoria e metadados. Os arquivos do projeto ficam de fora — use quando a pasta já está sincronizada do outro lado.',
                )}
                {modeCard(
                  'full',
                  'Caso completo',
                  'O mesmo, mais os arquivos do workspace. Pastas derivadas (node_modules, dist, caches) ficam de fora.',
                )}
              </div>

              <div className="stack" style={{ gap: 6, marginBottom: 16 }}>
                <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
                  <input type="checkbox" checked={includeResources} onChange={(e) => setIncludeResources(e.target.checked)} />
                  Incluir assistentes, prompts, skills e ferramentas que o caso usa
                </label>
                {!includeResources && (
                  <p style={{ margin: '0 0 0 24px', fontSize: 12, color: 'var(--warn, #a15c00)' }}>
                    Sem eles, as conversas chegam do outro lado apontando para recursos que podem não existir lá.
                  </p>
                )}
                {mode === 'full' && (
                  <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
                    <input type="checkbox" checked={includeGit} onChange={(e) => setIncludeGit(e.target.checked)} />
                    Incluir o histórico Git (.git)
                  </label>
                )}
                {mode === 'full' && includeGit && (
                  <p style={{ margin: '0 0 0 24px', fontSize: 12, color: 'var(--warn, #a15c00)' }}>
                    O histórico contém tudo o que já esteve na pasta, inclusive o que foi apagado depois.
                  </p>
                )}
              </div>

              <label style={{ display: 'block', marginBottom: 16 }}>
                <span className="eyebrow">Rótulo do pacote (opcional)</span>
                <input
                  type="text"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder="Ex.: Caso 2026/114 — cópia para o notebook"
                  style={{ width: '100%', marginTop: 4 }}
                />
              </label>

              {sensivel && (
                <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', borderColor: 'var(--warn, #a15c00)' }}>
                  <ShieldAlert size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
                  <div style={{ fontSize: 12 }}>
                    <b>Este projeto é de sigilo {project.secrecy_profile === 'local_strict' ? 'estrito' : 'institucional'}.</b>
                    <p style={{ margin: '4px 0 0' }}>
                      O pacote vai conter, em claro, os prompts, as respostas do modelo e os trechos de
                      documentos citados nas conversas. Nada aqui impede a exportação — a escolha é sua,
                      e precisa ser informada.
                    </p>
                  </div>
                </div>
              )}

              {error && (
                <div className="card" style={{ borderColor: 'var(--danger, #b3261e)', fontSize: 12, marginTop: 10 }}>
                  {error}
                </div>
              )}
            </>
          )}
        </div>

        <div className="modal-foot">
          <span style={{ color: 'var(--muted)', fontSize: 12, flex: 1 }}>
            {done ? '' : estimating ? 'Calculando tamanho…' : estimate ? <ContentsSummary contents={estimate} mode={mode} /> : ''}
          </span>
          {done ? (
            <button className="btn" onClick={onClose}>
              Fechar
            </button>
          ) : (
            <>
              <button className="btn ghost" onClick={onClose}>
                Cancelar
              </button>
              <button className="btn" disabled={busy || !isElectron} onClick={() => void save()}>
                <Download size={15} /> {busy ? 'Gravando…' : 'Salvar como…'}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

/* ── Importar ─────────────────────────────────────────────────────────────── */

/** Texto do estado de cada conversa. `identical` não aparece — não há o que decidir. */
function sessionNote(c: ProjectBundleSessionConflict): { text: string; warn: boolean } | null {
  switch (c.local_match) {
    case 'none':
      return null;
    case 'identical':
      return { text: 'igual à daqui', warn: false };
    case 'bundle_newer':
      return { text: 'a do pacote é mais recente', warn: true };
    case 'local_newer':
      return { text: 'a daqui é mais recente', warn: true };
  }
}

/** Default por conversa: nova entra; divergente decide pela data; igual não faz nada. */
function defaultResolution(c: ProjectBundleSessionConflict): ProjectBundleConflictResolution {
  if (c.local_match === 'local_newer') return 'skip';
  return 'overwrite';
}

export function ImportProjectModal({ onClose }: { onClose: () => void }): JSX.Element {
  useEscapeToClose(onClose);
  const { refreshProjects, refreshResources } = useApp();
  const [path, setPath] = useState<string | null>(null);
  const [preview, setPreview] = useState<ProjectBundlePreview | null>(null);
  const [rootPath, setRootPath] = useState<string | null>(null);
  const [sessionResolutions, setSessionResolutions] = useState<Record<string, ProjectBundleConflictResolution>>({});
  const [projectResolution, setProjectResolution] = useState<ProjectBundleConflictResolution>('skip');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ProjectBundleImportResult | null>(null);

  const decidiveis = useMemo(
    () => (preview?.session_conflicts ?? []).filter((c) => c.local_match === 'bundle_newer' || c.local_match === 'local_newer'),
    [preview],
  );

  const load = async (chosen: string | null): Promise<void> => {
    if (!chosen) return;
    setError(null);
    setBusy(true);
    try {
      const p = await getClient().previewProjectBundle(chosen);
      setPath(chosen);
      setPreview(p);
      setSessionResolutions(Object.fromEntries(p.session_conflicts.map((c) => [c.session_id, defaultResolution(c)])));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const chooseRoot = async (): Promise<void> => {
    const dir = await window.pleiades?.selectDirectory?.('Escolher a pasta do projeto nesta máquina');
    if (dir) setRootPath(dir);
  };

  const applyToAll = (r: ProjectBundleConflictResolution): void => {
    setSessionResolutions((prev) => ({ ...prev, ...Object.fromEntries(decidiveis.map((c) => [c.session_id, r])) }));
  };

  const doImport = async (): Promise<void> => {
    if (!path || !rootPath) return;
    setError(null);
    setBusy(true);
    try {
      const res = await getClient().importProjectBundle(path, {
        root_path: rootPath,
        session_resolutions: sessionResolutions,
        project_resolution: projectResolution,
      });
      setResult(res);
      await Promise.all([refreshProjects(), refreshResources()]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const willImport = Object.values(sessionResolutions).filter((r) => r !== 'skip').length;

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(780px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head" style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h3 style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <FolderTree size={17} /> Importar projeto
            </h3>
            <p>
              Traz um caso inteiro de outra instalação. Nada é gravado antes de você revisar o
              que vem no pacote e escolher a pasta do projeto nesta máquina.
            </p>
          </div>
          <button className="icon-btn" aria-label="Fechar" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {result ? (
            <ImportProjectSummary result={result} />
          ) : !preview ? (
            <div className="card kb-empty" style={{ gap: 12 }}>
              <FolderTree size={20} />
              <p>
                Escolha o pacote do projeto — um arquivo <code>.zip</code> ou a pasta do pacote.
              </p>
              <div style={{ display: 'flex', gap: 8, justifyContent: 'center', flexWrap: 'wrap' }}>
                <button className="btn" disabled={busy || !isElectron} onClick={() => void chooseFile(load)}>
                  <FileArchive size={15} /> Escolher .zip…
                </button>
                <button className="btn ghost" disabled={busy || !isElectron} onClick={() => void chooseFolder(load)}>
                  <FolderOpen size={15} /> Escolher pasta…
                </button>
              </div>
              {!isElectron && (
                <p style={{ color: 'var(--muted)', fontSize: 12, margin: '4px 0 0' }}>
                  Disponível apenas no aplicativo desktop.
                </p>
              )}
              {error && <p style={{ color: 'var(--danger, #b3261e)', fontSize: 12, margin: '8px 0 0' }}>{error}</p>}
            </div>
          ) : (
            <>
              <div className="card" style={{ marginBottom: 14, fontSize: 12 }}>
                <div className="row-between" style={{ gap: 12, flexWrap: 'wrap' }}>
                  <b style={{ fontSize: 14 }}>{preview.manifest.project_name}</b>
                  <span style={{ color: 'var(--muted)' }}>
                    {preview.manifest.mode === 'full' ? 'caso completo' : 'só o caso'} ·{' '}
                    {new Date(preview.manifest.generated_at).toLocaleString('pt-BR')}
                  </span>
                </div>
                <p style={{ margin: '6px 0 0' }}>
                  <ContentsSummary contents={preview.manifest.contents} mode={preview.manifest.mode} />
                </p>
                {preview.manifest.generated_by && (
                  <p style={{ margin: '4px 0 0', color: 'var(--muted)' }}>
                    <i>{preview.manifest.generated_by}</i>
                  </p>
                )}
                <p style={{ margin: '6px 0 0', color: 'var(--muted)', wordBreak: 'break-all' }}>{path}</p>
              </div>

              <div className="stack" style={{ gap: 6, marginBottom: 14 }}>
                <span className="eyebrow">Pasta do projeto nesta máquina</span>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <button className="btn ghost" disabled={!isElectron} onClick={() => void chooseRoot()}>
                    <FolderOpen size={15} /> {rootPath ? 'Trocar pasta…' : 'Escolher pasta…'}
                  </button>
                  <span style={{ fontSize: 12, color: rootPath ? undefined : 'var(--muted)', wordBreak: 'break-all' }}>
                    {rootPath ?? 'Nenhuma escolhida — é ela que reconstrói os caminhos do caso.'}
                  </span>
                </div>
              </div>

              {preview.warnings.length > 0 && (
                <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 14 }}>
                  <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
                  <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12 }}>
                    {preview.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

              {preview.project_policy_diff.length > 0 && (
                <div className="card" style={{ marginBottom: 14, borderColor: 'var(--warn, #a15c00)' }}>
                  <span className="eyebrow" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <ShieldAlert size={13} /> A governança do pacote difere da desta máquina
                  </span>
                  <table style={{ width: '100%', fontSize: 12, marginTop: 8, borderCollapse: 'collapse' }}>
                    <thead>
                      <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                        <th style={{ fontWeight: 400 }}>Política</th>
                        <th style={{ fontWeight: 400 }}>Aqui</th>
                        <th style={{ fontWeight: 400 }}>No pacote</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.project_policy_diff.map((d) => (
                        <tr key={d.field}>
                          <td>{d.label}</td>
                          <td>
                            <code>{d.local}</code>
                          </td>
                          <td>
                            <code>{d.bundle}</code>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div style={{ display: 'flex', gap: 6, marginTop: 10, flexWrap: 'wrap' }}>
                    {(['skip', 'overwrite'] as const).map((r) => (
                      <button
                        key={r}
                        className="tag"
                        onClick={() => setProjectResolution(r)}
                        style={{ cursor: 'pointer', fontWeight: projectResolution === r ? 600 : 400, opacity: projectResolution === r ? 1 : 0.6 }}
                      >
                        {r === 'skip' ? 'Manter a governança daqui' : 'Adotar a do pacote'}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="row-between" style={{ marginBottom: 8, gap: 8, flexWrap: 'wrap' }}>
                <span className="eyebrow" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <MessagesSquare size={13} /> Conversas ({preview.session_conflicts.length})
                </span>
                {decidiveis.length > 1 && (
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <span style={{ color: 'var(--muted)', fontSize: 12, alignSelf: 'center' }}>Aplicar a todas:</span>
                    {(['skip', 'overwrite', 'duplicate'] as const).map((r) => (
                      <button key={r} className="btn ghost" style={{ padding: '2px 8px', fontSize: 12 }} onClick={() => applyToAll(r)}>
                        {RESOLUTION_LABEL[r]}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="stack" style={{ gap: 6 }}>
                {preview.session_conflicts.map((c) => {
                  const note = sessionNote(c);
                  const decidivel = c.local_match === 'bundle_newer' || c.local_match === 'local_newer';
                  return (
                    <div key={c.session_id} className="card" style={{ padding: '8px 10px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <span style={{ flex: 1, fontSize: 13, minWidth: 160 }}>
                          {c.title}
                          <span style={{ color: 'var(--muted)' }}> · {c.message_count} mensagem(ns)</span>
                        </span>
                        {note && (
                          <span className="tag" style={note.warn ? { color: 'var(--warn, #a15c00)' } : undefined}>
                            {note.text}
                          </span>
                        )}
                      </div>
                      {decidivel && (
                        <div style={{ display: 'flex', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
                          {(['skip', 'overwrite', 'duplicate'] as const).map((r) => (
                            <button
                              key={r}
                              className="tag"
                              onClick={() => setSessionResolutions((prev) => ({ ...prev, [c.session_id]: r }))}
                              style={{
                                cursor: 'pointer',
                                fontWeight: sessionResolutions[c.session_id] === r ? 600 : 400,
                                opacity: sessionResolutions[c.session_id] === r ? 1 : 0.6,
                              }}
                            >
                              {RESOLUTION_LABEL[r]}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {error && (
                <div className="card" style={{ borderColor: 'var(--danger, #b3261e)', fontSize: 12, marginTop: 10 }}>
                  {error}
                </div>
              )}
            </>
          )}
        </div>

        <div className="modal-foot">
          <span style={{ flex: 1, color: 'var(--muted)', fontSize: 12 }}>
            {preview && !result && !rootPath ? 'Escolha a pasta do projeto para continuar.' : ''}
          </span>
          {result ? (
            <button className="btn" onClick={onClose}>
              Fechar
            </button>
          ) : (
            <>
              <button className="btn ghost" onClick={onClose}>
                Cancelar
              </button>
              {preview && (
                <button className="btn" disabled={busy || !rootPath} onClick={() => void doImport()}>
                  <Upload size={15} /> {busy ? 'Importando…' : `Importar ${willImport} conversa(s)`}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

async function chooseFile(load: (p: string | null) => Promise<void>): Promise<void> {
  await load((await window.pleiades?.selectBundleFile?.()) ?? null);
}

async function chooseFolder(load: (p: string | null) => Promise<void>): Promise<void> {
  await load((await window.pleiades?.selectDirectory?.('Escolher a pasta do pacote de projeto')) ?? null);
}

function ImportProjectSummary({ result }: { result: ProjectBundleImportResult }): JSX.Element {
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <CheckCircle2 size={18} style={{ color: 'var(--ok, #2e7d32)', flexShrink: 0, marginTop: 2 }} />
        <div style={{ fontSize: 13 }}>
          <b>Projeto "{result.project.name}" importado.</b>
          <p style={{ margin: '4px 0 0', fontSize: 12 }}>
            {result.imported_sessions.length} conversa(s)
            {result.skipped_sessions.length > 0 && <> · {result.skipped_sessions.length} preservada(s) como estavam</>}
            {result.imported_resources.length > 0 && <> · {result.imported_resources.length} recurso(s)</>}
          </p>
          <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--muted)', wordBreak: 'break-all' }}>
            {result.project.root_path}
          </p>
        </div>
      </div>

      {result.errors.length > 0 && (
        <div className="card" style={{ borderColor: 'var(--danger, #b3261e)' }}>
          <span className="eyebrow">Erros</span>
          <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 12 }}>
            {result.errors.map((e) => (
              <li key={e.item}>
                <b>{e.item}</b>: {e.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      {result.missing_data_files.length > 0 && (
        <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
          <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
          <div style={{ fontSize: 12 }}>
            <b>{result.missing_data_files.length} fonte(s) de dados sem arquivo.</b>
            <p style={{ margin: '4px 0 0' }}>
              O pacote trouxe o registro das fontes, não os arquivos. Elas voltam a funcionar assim que os
              arquivos aparecerem na pasta do projeto: {result.missing_data_files.join(', ')}.
            </p>
          </div>
        </div>
      )}

      {result.missing_references.length > 0 && (
        <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
          <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
          <div style={{ fontSize: 12 }}>
            <b>{result.missing_references.length} referência(s) não encontrada(s).</b>
            <p style={{ margin: '4px 0 0' }}>
              As conversas citam assistentes, skills ou ferramentas que não existem nesta máquina. Elas
              abrem mesmo assim — instale os pacotes que faltam quando precisar deles.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
