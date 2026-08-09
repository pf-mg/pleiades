/**
 * Pacote de recursos — telas de exportar e importar (F9 fases 2–4).
 * Spec: `docs/feature-f9-exportacao-importacao-de-recursos.md` §5.
 *
 * Ponto de entrada: aba "Pacotes" de "Skills & Ferramentas" (a página que já é o hub de
 * recursos). A spec admitia Rail ou menu "Compartilhar"; ficou aqui para não acrescentar
 * um ícone de navegação permanente a uma ação ocasional. Os botões viviam no cabeçalho,
 * mas ali eram lidos como ações da lista visível — daí a aba própria.
 */
import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  BookOpen,
  CheckCircle2,
  Download,
  FileArchive,
  FolderOpen,
  Library,
  Package,
  Puzzle,
  Upload,
  Wrench,
  X,
} from 'lucide-react';
import {
  RESOURCE_BUNDLE_TYPE_LABEL,
  resolveResourceBundleDependencies,
  resourceBundleSelectionSize,
  type ResourceBundleConflict,
  type ResourceBundleConflictResolution,
  type ResourceBundleImportResult,
  type ResourceBundleItemType,
  type ResourceBundleManifest,
  type ResourceBundleSelection,
  type KnowledgeBundle,
  type ManagedPackPreview,
} from '@pleiades/contracts';
import { getClient, isElectron } from '../client';
import {
  managedDependenciesFromResult,
  managedPackFromPreview,
  resourceBundleBackendNeedsRestart,
} from '../resourceBundleCompat';
import { useApp } from '../store';
import { slugify } from '../util';
import { useEscapeToClose } from './common';

const TYPE_ICON: Record<ResourceBundleItemType, typeof Bot> = {
  persona: Bot,
  prompt_template: BookOpen,
  skill_package: Puzzle,
  tool_package: Wrench,
  knowledge_bundle: Library,
};

function TypeBadge({ type }: { type: ResourceBundleItemType }): JSX.Element {
  const Icon = TYPE_ICON[type];
  return (
    <span className="tag" style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
      <Icon size={12} /> {RESOURCE_BUNDLE_TYPE_LABEL[type]}
    </span>
  );
}

function emptySelection(): ResourceBundleSelection {
  return {
    persona_ids: [],
    template_ids: [],
    skill_package_ids: [],
    tool_package_ids: [],
    knowledge_bundle_ids: [],
  };
}

/**
 * Faixa de aviso para o `preview:web`, onde não há sistema de arquivos. A tela continua
 * navegável (é o ponto do preview: revisão de design) — só a ação de gravar/ler o
 * arquivo é que não existe fora do Electron.
 */
function DesktopOnlyNotice(): JSX.Element | null {
  if (isElectron) return null;
  return (
    <div
      className="card"
      style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 14, fontSize: 12 }}
    >
      <Package size={16} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>
        Pré-visualização no navegador: a seleção abaixo é real, mas gravar e ler o arquivo
        do pacote só funciona no aplicativo desktop.
      </span>
    </div>
  );
}

/* ── Exportar ─────────────────────────────────────────────────────────────── */

export function ExportBundleModal({ onClose }: { onClose: () => void }): JSX.Element {
  useEscapeToClose(onClose);
  const { personas, templates, skills, tools } = useApp();
  const [selection, setSelection] = useState<ResourceBundleSelection>(emptySelection);
  const [label, setLabel] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ path: string; count: number } | null>(null);

  // Personas do sistema são semeadas em toda instalação: exportá-las só geraria
  // conflito garantido do outro lado, sem entregar nada novo.
  const ownPersonas = useMemo(() => personas.filter((p) => p.origin !== 'system'), [personas]);
  /**
   * Wikis do ambiente (F19 Fase 3). Não vêm do `useApp` porque conhecimento de Workspace
   * não faz parte do estado global de recursos — é carregado sob demanda por quem o mostra.
   */
  const [workspaceWikis, setWorkspaceWikis] = useState<KnowledgeBundle[]>([]);
  useEffect(() => {
    let alive = true;
    void getClient()
      .listWorkspaceKnowledgeBundles()
      .then((list) => {
        if (alive) setWorkspaceWikis(list);
      })
      .catch(() => {
        if (alive) setWorkspaceWikis([]);
      });
    return () => {
      alive = false;
    };
  }, []);
  const dependencies = useMemo(
    () => resolveResourceBundleDependencies(
      selection,
      personas,
      skills.map((skill) => skill.skill_package_id),
      tools.map((tool) => tool.tool_package_id),
      workspaceWikis.map((wiki) => wiki.bundle_id),
    ),
    [selection, personas, skills, tools, workspaceWikis],
  );
  const total = resourceBundleSelectionSize(dependencies.selection);

  const toggle = (key: keyof ResourceBundleSelection, id: string): void => {
    setSelection((prev) => {
      const list = prev[key];
      return { ...prev, [key]: list.includes(id) ? list.filter((x) => x !== id) : [...list, id] };
    });
  };

  const toggleAll = (key: keyof ResourceBundleSelection, ids: string[]): void => {
    setSelection((prev) => ({ ...prev, [key]: prev[key].length === ids.length ? [] : [...ids] }));
  };

  const section = (
    title: string,
    key: keyof ResourceBundleSelection,
    items: { id: string; label: string; hint?: string }[],
    Icon: typeof Bot,
  ): JSX.Element => (
    <div style={{ marginBottom: 18 }}>
      <div className="row-between" style={{ marginBottom: 6 }}>
        <span className="eyebrow" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <Icon size={13} /> {title} ({items.length})
        </span>
        {items.length > 0 && (
          <button className="btn ghost" style={{ padding: '2px 8px', fontSize: 12 }} onClick={() => toggleAll(key, items.map((i) => i.id))}>
            {selection[key].length === items.length ? 'Limpar' : 'Selecionar todos'}
          </button>
        )}
      </div>
      {items.length === 0 ? (
        <p style={{ color: 'var(--muted)', fontSize: 12, margin: 0 }}>Nada instalado.</p>
      ) : (
        <div className="stack" style={{ gap: 4 }}>
          {items.map((item) => (
            <label
              key={item.id}
              className="card"
              style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 10px', cursor: 'pointer' }}
            >
              <input
                type="checkbox"
                checked={selection[key].includes(item.id)}
                onChange={() => toggle(key, item.id)}
              />
              <span style={{ flex: 1, fontSize: 13 }}>{item.label}</span>
              {item.hint && <span style={{ color: 'var(--muted)', fontSize: 12 }}>{item.hint}</span>}
            </label>
          ))}
        </div>
      )}
    </div>
  );

  const save = async (): Promise<void> => {
    setError(null);
    const suggested = `${slugify(label || 'kit-pleiades', 'kit-pleiades')}.zip`;
    const dest = await window.pleiades?.selectBundleDestination?.(suggested);
    if (!dest) return;
    setBusy(true);
    try {
      const result = await getClient().exportResourceBundle(dependencies.selection, dest, label);
      setDone({ path: result.path, count: result.manifest.items.length });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(720px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head" style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h3 style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <Package size={17} /> Exportar pacote de recursos
            </h3>
            <p>
              Reúne assistentes, prompts, skills, ferramentas e wikis do ambiente num arquivo
              só — o kit pronto para entregar a um colega. Credenciais e configuração de conexão nunca entram no pacote.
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
              <div>
                <b>{done.count} recurso(s) exportado(s).</b>
                <p style={{ margin: '4px 0 0', fontSize: 12, wordBreak: 'break-all' }}>{done.path}</p>
              </div>
            </div>
          ) : (
            <>
              <DesktopOnlyNotice />
              <label style={{ display: 'block', marginBottom: 16 }}>
                <span className="eyebrow">Rótulo do pacote (opcional)</span>
                <input
                  type="text"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder="Ex.: Kit de OCR e extração de entidades — Núcleo de Informática"
                  style={{ width: '100%', marginTop: 4 }}
                />
              </label>

              {section('Assistentes', 'persona_ids', ownPersonas.map((p) => ({ id: p.persona_id, label: `${p.icon} ${p.name}` })), Bot)}
              {section('Prompts', 'template_ids', templates.map((t) => ({ id: t.template_id, label: t.title, hint: t.area || undefined })), BookOpen)}
              {section('Skills e workflows', 'skill_package_ids', skills.map((s) => ({ id: s.skill_package_id, label: s.name, hint: `v${s.version}` })), Puzzle)}
              {section('Ferramentas', 'tool_package_ids', tools.map((t) => ({ id: t.tool_package_id, label: t.title || t.name, hint: `v${t.version}` })), Wrench)}
              {section(
                'Wikis do ambiente',
                'knowledge_bundle_ids',
                workspaceWikis.map((w) => ({
                  id: w.bundle_id,
                  label: w.name,
                  hint: `${w.doc_count} página(s)`,
                })),
                Library,
              )}

              {resourceBundleSelectionSize(dependencies.selection) > resourceBundleSelectionSize(selection) && (
                <div className="card" style={{ fontSize: 12 }}>
                  As dependências dos assistentes selecionados serão incluídas automaticamente.
                </div>
              )}
              {dependencies.project_knowledge_ids.length > 0 && (
                <div className="card" style={{ fontSize: 12, borderColor: 'var(--amber)' }}>
                  <b>Bases de projeto não cabem neste pacote de recursos.</b> Use “Exportar projeto” para preservar os vínculos com as wikis.
                </div>
              )}
              {dependencies.missing_package_ids.length > 0 && (
                <div className="card" style={{ fontSize: 12, borderColor: 'var(--danger)' }}>
                  Dependências ausentes: {dependencies.missing_package_ids.join(', ')}
                </div>
              )}

              {error && (
                <div className="card" style={{ borderColor: 'var(--danger, #b3261e)', fontSize: 12 }}>
                  {error}
                </div>
              )}
            </>
          )}
        </div>

        <div className="modal-foot">
          <span style={{ color: 'var(--muted)', fontSize: 12, flex: 1 }}>
            {done ? '' : `${total} recurso(s) selecionado(s)`}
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
              <button className="btn" disabled={total === 0 || busy || !isElectron || dependencies.project_knowledge_ids.length > 0 || dependencies.missing_package_ids.length > 0} onClick={() => void save()}>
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

const RESOLUTION_LABEL: Record<ResourceBundleConflictResolution, string> = {
  skip: 'Pular',
  overwrite: 'Substituir',
  duplicate: 'Duplicar',
};

function conflictText(conflict: ResourceBundleConflict): string | null {
  if (conflict.local_match === 'same_id') return 'já existe aqui';
  if (conflict.local_match === 'same_name_different_content') return 'mesmo nome, conteúdo diferente';
  return null;
}

export function ImportBundleModal({ onClose }: { onClose: () => void }): JSX.Element {
  useEscapeToClose(onClose);
  const { refreshResources } = useApp();
  const [path, setPath] = useState<string | null>(null);
  const [manifest, setManifest] = useState<ResourceBundleManifest | null>(null);
  const [conflicts, setConflicts] = useState<ResourceBundleConflict[]>([]);
  const [pack, setPack] = useState<ManagedPackPreview | null>(null);
  const [backendNeedsRestart, setBackendNeedsRestart] = useState(false);
  const [resolutions, setResolutions] = useState<Record<string, ResourceBundleConflictResolution>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResourceBundleImportResult | null>(null);

  const conflicting = useMemo(() => conflicts.filter((c) => c.local_match !== 'none'), [conflicts]);

  const load = async (chosen: string | null): Promise<void> => {
    if (!chosen) return;
    setError(null);
    setBusy(true);
    try {
      const preview = await getClient().previewResourceBundle(chosen);
      setPath(chosen);
      setManifest(preview.manifest);
      setConflicts(preview.conflicts);
      setPack(managedPackFromPreview(preview));
      setBackendNeedsRestart(resourceBundleBackendNeedsRestart(preview));
      // Default conservador: em conflito, não mexe no que já está aqui.
      setResolutions(
        Object.fromEntries(
          preview.conflicts.filter((c) => c.local_match !== 'none').map((c) => [c.item.id, 'skip' as const]),
        ),
      );
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const applyToAll = (resolution: ResourceBundleConflictResolution): void => {
    setResolutions(Object.fromEntries(conflicting.map((c) => [c.item.id, resolution])));
  };

  const doImport = async (): Promise<void> => {
    if (!path) return;
    setError(null);
    setBusy(true);
    try {
      const res = await getClient().importResourceBundle(path, resolutions);
      setResult(res);
      await refreshResources();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const willImport = manifest
    ? manifest.items.filter((item) => {
        const conflict = conflicts.find((c) => c.item.id === item.id && c.item.type === item.type);
        if (!conflict || conflict.local_match === 'none') return true;
        return (resolutions[item.id] ?? 'skip') !== 'skip';
      }).length
    : 0;
  const unsupportedRequired = pack?.dependencies.filter((dependency) =>
    dependency.required && dependency.state === 'unsupported') ?? [];
  const downloadCount = pack?.dependencies.filter((dependency) => dependency.state === 'download_required').length ?? 0;

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(760px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head" style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h3 style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <Package size={17} /> Importar pacote de recursos
            </h3>
            <p>
              Skills e ferramentas do pacote passam pela mesma validação de manifesto da
              instalação normal — estar num pacote não pula nenhuma etapa.
            </p>
          </div>
          <button className="icon-btn" aria-label="Fechar" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {result ? (
            <ImportSummary result={result} />
          ) : !manifest ? (
            <div className="card kb-empty" style={{ gap: 12 }}>
              <Package size={20} />
              <p>Escolha o pacote a importar — um arquivo <code>.zip</code> ou a pasta do pacote.</p>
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
              {error && (
                <p style={{ color: 'var(--danger, #b3261e)', fontSize: 12, margin: '8px 0 0' }}>{error}</p>
              )}
            </div>
          ) : (
            <>
              <div className="card" style={{ marginBottom: 14, fontSize: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                  <span>
                    <b>{manifest.items.length}</b> recurso(s)
                    {manifest.generated_by && (
                      <>
                        {' · '}
                        <i>{manifest.generated_by}</i>
                      </>
                    )}
                  </span>
                  <span style={{ color: 'var(--muted)' }}>{new Date(manifest.generated_at).toLocaleString('pt-BR')}</span>
                </div>
                <p style={{ margin: '6px 0 0', color: 'var(--muted)', wordBreak: 'break-all' }}>{path}</p>
              </div>

              {pack && (
                <div className="card" style={{ marginBottom: 14 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                    <Download size={15} />
                    <b style={{ fontSize: 13 }}>Dependências gerenciadas · {pack.manifest.name}</b>
                    <span className="tag">{pack.platform_key}</span>
                  </div>
                  <p style={{ margin: '0 0 8px', color: 'var(--muted)', fontSize: 12 }}>
                    Nenhum download ocorre no preview. Ao confirmar, o Harness baixa,
                    verifica SHA-256 e ativa somente neste Workspace.
                  </p>
                  <div className="stack" style={{ gap: 5 }}>
                    {pack.dependencies.map((dependency) => (
                      <div key={dependency.id} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
                        <span style={{ flex: 1 }}>
                          <b>{dependency.title}</b> · v{dependency.version} · {dependency.license}
                        </span>
                        <span className="tag" style={dependency.state === 'unsupported' ? { color: 'var(--danger, #b3261e)' } : {}}>
                          {dependency.state === 'installed'
                            ? 'cache verificado'
                            : dependency.state === 'unsupported'
                              ? 'plataforma não suportada'
                              : `baixar${dependency.size_bytes == null ? '' : ` · ${formatBytes(dependency.size_bytes)}`}`}
                        </span>
                      </div>
                    ))}
                  </div>
                  {unsupportedRequired.length > 0 && (
                    <p style={{ color: 'var(--danger, #b3261e)', fontSize: 12, margin: '8px 0 0' }}>
                      O import está bloqueado: {unsupportedRequired.map((dependency) => dependency.title).join(', ')} não tem artefato para esta plataforma.
                    </p>
                  )}
                </div>
              )}

              {backendNeedsRestart && (
                <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 14, borderColor: 'var(--warn, #a15c00)' }}>
                  <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
                  <div style={{ fontSize: 12 }}>
                    <b>Reinicie o PLEIADES antes de importar.</b>
                    <p style={{ margin: '4px 0 0' }}>
                      A interface foi atualizada, mas o processo principal ainda usa o protocolo anterior.
                      O reinício é necessário para instalar dependências gerenciadas com segurança.
                    </p>
                  </div>
                </div>
              )}

              {conflicting.length > 1 && (
                <div className="row-between" style={{ marginBottom: 10, gap: 8, flexWrap: 'wrap' }}>
                  <span className="eyebrow" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <AlertTriangle size={13} /> {conflicting.length} conflito(s)
                  </span>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 12, alignSelf: 'center' }}>Aplicar a todos:</span>
                    {(['skip', 'overwrite', 'duplicate'] as const).map((r) => (
                      <button key={r} className="btn ghost" style={{ padding: '2px 8px', fontSize: 12 }} onClick={() => applyToAll(r)}>
                        {RESOLUTION_LABEL[r]}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="stack" style={{ gap: 6 }}>
                {manifest.items.map((item) => {
                  const conflict = conflicts.find((c) => c.item.id === item.id && c.item.type === item.type);
                  const note = conflict ? conflictText(conflict) : null;
                  return (
                    <div key={`${item.type}:${item.id}`} className="card" style={{ padding: '8px 10px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <TypeBadge type={item.type} />
                        <span style={{ flex: 1, fontSize: 13, minWidth: 160 }}>
                          {item.name}
                          {item.version && <span style={{ color: 'var(--muted)' }}> · v{item.version}</span>}
                        </span>
                        {note && (
                          <span className="tag" style={{ color: 'var(--warn, #a15c00)' }}>
                            {note}
                          </span>
                        )}
                      </div>
                      {note && (
                        <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
                          {(['skip', 'overwrite', 'duplicate'] as const).map((r) => (
                            <button
                              key={r}
                              className="tag"
                              data-on={(resolutions[item.id] ?? 'skip') === r}
                              onClick={() => setResolutions((prev) => ({ ...prev, [item.id]: r }))}
                              style={{
                                cursor: 'pointer',
                                fontWeight: (resolutions[item.id] ?? 'skip') === r ? 600 : 400,
                                opacity: (resolutions[item.id] ?? 'skip') === r ? 1 : 0.6,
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
          <span style={{ flex: 1 }} />
          {result ? (
            <button className="btn" onClick={onClose}>
              Fechar
            </button>
          ) : (
            <>
              <button className="btn ghost" onClick={onClose}>
                Cancelar
              </button>
              {manifest && (
                <button className="btn" disabled={busy || backendNeedsRestart || (willImport === 0 && !pack) || unsupportedRequired.length > 0} onClick={() => void doImport()}>
                  <Upload size={15} /> {busy
                    ? 'Instalando e importando…'
                    : willImport === 0 && pack
                      ? `Ativar dependências${downloadCount > 0 ? ` e baixar ${downloadCount}` : ''}`
                      : `Importar ${willImport} item(ns)${downloadCount > 0 ? ` e baixar ${downloadCount}` : ''}`}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

async function chooseFile(load: (p: string | null) => Promise<void>): Promise<void> {
  await load((await window.pleiades?.selectBundleFile?.()) ?? null);
}

async function chooseFolder(load: (p: string | null) => Promise<void>): Promise<void> {
  await load((await window.pleiades?.selectDirectory?.('Escolher pasta do pacote de recursos')) ?? null);
}

function ImportSummary({ result }: { result: ResourceBundleImportResult }): JSX.Element {
  const managedDependencies = managedDependenciesFromResult(result);
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <CheckCircle2 size={18} style={{ color: 'var(--ok, #2e7d32)', flexShrink: 0, marginTop: 2 }} />
        <div style={{ fontSize: 13 }}>
          <b>{result.imported.length} importado(s)</b>
          {result.skipped.length > 0 && <> · {result.skipped.length} pulado(s)</>}
          {result.errors.length > 0 && <> · {result.errors.length} com erro</>}
        </div>
      </div>

      {result.errors.length > 0 && (
        <div className="card" style={{ borderColor: 'var(--danger, #b3261e)' }}>
          <span className="eyebrow">Erros</span>
          <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 12 }}>
            {result.errors.map((e) => (
              <li key={`${e.item.type}:${e.item.id}`}>
                <b>{e.item.name}</b>: {e.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      {managedDependencies.length > 0 && (
        <div className="card">
          <span className="eyebrow">Dependências gerenciadas</span>
          <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 12 }}>
            {managedDependencies.map((dependency) => (
              <li key={dependency.id}>
                <b>{dependency.title}</b> v{dependency.version} — {dependency.status === 'installed' ? 'baixada e verificada' : dependency.status === 'reused' ? 'cache verificado reutilizado' : 'opcional, não instalada'}
              </li>
            ))}
          </ul>
        </div>
      )}

      {result.missing_references.length > 0 && (
        <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
          <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
          <div style={{ fontSize: 12 }}>
            <b>{result.missing_references.length} referência(s) não encontrada(s).</b>
            <p style={{ margin: '4px 0 0' }}>
              Assistentes importados citam skills ou ferramentas que não existem nesta máquina.
              Eles funcionam mesmo assim — instale os pacotes que faltam ou desmarque as
              referências na edição do assistente.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
