import { useEffect, useState } from 'react';
import {
  Boxes,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CircleSlash,
  Cpu,
  Download,
  FolderInput,
  FolderOpen,
  GitBranch,
  KeyRound,
  Package,
  Plus,
  RefreshCw,
  Server,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Trash2,
  Upload,
  Wrench,
  X,
} from 'lucide-react';
import { ExportBundleModal, ImportBundleModal } from './ResourceBundle';
import {
  type AppSettings,
  type ImportableSkill,
  type ModelEndpoint,
  type PiRuntimeUpdateInfo,
  PROVIDER_KEY_OPTIONS,
  type ServiceStatus,
  type SkillInstallSource,
  type SkillPackage,
  type SystemStatus,
  type ToolConfigStatus,
  type ToolPackage,
  type ToolRequirementsResult,
  type PromptInjectionScanResult,
} from '@pleiades/contracts';
import { getClient, isElectron } from '../client';
import { useApp } from '../store';
import { LoginTerminal } from './LoginTerminal';
import { relativeTime } from '../util';
import { APP_EYEBROW } from '@shared/brand';
import { PathPill, StatusDot } from './common';

function PanelHead({ title, desc }: { title: string; desc: string }): JSX.Element {
  return (
    <div className="pv-head">
      <span className="eyebrow">{APP_EYEBROW}</span>
      <h2>{title}</h2>
      <p>{desc}</p>
    </div>
  );
}

/* ── Modelos ─────────────────────────────────────────────────────────────── */
export function ModelsPanel(): JSX.Element {
  const { models, refreshModels } = useApp();
  const [busy, setBusy] = useState(false);
  const refresh = async (): Promise<void> => {
    setBusy(true);
    try {
      await refreshModels();
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    void refresh();
  }, []);
  // Categorias de provedores. Futuramente: outros runtimes locais (LM Studio,
  // vLLM, llama.cpp) e outras APIs remotas ganham grupos próprios aqui.
  const groups: { title: string; items: ModelEndpoint[] }[] = [
    { title: 'Local · Ollama', items: models.filter((m) => m.provider === 'local') },
    {
      title: 'Remoto · Pleiades',
      items: models.filter((m) => m.provider === 'pleiades_server' || m.provider === 'openshift_ai'),
    },
    // APIs configuradas por chave (tarifadas por token) — um grupo por provedor.
    // Só as assinaturas subsidiadas (login via terminal, ex.: openai-codex) ficam em "Assinaturas Pi".
    ...PROVIDER_KEY_OPTIONS.map((p) => ({
      title: `Remoto · ${p.label.replace(/\s*\(.*\)$/, '')}`,
      items: models.filter(
        (m) => m.provider === 'pi_authenticated_provider' && m.model_id.startsWith(`${p.id}/`),
      ),
    })),
    {
      title: 'Remoto · Assinaturas Pi',
      items: models.filter(
        (m) =>
          m.provider === 'pi_authenticated_provider' &&
          !PROVIDER_KEY_OPTIONS.some((p) => m.model_id.startsWith(`${p.id}/`)),
      ),
    },
  ].filter((g) => g.title === 'Local · Ollama' || g.title === 'Remoto · Pleiades' || g.items.length > 0);
  const grouped = new Set(groups.flatMap((g) => g.items.map((m) => m.model_id)));
  const others = models.filter((m) => !grouped.has(m.model_id));
  if (others.length > 0) groups.push({ title: 'Outros', items: others });
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <div className="row-between">
          <PanelHead
            title="Modelos e governança"
            desc="Dual whitelist: um modelo só é usado/compartilhado quando permitido localmente e aprovado centralmente. Inventário Ollama é dinâmico."
          />
          <button className="btn ghost" onClick={() => void refresh()} disabled={busy}>
            <RefreshCw size={15} className={busy ? 'spin' : ''} /> Atualizar inventário
          </button>
        </div>

        <div className="stack">
          {groups.map((g, i) => (
            <ModelGroup key={g.title} title={g.title} items={g.items} first={i === 0} />
          ))}
        </div>
      </div>
    </div>
  );
}

function ModelGroup({ title, items, first }: { title: string; items: ModelEndpoint[]; first: boolean }): JSX.Element {
  const key = `pleiades.models_group.${title}`;
  const [open, setOpen] = useState<boolean>(() => {
    try {
      return localStorage.getItem(key) !== '0';
    } catch {
      return true;
    }
  });
  const toggle = (): void => {
    const next = !open;
    setOpen(next);
    try {
      localStorage.setItem(key, next ? '1' : '0');
    } catch {
      /* ignore */
    }
  };
  return (
    <div>
      <button
        onClick={toggle}
        aria-expanded={open}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 6,
          background: 'none',
          border: 'none',
          padding: 0,
          cursor: 'pointer',
          marginTop: first ? 8 : 18,
          marginBottom: open ? 10 : 0,
          width: '100%',
          textAlign: 'left',
        }}
      >
        {open ? (
          <ChevronDown size={14} color="var(--muted)" />
        ) : (
          <ChevronRight size={14} color="var(--muted)" />
        )}
        <h3 className="eyebrow" style={{ margin: 0 }}>
          {title}
        </h3>
        <span style={{ color: 'var(--faint)', fontSize: 11.5 }}>
          {items.length === 1 ? '1 modelo' : `${items.length} modelos`}
        </span>
      </button>
      {open &&
        (items.length > 0 ? (
          <div className="gov-list">
            {items.map((m) => (
              <GovItem key={m.model_id} m={m} />
            ))}
          </div>
        ) : (
          <p style={{ color: 'var(--faint)', fontSize: 12.5, margin: 0 }}>Nenhum modelo disponível.</p>
        ))}
    </div>
  );
}

function GovItem({ m }: { m: ModelEndpoint }): JSX.Element {
  return (
    <div className="gov-item" data-blocked={!!m.blocked_reason}>
      <Boxes size={18} color="var(--muted)" />
      <div className="gi-name">
        <b>{m.display_name}</b>
        <div className="gi-sub">
          <span className="mono">{m.runtime}</span>
          {m.size_label && <span>{m.size_label}</span>}
          {m.context_window && <span>{(m.context_window / 1000).toFixed(0)}k ctx</span>}
          {m.blocked_reason && <span style={{ color: 'var(--red)' }}>{m.blocked_reason}</span>}
        </div>
      </div>
      <div className="dual">
        <span className={`d ${m.shared_locally ? 'on' : 'off'}`}>
          {m.shared_locally ? <CircleCheck size={13} /> : <CircleSlash size={13} />} local
        </span>
        <span className={`d ${m.approved_centrally ? 'on' : 'off'}`}>
          {m.approved_centrally ? <CircleCheck size={13} /> : <CircleSlash size={13} />} central
        </span>
      </div>
      <PathPill path={m.inference_path} xs />
    </div>
  );
}

/* ── Nodo ────────────────────────────────────────────────────────────────── */
const STATE_TEXT: Record<ServiceStatus, string> = {
  active: 'Ativo',
  degraded: 'Degradado',
  registering: 'Registrando',
  disconnected: 'Desconectado',
  unavailable: 'Indisponível',
  unconfigured: 'Não configurado',
  blocked: 'Bloqueado',
};

export function NodePanel(): JSX.Element {
  const { status, refreshStatus } = useApp();
  const [reconnecting, setReconnecting] = useState(false);
  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);
  if (!status) return <div className="panel-view" />;
  const reconnectServer = async (): Promise<void> => {
    if (reconnecting) return;
    setReconnecting(true);
    try {
      await getClient().reconnectServer();
      await refreshStatus();
    } finally {
      setReconnecting(false);
    }
  };
  const items: { key: keyof SystemStatus; label: string; Icon: typeof Server; detail: string; state: ServiceStatus; recovery?: string; onRecover?: () => void }[] = [
    { key: 'node', label: 'Nodo PLEIADES', Icon: Cpu, detail: status.node.detail, state: status.node.state },
    {
      key: 'server',
      label: 'PLEIADES Server',
      Icon: Server,
      detail: status.server.detail,
      state: status.server.state,
      recovery: reconnecting ? 'Reconectando…' : 'Tentar reconectar',
      onRecover: () => void reconnectServer(),
    },
    { key: 'openshift_ai', label: 'Red Hat OpenShift AI', Icon: Server, detail: status.openshift_ai.detail, state: status.openshift_ai.state },
    { key: 'ollama', label: 'Runtime local · Ollama', Icon: Cpu, detail: status.ollama.detail, state: status.ollama.state },
    { key: 'lm_studio', label: 'Runtime local · LM Studio', Icon: Cpu, detail: status.lm_studio.detail, state: status.lm_studio.state },
    { key: 'pi', label: 'Harness Pi (RPC JSONL)', Icon: Cpu, detail: status.pi.detail, state: status.pi.state },
  ];
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Estado do nodo" desc="Diagnóstico operacional sem terminal — servidor, runtime local, harness Pi e governança." />
        <div className="stack">
          {items.map((it) => (
            <div className="card raise row-between" key={String(it.key)}>
              <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
                <it.Icon size={20} color="var(--muted)" />
                <div>
                  <b style={{ fontSize: 14 }}>{it.label}</b>
                  <div style={{ color: 'var(--muted)', fontSize: 12.5, marginTop: 2 }}>{it.detail}</div>
                </div>
              </div>
              <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
                {it.recovery && it.onRecover && it.state !== 'active' && (
                  <button className="btn ghost sm" onClick={it.onRecover} disabled={reconnecting}>
                    {it.recovery}
                  </button>
                )}
                <span style={{ display: 'inline-flex', gap: 7, alignItems: 'center', fontSize: 12.5 }}>
                  <StatusDot state={it.state} /> {STATE_TEXT[it.state]}
                </span>
              </div>
            </div>
          ))}
          <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <KeyRound size={18} color="var(--green)" />
            <div style={{ fontSize: 12.5, color: 'var(--ink-soft)' }}>
              <b>node_id</b> <span className="mono">{status.node.node_id}</span> — inferência usa Application
              API Key (<span className="mono">node_console</span>); Node Token nunca autoriza chat.
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── Skills & Ferramentas ────────────────────────────────────────────────── */
export function SkillsPanel(): JSX.Element {
  const { skills, tools, refreshSkills, refreshTools } = useApp();
  const [tab, setTab] = useState<'skills' | 'ferramentas'>('skills');
  const [installing, setInstalling] = useState(false);
  const [importing, setImporting] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [bundleExport, setBundleExport] = useState(false);
  const [bundleImport, setBundleImport] = useState(false);

  const switchTab = (next: 'skills' | 'ferramentas'): void => {
    setTab(next);
    setInstalling(false);
    setImporting(false);
  };

  const refresh = async (): Promise<void> => {
    setRefreshing(true);
    try {
      await (tab === 'skills' ? refreshSkills() : refreshTools());
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="panel-view">
      <div className="pv-inner">
        <div className="row-between">
          <PanelHead
            title="Skills & Ferramentas"
            desc={
              tab === 'skills'
                ? 'Skills e workflows do Pi embarcado, isolados em ~/.pleiades/pi-home/agent/skills — independentes das skills globais da máquina. Selecionáveis por projeto e por thread.'
                : 'Ferramentas com manifesto tool.json (function calling gerenciado pelo harness), isoladas em ~/.pleiades/pi-home/agent/tools. Quem executa é o harness, com permissões, logs e validações.'
            }
          />
          {!installing && !importing && (
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                className="btn ghost"
                onClick={() => void refresh()}
                disabled={refreshing}
                title="Recarregar do disco (ex.: arquivos copiados manualmente)"
              >
                <RefreshCw size={15} className={refreshing ? 'spin' : ''} /> Recarregar
              </button>
              {tab === 'skills' && (
                <button className="btn ghost" onClick={() => setImporting(true)}>
                  <FolderInput size={15} /> Importar da máquina…
                </button>
              )}
              <button className="btn ghost" onClick={() => setInstalling(true)}>
                <Plus size={15} /> {tab === 'skills' ? 'Instalar pacote…' : 'Instalar ferramenta…'}
              </button>
            </div>
          )}
        </div>

        {/* F9 — pacote de recursos: um kit com assistentes, prompts, skills e ferramentas. */}
        <div className="row-between" style={{ gap: 8, flexWrap: 'wrap', margin: '2px 0 12px' }}>
          <span style={{ color: 'var(--faint)', fontSize: 12, display: 'flex', gap: 6, alignItems: 'center' }}>
            <Package size={14} style={{ flexShrink: 0 }} /> Pacote de recursos — leve um conjunto
            coerente (assistente + prompts + skills + ferramentas) para outra máquina.
          </span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn ghost" onClick={() => setBundleImport(true)}>
              <Upload size={15} /> Importar pacote…
            </button>
            <button className="btn ghost" onClick={() => setBundleExport(true)}>
              <Download size={15} /> Exportar pacote…
            </button>
          </div>
        </div>

        {bundleExport && <ExportBundleModal onClose={() => setBundleExport(false)} />}
        {bundleImport && <ImportBundleModal onClose={() => setBundleImport(false)} />}

        <div className="seg" style={{ marginBottom: 12, width: 'fit-content' }}>
          <button data-on={tab === 'skills'} onClick={() => switchTab('skills')}>
            <Package size={13} /> Skills
          </button>
          <button data-on={tab === 'ferramentas'} onClick={() => switchTab('ferramentas')}>
            <Wrench size={13} /> Ferramentas
          </button>
        </div>

        {tab === 'skills' ? (
          <div className="stack">
            {installing && <InstallPackageForm onClose={() => setInstalling(false)} />}
            {importing && <ImportSkillsForm onClose={() => setImporting(false)} />}
            {skills.map((sk) => (
              <SkillCard key={sk.skill_package_id} sk={sk} />
            ))}
            {skills.length === 0 && !installing && (
              <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
                Nenhum pacote instalado. Use <b>Instalar pacote…</b> para adicionar uma skill de uma pasta
                local, repositório Git ou pacote npm.
              </div>
            )}
            <p style={{ color: 'var(--faint)', fontSize: 12, display: 'flex', gap: 6 }}>
              <ShieldCheck size={14} style={{ flexShrink: 0 }} /> No piloto a origem não é restrita além de avisos,
              metadados e permission gates. Distribuição central pelo PLEIADES Server é pós-MVP.
            </p>
          </div>
        ) : (
          <div className="stack">
            {installing && <InstallToolForm onClose={() => setInstalling(false)} />}
            {tools.map((tool) => (
              <ToolCard key={tool.tool_package_id} tool={tool} />
            ))}
            {tools.length === 0 && !installing && (
              <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
                Nenhuma ferramenta instalada. Use <b>Instalar ferramenta…</b> para adicionar uma pasta com
                <span className="mono"> tool.json</span> — o modelo passa a poder invocá-la em conversas de projeto.
              </div>
            )}
            <p style={{ color: 'var(--faint)', fontSize: 12, display: 'flex', gap: 6 }}>
              <ShieldCheck size={14} style={{ flexShrink: 0 }} /> O modelo não executa nada diretamente: ele solicita a
              chamada e o harness executa por subprocess, validando argumentos contra o manifesto. Gates de
              escrita/rede chegam na próxima fase.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

/** Selos de permissão declarados no manifesto (feature-f7 §4 — visíveis desde já). */
function ToolPermissionTags({ tool }: { tool: ToolPackage }): JSX.Element {
  const { permissions } = tool.manifest;
  return (
    <>
      {permissions.filesystem === 'workspace_write' ? (
        <span className="tag" style={{ color: 'var(--amber-ink)' }}>
          <ShieldAlert size={12} /> escrita no workspace
        </span>
      ) : (
        <span className="tag" style={{ fontSize: 10 }}>
          {permissions.filesystem === 'workspace_read' ? 'leitura do workspace' : 'sem acesso a arquivos'}
        </span>
      )}
      {permissions.network && (
        <span className="tag" style={{ color: 'var(--amber-ink)' }}>
          <ShieldAlert size={12} /> rede
        </span>
      )}
      {permissions.runs_external_binary && (
        <span className="tag" style={{ fontSize: 10 }}>
          binário externo
        </span>
      )}
    </>
  );
}

/** Diagnóstico de requisitos (RF-020): binários/pacotes com dica acionável. */
function ToolRequirementsStatus({ toolId }: { toolId: string }): JSX.Element {
  const { checkToolRequirements } = useApp();
  const [result, setResult] = useState<ToolRequirementsResult | null>(null);

  useEffect(() => {
    let alive = true;
    checkToolRequirements(toolId)
      .then((r) => alive && setResult(r))
      .catch((err) => alive && setResult({ ok: false, issues: [`Falha ao verificar requisitos: ${(err as Error).message}`] }));
    return () => {
      alive = false;
    };
  }, [checkToolRequirements, toolId]);

  if (!result) {
    return <span style={{ fontSize: 11.5, color: 'var(--faint)' }}>Verificando requisitos…</span>;
  }
  if (result.ok) {
    return (
      <span style={{ fontSize: 11.5, color: 'var(--green-ink)', display: 'inline-flex', gap: 4, alignItems: 'center' }}>
        <CircleCheck size={12} /> requisitos ok
      </span>
    );
  }
  return (
    <span style={{ fontSize: 11.5, color: 'var(--amber-ink)', display: 'grid', gap: 2 }}>
      {result.issues.map((issue) => (
        <span key={issue}>{issue}</span>
      ))}
    </span>
  );
}

/**
 * Configuração global da ferramenta (F7): formulário auto-gerado da seção `config` do
 * manifesto. Campos `secret` são write-only — a UI só sabe se há valor gravado
 * (`secrets_set`); digitar substitui, limpar e salvar remove.
 */
function ToolConfigSection({ tool }: { tool: ToolPackage }): JSX.Element | null {
  const { getToolConfig, setToolConfig } = useApp();
  const [status, setStatus] = useState<ToolConfigStatus | null>(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [secretDraft, setSecretDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let alive = true;
    getToolConfig(tool.tool_package_id)
      .then((s) => alive && setStatus(s))
      .catch(() => alive && setStatus(null));
    return () => {
      alive = false;
    };
  }, [getToolConfig, tool.tool_package_id]);

  if (!status || Object.keys(status.schema).length === 0) return null;

  const fieldValue = (field: string): string =>
    field in draft ? draft[field]! : String(status.values[field] ?? '');

  const save = async (): Promise<void> => {
    setBusy(true);
    try {
      const values: Record<string, string | number | boolean> = {};
      for (const [field, raw] of Object.entries(draft)) {
        const spec = status.schema[field];
        if (!spec || spec.secret) continue;
        if (spec.type === 'integer' || spec.type === 'number') {
          const n = Number(raw);
          if (Number.isFinite(n)) values[field] = spec.type === 'integer' ? Math.trunc(n) : n;
        } else if (spec.type === 'boolean') {
          values[field] = raw === 'true';
        } else {
          values[field] = raw;
        }
      }
      // Segredos: só os campos que o usuário digitou nesta sessão de edição.
      const secrets: Record<string, string | null> = {};
      for (const [field, raw] of Object.entries(secretDraft)) secrets[field] = raw.trim() || null;
      const updated = await setToolConfig(
        tool.tool_package_id,
        values,
        Object.keys(secrets).length > 0 ? secrets : undefined,
      );
      setStatus(updated);
      setDraft({});
      setSecretDraft({});
      setSaved(true);
      window.setTimeout(() => setSaved(false), 1800);
    } catch (err) {
      window.alert(`Falha ao salvar configuração: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ marginTop: 8 }}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <button className="btn ghost sm" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          <Settings2 size={13} /> Configurar
          <ChevronRight size={12} style={{ transform: open ? 'rotate(90deg)' : 'none', transition: 'transform .2s' }} />
        </button>
        {status.missing.length > 0 && (
          <span className="tag" style={{ color: 'var(--amber-ink)' }}>
            <ShieldAlert size={12} /> requer configuração: {status.missing.join(', ')}
          </span>
        )}
        {status.missing.length === 0 && (
          <span style={{ fontSize: 11.5, color: 'var(--green-ink)', display: 'inline-flex', gap: 4, alignItems: 'center' }}>
            <CircleCheck size={12} /> configurada
          </span>
        )}
      </div>
      {open && (
        <div className="card" style={{ marginTop: 8, display: 'grid', gap: 10, padding: 12 }}>
          {Object.entries(status.schema).map(([field, spec]) =>
            spec.secret ? (
              <label key={field} style={{ display: 'grid', gap: 4, fontSize: 12 }}>
                <span>
                  <b className="mono">{field}</b>
                  {spec.required && ' *'}
                  {spec.description && <span style={{ color: 'var(--muted)' }}> — {spec.description}</span>}
                </span>
                <input
                  type="password"
                  autoComplete="new-password"
                  placeholder={status.secrets_set[field] ? 'configurado ✓ — digite para substituir' : 'não configurado'}
                  value={secretDraft[field] ?? ''}
                  onChange={(e) => setSecretDraft((d) => ({ ...d, [field]: e.target.value }))}
                />
              </label>
            ) : (
              <label key={field} style={{ display: 'grid', gap: 4, fontSize: 12 }}>
                <span>
                  <b className="mono">{field}</b>
                  {spec.required && ' *'}
                  {spec.description && <span style={{ color: 'var(--muted)' }}> — {spec.description}</span>}
                </span>
                {spec.type === 'boolean' ? (
                  <select value={fieldValue(field) || 'false'} onChange={(e) => setDraft((d) => ({ ...d, [field]: e.target.value }))}>
                    <option value="true">sim</option>
                    <option value="false">não</option>
                  </select>
                ) : (
                  <input
                    type={spec.type === 'integer' || spec.type === 'number' ? 'number' : 'text'}
                    value={fieldValue(field)}
                    onChange={(e) => setDraft((d) => ({ ...d, [field]: e.target.value }))}
                  />
                )}
              </label>
            ),
          )}
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <button className="btn sm" onClick={() => void save()} disabled={busy}>
              {saved ? <CircleCheck size={13} /> : null} {saved ? 'Salvo' : 'Salvar'}
            </button>
            <span style={{ fontSize: 11, color: 'var(--faint)' }}>
              Segredos ficam no cofre local (nunca no pacote da ferramenta nem em logs).
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

function ToolCard({ tool }: { tool: ToolPackage }): JSX.Element {
  const { setToolEnabled, removeTool } = useApp();
  const [busy, setBusy] = useState(false);

  const toggle = async (): Promise<void> => {
    setBusy(true);
    try {
      await setToolEnabled(tool.tool_package_id, !tool.enabled);
    } finally {
      setBusy(false);
    }
  };

  const openFolder = async (): Promise<void> => {
    const bridge = window.pleiades;
    if (!bridge?.openSkillFolder) return;
    const res = await bridge.openSkillFolder(tool.install_path);
    if (!res.ok) window.alert(`Não foi possível abrir a pasta: ${res.error}`);
  };

  const remove = async (): Promise<void> => {
    if (!window.confirm(`Remover a ferramenta "${tool.name}"? A pasta instalada será apagada.`)) return;
    setBusy(true);
    try {
      await removeTool(tool.tool_package_id);
    } catch (err) {
      window.alert(`Falha ao remover: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card raise row-between" data-disabled={!tool.enabled}>
      <div style={{ minWidth: 0 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
          <b className="mono" style={{ fontSize: 14 }}>{tool.name}</b>
          <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>{tool.title}</span>
          <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>
            {tool.version}
          </span>
          <span className="tag" style={{ fontSize: 10 }}>
            {tool.origin}
          </span>
          {tool.manifest.applet && (
            <span className="tag" style={{ fontSize: 10 }} title="Pacote com face visual (F13) — abra pelo launcher de applets na conversa">
              applet{!tool.manifest.execution ? ' (só visual)' : ''}
            </span>
          )}
          {tool.hash && (
            <span className="mono" title={`sha256 ${tool.hash}`} style={{ fontSize: 10.5, color: 'var(--faint)' }}>
              sha256 {tool.hash.slice(0, 12)}
            </span>
          )}
        </div>
        {tool.description && (
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{tool.description}</div>
        )}
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, flexWrap: 'wrap' }}>
          <ToolPermissionTags tool={tool} />
          <span className="tag" style={{ color: 'var(--amber-ink)' }}>
            <ShieldAlert size={12} /> {tool.signature_status === 'unsigned' ? 'sem assinatura' : tool.signature_status}
          </span>
          <span className="mono" style={{ fontSize: 11, color: 'var(--faint)' }}>
            {tool.install_path}
          </span>
        </div>
        <div style={{ marginTop: 6 }}>
          <ToolRequirementsStatus toolId={tool.tool_package_id} />
        </div>
        <ToolConfigSection tool={tool} />
      </div>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexShrink: 0 }}>
        {isElectron && (
          <button
            className="icon-btn"
            title="Abrir pasta da ferramenta (editar externamente)"
            aria-label={`Abrir pasta de ${tool.name}`}
            onClick={() => void openFolder()}
          >
            <FolderOpen size={15} />
          </button>
        )}
        <button
          className="icon-btn danger"
          title="Remover ferramenta"
          aria-label={`Remover ${tool.name}`}
          onClick={() => void remove()}
          disabled={busy}
        >
          <Trash2 size={15} />
        </button>
        <button
          className="toggle"
          data-on={tool.enabled}
          title={tool.enabled ? 'Habilitada' : 'Desabilitada'}
          aria-label={tool.enabled ? 'Desabilitar' : 'Habilitar'}
          onClick={() => void toggle()}
          disabled={busy}
        />
      </div>
    </div>
  );
}


/**
 * Aviso de checagem de manifesto (F8) quando o pacote ENTROU mas com risco relevante.
 * O bloqueio não passa por aqui: ele vira erro de instalação, com a mensagem do backend.
 * Mantemos o formulário aberto para o usuário reconhecer o aviso — a trilha durável
 * fica na Atividade (`prompt_injection.warn`).
 */
function ManifestScanWarning({ scan }: { scan: PromptInjectionScanResult }): JSX.Element {
  return (
    <div className="install-error" style={{ borderColor: 'var(--amber, #d97706)' }}>
      <ShieldAlert size={14} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>
        Instalado, mas o manifesto tem sinais de <b>prompt injection</b> (risco {scan.risk}).
        O texto de um manifesto chega ao modelo — revise a origem antes de habilitar o pacote.
        {scan.findings.length > 0 && (
          <> Achados: {scan.findings.map((f) => f.category).join(', ')}.</>
        )}
      </span>
    </div>
  );
}

/** Instala uma ferramenta por pasta local, Git ou npm (F7 Fase 3). */
function InstallToolForm({ onClose }: { onClose: () => void }): JSX.Element {
  const { installTool } = useApp();
  const [kind, setKind] = useState<SkillInstallSource['kind']>('folder');
  const [location, setLocation] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scanWarning, setScanWarning] = useState<PromptInjectionScanResult | null>(null);

  const pickFolder = async (): Promise<void> => {
    const selected = await window.pleiades?.selectDirectory?.();
    if (selected) {
      setLocation(selected);
      setError(null);
    }
  };

  const install = async (): Promise<void> => {
    if (!location.trim()) {
      setError('Informe a origem da ferramenta.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await installTool({ kind, location: location.trim() });
      if (!result.ok) {
        setError(result.error ?? 'Falha ao instalar a ferramenta.');
      } else if (result.scan && (result.scan.risk === 'medium' || result.scan.risk === 'high')) {
        setScanWarning(result.scan);
      } else {
        onClose();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card raise install-form">
      <div className="row-between" style={{ alignItems: 'center' }}>
        <h3 className="eyebrow" style={{ margin: 0 }}>
          Instalar ferramenta no Pi
        </h3>
        <button className="icon-btn" title="Cancelar" aria-label="Cancelar" onClick={onClose} disabled={busy}>
          <X size={15} />
        </button>
      </div>

      <div className="seg" style={{ marginTop: 10 }}>
        {INSTALL_KINDS.map(({ kind: k, label, Icon }) => (
          <button
            key={k}
            data-on={kind === k}
            onClick={() => {
              setKind(k);
              setLocation('');
              setError(null);
            }}
            disabled={busy}
          >
            <Icon size={13} /> {label}
          </button>
        ))}
      </div>

      <div className="form-field" style={{ marginTop: 12 }}>
        <label>
          {kind === 'folder' ? 'Pasta da ferramenta (com tool.json)' : kind === 'git' ? 'URL do repositório' : 'Pacote npm (nome[@versão])'}
        </label>
        {kind === 'folder' ? (
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              type="text"
              value={location}
              placeholder="~/ferramentas/hash_arquivo"
              onChange={(e) => setLocation(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void install();
              }}
              disabled={busy}
              style={{ flex: 1 }}
            />
            <button className="btn subtle" onClick={() => void pickFolder()} disabled={busy}>
              <FolderInput size={14} /> Escolher…
            </button>
          </div>
        ) : (
          <input
            type="text"
            value={location}
            placeholder={kind === 'git' ? 'https://github.com/org/ferramenta.git' : '@scope/ferramenta ou ferramenta@1.2.3'}
            onChange={(e) => setLocation(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void install();
            }}
            disabled={busy}
          />
        )}
      </div>

      <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 8 }}>
        O tool.json é validado antes de o pacote entrar no diretório gerenciado; permissões
        declaradas aparecem como selos no card, e o hash sha256 do conteúdo fica registrado
        para auditoria. O manifesto também passa por checagem de prompt injection — seu
        texto chega ao modelo como schema de function calling.
      </p>

      {error && (
        <div className="install-error">
          <ShieldAlert size={14} style={{ flexShrink: 0, marginTop: 1 }} /> {error}
        </div>
      )}

      {scanWarning && <ManifestScanWarning scan={scanWarning} />}

      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 12 }}>
        {scanWarning ? (
          <button className="btn" onClick={onClose}>
            Entendi
          </button>
        ) : (
          <>
            <button className="btn ghost" onClick={onClose} disabled={busy}>
              Cancelar
            </button>
            <button className="btn" onClick={() => void install()} disabled={busy || !location.trim()}>
              {busy ? <RefreshCw size={15} className="spin" /> : <Download size={15} />}
              {busy ? 'Instalando…' : 'Instalar'}
            </button>
          </>
        )}
      </div>
    </div>
  );
}

function SkillCard({ sk }: { sk: SkillPackage }): JSX.Element {
  const { setSkillEnabled, removeSkill } = useApp();
  const [busy, setBusy] = useState(false);

  const toggle = async (): Promise<void> => {
    setBusy(true);
    try {
      await setSkillEnabled(sk.skill_package_id, !sk.enabled);
    } finally {
      setBusy(false);
    }
  };

  const openFolder = async (): Promise<void> => {
    const bridge = window.pleiades;
    if (!bridge?.openSkillFolder) return;
    const res = await bridge.openSkillFolder(sk.install_path);
    if (!res.ok) window.alert(`Não foi possível abrir a pasta: ${res.error}`);
  };

  const remove = async (): Promise<void> => {
    if (!window.confirm(`Remover o pacote "${sk.name}"? A pasta instalada será apagada.`)) return;
    setBusy(true);
    try {
      await removeSkill(sk.skill_package_id);
    } catch (err) {
      window.alert(`Falha ao remover: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card raise row-between" data-disabled={!sk.enabled}>
      <div style={{ minWidth: 0 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
          <b style={{ fontSize: 14 }}>{sk.name}</b>
          <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>
            {sk.version}
          </span>
          <span className="tag">{sk.kind}</span>
          <span className="tag" style={{ fontSize: 10 }}>
            {sk.origin}
          </span>
        </div>
        {sk.description && (
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{sk.description}</div>
        )}
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, flexWrap: 'wrap' }}>
          {sk.signature_status === 'valid' ? (
            <span className="tag" style={{ color: 'var(--green-ink)' }}>
              <ShieldCheck size={12} /> assinado
            </span>
          ) : (
            <span className="tag" style={{ color: 'var(--amber-ink)' }}>
              <ShieldAlert size={12} /> {sk.signature_status === 'unsigned' ? 'sem assinatura' : 'origem desconhecida'}
            </span>
          )}
          <span className="mono" style={{ fontSize: 11, color: 'var(--faint)' }}>
            {sk.install_path}
          </span>
          {sk.declared_permissions.map((p) => (
            <span className="tag" key={p} style={{ fontSize: 10 }}>
              {p}
            </span>
          ))}
        </div>
      </div>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexShrink: 0 }}>
        {isElectron && (
          <button
            className="icon-btn"
            title="Abrir pasta da skill (editar externamente)"
            aria-label={`Abrir pasta de ${sk.name}`}
            onClick={() => void openFolder()}
          >
            <FolderOpen size={15} />
          </button>
        )}
        <button
          className="icon-btn danger"
          title="Remover pacote"
          aria-label={`Remover ${sk.name}`}
          onClick={() => void remove()}
          disabled={busy}
        >
          <Trash2 size={15} />
        </button>
        <button
          className="toggle"
          data-on={sk.enabled}
          title={sk.enabled ? 'Habilitado' : 'Desabilitado'}
          aria-label={sk.enabled ? 'Desabilitar' : 'Habilitar'}
          onClick={() => void toggle()}
          disabled={busy}
        />
      </div>
    </div>
  );
}

/** Import skills found in the machine's global ~/.agents/skills into the isolated Pi dir. */
function ImportSkillsForm({ onClose }: { onClose: () => void }): JSX.Element {
  const { listImportableSkills, importSkill } = useApp();
  const [items, setItems] = useState<ImportableSkill[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    listImportableSkills()
      .then((list) => alive && setItems(list))
      .catch((err) => alive && setError((err as Error).message));
    return () => {
      alive = false;
    };
  }, [listImportableSkills]);

  const doImport = async (name: string): Promise<void> => {
    setBusy(name);
    setError(null);
    try {
      await importSkill(name);
      setItems((list) => (list ?? []).filter((s) => s.name !== name));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="card stack">
      <div className="row-between">
        <strong style={{ fontSize: 14 }}>Importar de ~/.agents/skills</strong>
        <button className="btn ghost" onClick={onClose}>Fechar</button>
      </div>
      <p style={{ color: 'var(--muted)', fontSize: 12 }}>
        Skills globais da máquina (não usadas pelo Pi embarcado até serem importadas). Importar copia a
        pasta para o diretório isolado do Pi.
      </p>
      {error && <div className="card" style={{ color: 'var(--danger, #c00)', fontSize: 12 }}>{error}</div>}
      {items === null && <div style={{ color: 'var(--faint)', fontSize: 12 }}>Procurando…</div>}
      {items !== null && items.length === 0 && (
        <div style={{ color: 'var(--faint)', fontSize: 12 }}>
          Nenhuma skill nova encontrada em ~/.agents/skills.
        </div>
      )}
      {items?.map((s) => (
        <div key={s.name} className="row-between" style={{ gap: 8 }}>
          <div style={{ minWidth: 0 }}>
            <div className="mono" style={{ fontSize: 13 }}>{s.name}</div>
            {s.description && (
              <div style={{ color: 'var(--muted)', fontSize: 12, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {s.description}
              </div>
            )}
          </div>
          <button className="btn ghost" disabled={busy !== null} onClick={() => doImport(s.name)}>
            {busy === s.name ? 'Importando…' : 'Importar'}
          </button>
        </div>
      ))}
    </div>
  );
}

const INSTALL_KINDS: { kind: SkillInstallSource['kind']; label: string; Icon: typeof Package; hint: string }[] = [
  { kind: 'folder', label: 'Pasta local', Icon: FolderInput, hint: 'Copia a pasta da skill (com SKILL.md) para o diretório gerenciado.' },
  { kind: 'git', label: 'Repositório Git', Icon: GitBranch, hint: 'git clone --depth 1 da URL para o diretório gerenciado.' },
  { kind: 'npm', label: 'Pacote npm', Icon: Package, hint: 'npm pack do pacote; conteúdo extraído no diretório gerenciado.' },
];

function InstallPackageForm({ onClose }: { onClose: () => void }): JSX.Element {
  const { installSkill } = useApp();
  const [kind, setKind] = useState<SkillInstallSource['kind']>('folder');
  const [location, setLocation] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scanWarning, setScanWarning] = useState<PromptInjectionScanResult | null>(null);

  const active = INSTALL_KINDS.find((k) => k.kind === kind)!;

  const pickFolder = async (): Promise<void> => {
    const selected = await window.pleiades?.selectDirectory?.();
    if (selected) {
      setLocation(selected);
      setError(null);
    }
  };

  const install = async (): Promise<void> => {
    if (!location.trim()) {
      setError('Informe a origem do pacote.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await installSkill({ kind, location: location.trim() });
      if (!result.ok) {
        setError(result.error ?? 'Falha ao instalar o pacote.');
      } else if (result.scan && (result.scan.risk === 'medium' || result.scan.risk === 'high')) {
        setScanWarning(result.scan);
      } else {
        onClose();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card raise install-form">
      <div className="row-between" style={{ alignItems: 'center' }}>
        <h3 className="eyebrow" style={{ margin: 0 }}>
          Instalar pacote no Pi
        </h3>
        <button className="icon-btn" title="Cancelar" aria-label="Cancelar" onClick={onClose} disabled={busy}>
          <X size={15} />
        </button>
      </div>

      <div className="seg" style={{ marginTop: 10 }}>
        {INSTALL_KINDS.map(({ kind: k, label, Icon }) => (
          <button
            key={k}
            data-on={kind === k}
            onClick={() => {
              setKind(k);
              setLocation('');
              setError(null);
            }}
            disabled={busy}
          >
            <Icon size={13} /> {label}
          </button>
        ))}
      </div>

      <div className="form-field" style={{ marginTop: 12 }}>
        <label>
          {kind === 'folder' ? 'Pasta da skill' : kind === 'git' ? 'URL do repositório' : 'Pacote npm (nome[@versão])'}
        </label>
        {kind === 'folder' ? (
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              type="text"
              value={location}
              placeholder="~/skills/minha-skill"
              onChange={(e) => setLocation(e.target.value)}
              disabled={busy}
              style={{ flex: 1 }}
            />
            <button className="btn subtle" onClick={() => void pickFolder()} disabled={busy}>
              <FolderInput size={14} /> Escolher…
            </button>
          </div>
        ) : (
          <input
            type="text"
            value={location}
            placeholder={kind === 'git' ? 'https://github.com/org/skill.git' : '@scope/skill ou skill@1.2.3'}
            onChange={(e) => setLocation(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void install();
            }}
            disabled={busy}
          />
        )}
      </div>

      <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 8 }}>{active.hint}</p>

      {error && (
        <div className="install-error">
          <ShieldAlert size={14} style={{ flexShrink: 0, marginTop: 1 }} /> {error}
        </div>
      )}

      {scanWarning && <ManifestScanWarning scan={scanWarning} />}

      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 12 }}>
        {scanWarning ? (
          <button className="btn" onClick={onClose}>
            Entendi
          </button>
        ) : (
          <>
            <button className="btn ghost" onClick={onClose} disabled={busy}>
              Cancelar
            </button>
            <button className="btn" onClick={() => void install()} disabled={busy || !location.trim()}>
              {busy ? <RefreshCw size={15} className="spin" /> : <Download size={15} />}
              {busy ? 'Instalando…' : 'Instalar'}
            </button>
          </>
        )}
      </div>
    </div>
  );
}

/* ── Atividade ───────────────────────────────────────────────────────────── */
export function ActivityPanel(): JSX.Element {
  const { audit } = useApp();
  // F13 Fase 3 — trilha filtrável: applets geram eventos com kind "applet_*".
  const [scope, setScope] = useState<'todos' | 'applets'>('todos');
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const filtered = audit.filter((e) => {
    if (scope === 'applets' && !e.kind.startsWith('applet')) return false;
    if (q && !`${e.kind} ${e.summary}`.toLowerCase().includes(q)) return false;
    return true;
  });
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Atividade e auditoria local" desc="Eventos de segurança e permissões. No MVP o conteúdo técnico pode ficar em claro; com redação ativa, payloads sensíveis não são capturados." />
        <div style={{ display: 'flex', gap: 8, marginBottom: 10, alignItems: 'center' }}>
          <button className="btn ghost sm" data-on={scope === 'todos'} onClick={() => setScope('todos')}>
            Tudo
          </button>
          <button
            className="btn ghost sm"
            data-on={scope === 'applets'}
            title="Só eventos gerados por applets (abertura, escrita, inferência, negativas)"
            onClick={() => setScope('applets')}
          >
            Applets
          </button>
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filtrar por texto (ex.: nome do applet, arquivo…)"
            style={{ flex: 1, maxWidth: 360 }}
          />
        </div>
        <div className="card">
          <div className="timeline">
            {filtered.length === 0 && (
              <p style={{ color: 'var(--faint)', fontSize: 12.5 }}>Nenhum evento para este filtro.</p>
            )}
            {filtered.map((e) => (
              <div className="tl-item" key={e.event_id} data-sev={e.severity}>
                <span className="tl-dot" />
                <div className="tl-body">
                  <b>{e.summary}</b>
                  <div className="tl-kind">{e.kind}</div>
                </div>
                <span className="tl-time">{relativeTime(e.timestamp)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── Configurações ───────────────────────────────────────────────────────── */
export function SettingsPanel(): JSX.Element {
  const { status, theme, setTheme, showAgentSteps, setShowAgentSteps, suggestHandoff, setSuggestHandoff } = useApp();
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Configurações" desc="Servidor, credenciais, privacidade, sandbox, atualizações e runtime Pi/Node." />

        <div className="stack">
          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Servidor PLEIADES
            </h3>
            <ServerConfigForm
              serverUrl={status?.server.url ?? null}
              nodeTokenConfigured={status?.server.node_token_configured ?? false}
              adminTokenConfigured={status?.server.admin_token_configured ?? false}
            />
            <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 10 }}>
              Configurado pela UI (sem terminal). Segredos vão para o cofre do SO; Node Token só registra e
              envia heartbeat.
            </p>
          </div>

          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Runtime local · LM Studio
            </h3>
            <LmStudioConfigForm />
            <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 10 }}>
              Por padrão o LM Studio serve em http://127.0.0.1:1234 sem autenticação. Se o servidor exigir
              token de API, informe-o aqui — ele é gravado como segredo e nunca exibido de volta.
            </p>
          </div>

          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Runtime Pi embutido
            </h3>
            <PiRuntimeUpdateSection />
          </div>

          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Instruções globais (AGENTS.md)
            </h3>
            <GlobalInstructionsForm />
          </div>

          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Provedores de IA — chaves de API
            </h3>
            <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 8 }}>
              Habilita modelos por assinatura/chave de API no Pi embarcado. Guardadas apenas no auth.json
              isolado do Pi (~/.pleiades/pi-home/agent), com permissão 600 — nunca exibidas de volta nem
              versionadas.
            </p>
            <LoginOAuthRow />
            <ProviderKeysSection />
          </div>

          <div className="card">
            <SetRow title="Tema" desc="Claro ou escuro nativo.">
              <span className="seg">
                <button data-on={theme === 'light'} onClick={() => setTheme('light')}>
                  Claro
                </button>
                <button data-on={theme === 'dark'} onClick={() => setTheme('dark')}>
                  Escuro
                </button>
              </span>
            </SetRow>
            <SetRow title="Passos de execução do agente" desc="Mostra os callouts de cada comando executado pelo agente. Útil para depuração; pedidos de permissão e diffs continuam visíveis mesmo quando oculto.">
              <span className="seg">
                <button data-on={showAgentSteps} onClick={() => setShowAgentSteps(true)}>
                  Mostrar
                </button>
                <button data-on={!showAgentSteps} onClick={() => setShowAgentSteps(false)}>
                  Ocultar
                </button>
              </span>
            </SetRow>
            <SetRow title="Sugestão de resumo de transição" desc="Quando a conversa passa de 90% do contexto do modelo, sugere resumir e continuar em nova conversa. O comando manual no cabeçalho da conversa permanece disponível.">
              <span className="seg">
                <button data-on={suggestHandoff} onClick={() => setSuggestHandoff(true)}>
                  Sugerir
                </button>
                <button data-on={!suggestHandoff} onClick={() => setSuggestHandoff(false)}>
                  Não sugerir
                </button>
              </span>
            </SetRow>
            <SetRow title="Armazenamento de sessões" desc="MVP: conteúdo em claro por padrão para depuração. Redação/REDACTED e criptografia são opcionais por projeto/thread.">
              <span className="seg">
                <button data-on>Claro</button>
                <button>Redigido</button>
                <button>Criptografado</button>
              </span>
            </SetRow>
            <SetRow title="Perfil de sandbox" desc="Por padrão o agente só acessa o workspace; comandos não herdam segredos do ambiente.">
              <span className="tag">
                <ShieldCheck size={12} /> Workspace isolado
              </span>
            </SetRow>
            <PromptInjectionRow />
            <SetRow title="Atualizações automáticas" desc="Controláveis pela TI; configurações e sessões sobrevivem a atualizações.">
              <span className="toggle" data-on />
            </SetRow>
            <SetRow title="Runtime do harness" desc="Pi como subprocesso Node isolado via RPC JSONL. Sem Pi, o app degrada para chat básico.">
              <span className="tag mono">pi · rpc-jsonl</span>
            </SetRow>
            <PiTimeoutRow />
          </div>

          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Análise de dados
            </h3>
            <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 8 }}>
              Limites das ferramentas de análise (DuckDB) — `descrever_esquema`, `executar_sql`,
              `amostrar_linhas`, `gerar_grafico`.
            </p>
            <AnalysisLimitsRows />
          </div>

          <DangerZoneCard />
        </div>
      </div>
    </div>
  );
}

/* ── Zona de perigo ──────────────────────────────────────────────────────── */
const CONFIRM_DELETE_PROJECTS = 'quero realmente remover todos os projetos';
const CONFIRM_DELETE_LOOSE_SESSIONS = 'quero realmente remover todas as conversas avulsas';

function DangerZoneCard(): JSX.Element {
  const { projects, sessions, deleteProject, deleteSession } = useApp();
  const looseSessions = sessions.filter((s) => !s.project_id);

  return (
    <div className="card" style={{ borderColor: 'var(--danger, #c0392b)' }}>
      <h3 className="eyebrow" style={{ marginBottom: 4, color: 'var(--danger, #c0392b)', display: 'flex', alignItems: 'center', gap: 6 }}>
        <ShieldAlert size={14} /> Perigo
      </h3>
      <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 12 }}>
        Ações destrutivas e irreversíveis para limpar esta instalação. Para executar, digite o texto de
        confirmação exatamente como mostrado.
      </p>
      <DangerAction
        title="Remover todos os projetos"
        desc={`Exclui os ${projects.length} projeto(s) e todas as suas conversas. Conversas avulsas são preservadas.`}
        confirmPhrase={CONFIRM_DELETE_PROJECTS}
        count={projects.length}
        onExecute={async () => {
          for (const p of projects) await deleteProject(p.project_id);
        }}
      />
      <DangerAction
        title="Remover todas as conversas avulsas"
        desc={`Exclui as ${looseSessions.length} conversa(s) sem projeto. Projetos e suas conversas são preservados.`}
        confirmPhrase={CONFIRM_DELETE_LOOSE_SESSIONS}
        count={looseSessions.length}
        onExecute={async () => {
          for (const s of looseSessions) await deleteSession(s.session_id);
        }}
      />
    </div>
  );
}

function DangerAction({
  title,
  desc,
  confirmPhrase,
  count,
  onExecute,
}: {
  title: string;
  desc: string;
  confirmPhrase: string;
  count: number;
  onExecute: () => Promise<void>;
}): JSX.Element {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const confirmed = typed.trim() === confirmPhrase;

  const run = async (): Promise<void> => {
    if (!confirmed || busy) return;
    setBusy(true);
    try {
      await onExecute();
      setDone(true);
      setOpen(false);
      setTyped('');
      setTimeout(() => setDone(false), 3000);
    } finally {
      setBusy(false);
    }
  };

  return (
    <SetRow title={title} desc={desc}>
      {open ? (
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          <input
            type="text"
            placeholder={confirmPhrase}
            value={typed}
            disabled={busy}
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void run();
              if (e.key === 'Escape') {
                setOpen(false);
                setTyped('');
              }
            }}
            style={{ width: 320 }}
            autoFocus
          />
          <button className="btn ghost" disabled={busy} onClick={() => { setOpen(false); setTyped(''); }}>
            Cancelar
          </button>
          <button className="btn danger" disabled={!confirmed || busy} onClick={() => void run()}>
            {busy ? <RefreshCw size={15} className="spin" /> : <Trash2 size={15} />}
            {busy ? 'Removendo…' : 'Remover'}
          </button>
        </span>
      ) : done ? (
        <span className="tag">
          <CircleCheck size={12} /> Removido
        </span>
      ) : (
        <button className="btn danger" disabled={count === 0} onClick={() => setOpen(true)}>
          <Trash2 size={15} /> {title}
        </button>
      )}
    </SetRow>
  );
}

/** Editable Pi turn timeout. Persists to ~/.pleiades/settings.json via the backend. */
const PI_TIMEOUT_MIN = 30;
const PI_TIMEOUT_MAX = 3600;
function PiTimeoutRow(): JSX.Element {
  const [seconds, setSeconds] = useState<number | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getSettings()
      .then((s) => {
        if (alive) setSeconds(s.piTimeoutSeconds);
      });
    return () => {
      alive = false;
    };
  }, []);

  const commit = (value: number): void => {
    const clamped = Math.min(PI_TIMEOUT_MAX, Math.max(PI_TIMEOUT_MIN, Math.round(value)));
    setSeconds(clamped);
    void getClient()
      .saveSettings({ piTimeoutSeconds: clamped })
      .then((s) => {
        setSeconds(s.piTimeoutSeconds);
        setSaved(true);
        setTimeout(() => setSaved(false), 1500);
      });
  };

  return (
    <SetRow
      title="Timeout do Pi (por turno)"
      desc={`Tempo máximo de espera por resposta do Pi antes de abortar. Aumente em CPUs/GPUs lentas. ${PI_TIMEOUT_MIN}–${PI_TIMEOUT_MAX}s. (Variável PLEIADES_PI_TIMEOUT_MS sobrepõe.)`}
    >
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
        <input
          type="number"
          min={PI_TIMEOUT_MIN}
          max={PI_TIMEOUT_MAX}
          step={30}
          value={seconds ?? ''}
          disabled={seconds === null}
          onChange={(e) => setSeconds(Number(e.target.value))}
          onBlur={(e) => commit(Number(e.target.value))}
          onKeyDown={(e) => {
            if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
          }}
          style={{ width: 88, textAlign: 'right' }}
        />
        <span style={{ color: 'var(--faint)', fontSize: 12 }}>{saved ? 'salvo ✓' : 'segundos'}</span>
      </span>
    </SetRow>
  );
}

/**
 * F8 — modo global da checagem contra prompt injection. Segmented control com as duas
 * opções principais + "Desligado" (o piso de segurança de projetos sigilosos permanece).
 */
type PromptInjectionModeValue = 'off' | 'warn' | 'block_high';
function PromptInjectionRow(): JSX.Element {
  const [mode, setMode] = useState<PromptInjectionModeValue | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getSettings()
      .then((s) => {
        if (alive) setMode(s.promptInjectionMode);
      })
      .catch(() => {
        if (alive) setError(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  const commit = (value: PromptInjectionModeValue): void => {
    setMode(value);
    setError(false);
    void getClient()
      .saveSettings({ promptInjectionMode: value })
      .then((s) => {
        setMode(s.promptInjectionMode);
        setSaved(true);
        setTimeout(() => setSaved(false), 1500);
      })
      .catch(() => setError(true));
  };

  return (
    <SetRow
      title="Prompt injection"
      desc="Verifica arquivos, bases de conhecimento e resultados de ferramentas antes de enviar ao modelo. Projetos local_strict continuam protegidos mesmo se desligado."
    >
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
        <span className="seg">
          <button data-on={mode === 'warn'} disabled={mode === null} onClick={() => commit('warn')}>
            Avisar
          </button>
          <button data-on={mode === 'block_high'} disabled={mode === null} onClick={() => commit('block_high')}>
            Bloquear alto risco
          </button>
          <button data-on={mode === 'off'} disabled={mode === null} onClick={() => commit('off')}>
            Desligado
          </button>
        </span>
        <span style={{ color: 'var(--faint)', fontSize: 12 }}>
          {error ? 'erro ao salvar' : saved ? 'salvo ✓' : mode === null ? 'carregando…' : 'obrigatório em conteúdo sigiloso'}
        </span>
      </span>
    </SetRow>
  );
}

type AnalysisLimitField = 'analysisRowLimit' | 'analysisSampleLimit' | 'analysisTimeoutSeconds';

/** F4 Fase 3 — limites configuráveis da análise de dados. Persistem em ~/.pleiades/settings.json. */
function AnalysisLimitsRows(): JSX.Element {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [savedField, setSavedField] = useState<AnalysisLimitField | null>(null);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getSettings()
      .then((s) => {
        if (alive) setSettings(s);
      });
    return () => {
      alive = false;
    };
  }, []);

  const commit = (field: AnalysisLimitField, value: number): void => {
    void getClient()
      .saveSettings({ [field]: value })
      .then((s) => {
        setSettings(s);
        setSavedField(field);
        setTimeout(() => setSavedField((f) => (f === field ? null : f)), 1500);
      });
  };

  return (
    <>
      <AnalysisNumberRow
        title="Linhas no artefato (tabela/gráfico)"
        desc="Teto de linhas que aparecem na tabela/gráfico da conversa por consulta. 100–100.000."
        min={100}
        max={100_000}
        step={500}
        value={settings?.analysisRowLimit ?? null}
        saved={savedField === 'analysisRowLimit'}
        onCommit={(v) => commit('analysisRowLimit', v)}
      />
      <AnalysisNumberRow
        title="Amostra enviada ao modelo"
        desc="Linhas incluídas no texto que volta ao modelo — mantém o contexto compacto. 10–2.000."
        min={10}
        max={2_000}
        step={10}
        value={settings?.analysisSampleLimit ?? null}
        saved={savedField === 'analysisSampleLimit'}
        onCommit={(v) => commit('analysisSampleLimit', v)}
      />
      <AnalysisNumberRow
        title="Timeout de consulta SQL"
        desc="Segundos antes de cancelar uma consulta somente-leitura. 5–300s."
        unit="segundos"
        min={5}
        max={300}
        step={5}
        value={settings?.analysisTimeoutSeconds ?? null}
        saved={savedField === 'analysisTimeoutSeconds'}
        onCommit={(v) => commit('analysisTimeoutSeconds', v)}
      />
    </>
  );
}

function AnalysisNumberRow({
  title,
  desc,
  unit = 'linhas',
  min,
  max,
  step,
  value,
  saved,
  onCommit,
}: {
  title: string;
  desc: string;
  unit?: string;
  min: number;
  max: number;
  step: number;
  value: number | null;
  saved: boolean;
  onCommit: (value: number) => void;
}): JSX.Element {
  const [local, setLocal] = useState<number | null>(value);
  useEffect(() => setLocal(value), [value]);

  const clamp = (v: number): number => Math.min(max, Math.max(min, Math.round(v)));

  return (
    <SetRow title={title} desc={desc}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
        <input
          type="number"
          min={min}
          max={max}
          step={step}
          value={local ?? ''}
          disabled={local === null}
          onChange={(e) => setLocal(Number(e.target.value))}
          onBlur={(e) => onCommit(clamp(Number(e.target.value)))}
          onKeyDown={(e) => {
            if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
          }}
          style={{ width: 88, textAlign: 'right' }}
        />
        <span style={{ color: 'var(--faint)', fontSize: 12 }}>{saved ? 'salvo ✓' : unit}</span>
      </span>
    </SetRow>
  );
}

/**
 * Launches the embedded terminal that runs Pi's interactive OAuth `/login` (subscriptions like
 * GitHub Copilot / Anthropic). Only meaningful in the Electron shell (needs the PTY bridge).
 */
function LoginOAuthRow(): JSX.Element | null {
  const [open, setOpen] = useState(false);
  if (!isElectron) return null;
  return (
    <SetRow
      title="Login por assinatura (OAuth)"
      desc="Abre um terminal embarcado com o Pi para o fluxo /login (ex.: GitHub Copilot, assinatura Anthropic). O token fica isolado no Pi embarcado."
    >
      <button onClick={() => setOpen(true)}>
        <Terminal size={15} /> Abrir terminal de login
      </button>
      {open && <LoginTerminal onClose={() => setOpen(false)} />}
    </SetRow>
  );
}

/**
 * Global instructions (AGENTS.md-style), prepended to every prompt regardless of project.
 * Loaded once on mount and saved on demand — unlike the tokens above, this is plain text read
 * back from disk, not a secret.
 */
function GlobalInstructionsForm(): JSX.Element {
  const [text, setText] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getGlobalInstructions()
      .then((t) => {
        if (alive) {
          setText(t);
          setLoaded(true);
        }
      });
    return () => {
      alive = false;
    };
  }, []);

  const save = (): void => {
    if (busy) return;
    setBusy(true);
    void getClient()
      .saveGlobalInstructions(text)
      .then(() => {
        setSaved(true);
        setTimeout(() => setSaved(false), 1500);
      })
      .finally(() => setBusy(false));
  };

  return (
    <>
      <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 8 }}>
        Adicionadas ao início de toda conversa (com projeto ou avulsa). Mantenha ao mínimo necessário — texto
        demais aqui consome contexto e atenção do modelo em toda mensagem.
      </p>
      <textarea
        rows={6}
        style={{ width: '100%', fontFamily: 'var(--font-mono, monospace)', fontSize: 12.5 }}
        value={text}
        disabled={!loaded || busy}
        placeholder="ex.: responda sempre em português; nunca exponha dados de clientes em texto claro…"
        onChange={(e) => setText(e.target.value)}
      />
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
        <button className="btn" disabled={!loaded || busy} onClick={save}>
          Salvar
        </button>
        {saved && <span style={{ color: 'var(--faint)', fontSize: 12 }}>salvo ✓</span>}
      </div>
    </>
  );
}

/**
 * URL + Node Token + Admin Token editor for the PLEIADES Server connection. Both tokens are
 * write-only (never read back), so each field starts empty. The placeholder only claims "leave
 * blank to keep the current one" when a token is actually already saved (`*TokenConfigured`) —
 * otherwise it says so explicitly, so a first-time setup can't be mistaken for an already-saved
 * token (this caused a real connection failure: the user believed a Node Token was on file when
 * the field had in fact never been filled in).
 */
function ServerConfigForm({
  serverUrl,
  nodeTokenConfigured,
  adminTokenConfigured,
}: {
  serverUrl: string | null;
  nodeTokenConfigured: boolean;
  adminTokenConfigured: boolean;
}): JSX.Element {
  const { refreshStatus } = useApp();
  const [url, setUrl] = useState(serverUrl ?? '');
  const [token, setToken] = useState('');
  const [adminToken, setAdminToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(null);

  useEffect(() => {
    setUrl(serverUrl ?? '');
  }, [serverUrl]);

  const save = (): void => {
    if (busy || !url.trim()) return;
    setBusy(true);
    setError(null);
    void getClient()
      .saveServerConfig(url.trim(), token, adminToken)
      .then(async () => {
        setToken('');
        setAdminToken('');
        setSaved(true);
        setTimeout(() => setSaved(false), 1500);
        await refreshStatus();
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  };

  const test = (): void => {
    if (testing || !url.trim()) return;
    setTesting(true);
    setTestResult(null);
    void getClient()
      .testServerConnection(url.trim())
      .then(setTestResult)
      .catch((err: Error) => setTestResult({ ok: false, detail: err.message }))
      .finally(() => setTesting(false));
  };

  return (
    <>
      <div className="form-field">
        <label>PLEIADES_API_URL</label>
        <input
          type="text"
          value={url}
          disabled={busy}
          onChange={(e) => {
            setUrl(e.target.value);
            setTestResult(null);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save();
          }}
        />
      </div>
      <div className="form-field" style={{ marginTop: 12 }}>
        <label>Node Token</label>
        <input
          type="password"
          placeholder={nodeTokenConfigured ? '•••• (deixe em branco para manter)' : 'obrigatório — ainda não configurado'}
          value={token}
          autoComplete="off"
          disabled={busy}
          onChange={(e) => setToken(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save();
          }}
        />
      </div>
      <div className="form-field" style={{ marginTop: 12 }}>
        <label>Admin Token</label>
        <input
          type="password"
          placeholder={
            adminTokenConfigured
              ? '•••• (deixe em branco para manter) — usado em GET /models'
              : 'usado em GET /models — ainda não configurado'
          }
          value={adminToken}
          autoComplete="off"
          disabled={busy}
          onChange={(e) => setAdminToken(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save();
          }}
        />
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
        <button className="btn" disabled={busy || !url.trim()} onClick={save}>
          Salvar
        </button>
        <button className="btn ghost" disabled={testing || !url.trim()} onClick={test}>
          {testing ? 'Testando…' : 'Testar'}
        </button>
        {error ? (
          <span style={{ color: 'var(--red-ink)', fontSize: 12 }}>{error}</span>
        ) : saved ? (
          <span style={{ color: 'var(--faint)', fontSize: 12 }}>salvo ✓</span>
        ) : testResult ? (
          <span style={{ color: testResult.ok ? 'var(--green-ink)' : 'var(--red-ink)', fontSize: 12 }}>
            {testResult.ok ? `conectado · ${testResult.detail}` : `falhou · ${testResult.detail}`}
          </span>
        ) : null}
      </div>
    </>
  );
}

/**
 * URL + token opcional do LM Studio. O token é write-only (nunca lido de volta): campo vazio
 * mantém o token atual (enviamos `null`); para removê-lo, use o botão "Remover token".
 */
function LmStudioConfigForm(): JSX.Element {
  const { refreshStatus } = useApp();
  const [url, setUrl] = useState('');
  const [token, setToken] = useState('');
  const [tokenConfigured, setTokenConfigured] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(null);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getSettings()
      .then((s) => {
        if (!alive) return;
        setUrl(s.lmStudioUrl);
        setTokenConfigured(s.lmStudioTokenConfigured);
        setLoaded(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  const apply = (apiKey: string | null): void => {
    if (busy || !url.trim()) return;
    setBusy(true);
    setError(null);
    void getClient()
      .saveLmStudioConfig(url.trim(), apiKey)
      .then(async (s) => {
        setToken('');
        setTokenConfigured(s.lmStudioTokenConfigured);
        setSaved(true);
        setTimeout(() => setSaved(false), 1500);
        await refreshStatus();
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  };

  const save = (): void => apply(token.trim() ? token.trim() : null);

  // Testa com o token digitado (ainda não salvo); campo vazio → o token já salvo no backend.
  const test = (): void => {
    if (testing || !url.trim()) return;
    setTesting(true);
    setTestResult(null);
    void getClient()
      .testLmStudioConnection(url.trim(), token.trim() ? token.trim() : null)
      .then(setTestResult)
      .catch((err: Error) => setTestResult({ ok: false, detail: err.message }))
      .finally(() => setTesting(false));
  };

  return (
    <>
      <div className="form-field">
        <label>URL do servidor</label>
        <input
          type="text"
          value={url}
          disabled={!loaded || busy}
          placeholder="http://127.0.0.1:1234"
          onChange={(e) => {
            setUrl(e.target.value);
            setTestResult(null);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save();
          }}
        />
      </div>
      <div className="form-field" style={{ marginTop: 12 }}>
        <label>Token de API (opcional)</label>
        <input
          type="password"
          placeholder={tokenConfigured ? '•••• (deixe em branco para manter)' : 'sem token — servidor sem autenticação'}
          value={token}
          autoComplete="off"
          disabled={!loaded || busy}
          onChange={(e) => setToken(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save();
          }}
        />
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
        <button className="btn" disabled={!loaded || busy || !url.trim()} onClick={save}>
          Salvar
        </button>
        <button className="btn ghost" disabled={!loaded || testing || !url.trim()} onClick={test}>
          {testing ? 'Testando…' : 'Testar'}
        </button>
        {tokenConfigured && (
          <button className="btn ghost" disabled={!loaded || busy} onClick={() => apply('')}>
            Remover token
          </button>
        )}
        {error ? (
          <span style={{ color: 'var(--red-ink)', fontSize: 12 }}>{error}</span>
        ) : saved ? (
          <span style={{ color: 'var(--faint)', fontSize: 12 }}>salvo ✓</span>
        ) : testResult ? (
          <span style={{ color: testResult.ok ? 'var(--green-ink)' : 'var(--red-ink)', fontSize: 12 }}>
            {testResult.ok ? `conectado · ${testResult.detail}` : `falhou · ${testResult.detail}`}
          </span>
        ) : null}
      </div>
    </>
  );
}

/**
 * Atualização do runtime Pi embutido. O catálogo de modelos (inclusive das assinaturas,
 * ex.: ChatGPT) é fixo por versão do pacote do Pi — atualizar aqui instala uma versão nova
 * em ~/.pleiades/pi-runtime sem reempacotar o app, com rollback para a anterior/embutida.
 */
function PiRuntimeUpdateSection(): JSX.Element {
  const { refreshModels } = useApp();
  const [info, setInfo] = useState<PiRuntimeUpdateInfo | null>(null);
  const [phase, setPhase] = useState<'idle' | 'checking' | 'updating' | 'reverting'>('idle');
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const check = async (): Promise<void> => {
    setPhase('checking');
    setError(null);
    setDone(null);
    try {
      setInfo(await getClient().checkPiUpdate());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPhase('idle');
    }
  };

  useEffect(() => {
    void check();
  }, []);

  const apply = async (): Promise<void> => {
    if (!info?.latestVersion) return;
    setPhase('updating');
    setError(null);
    setDone(null);
    try {
      const next = await getClient().applyPiUpdate(info.latestVersion);
      setInfo(next);
      setDone(`Pi v${next.activeVersion} ativo — inventário de modelos atualizado.`);
      void refreshModels();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPhase('idle');
    }
  };

  const revert = async (): Promise<void> => {
    setPhase('reverting');
    setError(null);
    setDone(null);
    try {
      const next = await getClient().revertPiUpdate();
      setInfo(next);
      setDone(
        next.activeSource === 'managed'
          ? `Revertido para o Pi v${next.activeVersion}.`
          : 'Revertido para o Pi embutido no app.',
      );
      void refreshModels();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPhase('idle');
    }
  };

  const busy = phase !== 'idle';
  const updateAvailable = !!info?.latestVersion && info.latestVersion !== info.activeVersion;
  const sourceLabel =
    info?.activeSource === 'managed' ? 'atualização instalada' : info?.activeSource === 'embedded' ? 'embutido no app' : 'pi do sistema';
  return (
    <>
      <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 8 }}>
        O catálogo de modelos (inclusive de assinaturas, ex.: ChatGPT) é fixo em cada versão do Pi.
        Atualizar aqui instala a versão nova em ~/.pleiades/pi-runtime, sem reinstalar o app; dá para
        reverter se algo quebrar. Sessões e credenciais não são afetadas.
      </p>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span className="tag mono">
          {info?.activeVersion ? `v${info.activeVersion}` : '—'} · {sourceLabel}
        </span>
        {info?.latestVersion && (
          <span style={{ color: 'var(--faint)', fontSize: 12 }}>
            {updateAvailable ? `disponível: v${info.latestVersion}` : 'atualizado ✓'}
          </span>
        )}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
        <button className="btn ghost" disabled={busy} onClick={() => void check()}>
          <RefreshCw size={15} className={phase === 'checking' ? 'spin' : ''} /> Verificar
        </button>
        {updateAvailable && (
          <button className="btn" disabled={busy} onClick={() => void apply()}>
            <Download size={15} /> {phase === 'updating' ? 'Instalando… (pode levar minutos)' : `Atualizar para v${info?.latestVersion}`}
          </button>
        )}
        {info?.activeSource === 'managed' && (
          <button className="btn ghost" disabled={busy} onClick={() => void revert()}>
            {phase === 'reverting'
              ? 'Revertendo…'
              : `Reverter para ${info.previousVersion ? `v${info.previousVersion}` : 'o Pi embutido'}`}
          </button>
        )}
        {error ? (
          <span style={{ color: 'var(--red-ink)', fontSize: 12 }}>{error}</span>
        ) : done ? (
          <span style={{ color: 'var(--green-ink)', fontSize: 12 }}>{done}</span>
        ) : info?.checkError ? (
          <span style={{ color: 'var(--faint)', fontSize: 12 }}>{info.checkError}</span>
        ) : null}
      </div>
    </>
  );
}

/**
 * Multi-provider API-key editor. Keys are write-only: the backend stores them in the isolated
 * Pi auth.json (~/.pleiades/pi-home/agent/auth.json) and only ever reports whether each provider
 * is configured — we never read secrets back into the renderer.
 */
function ProviderKeysSection(): JSX.Element {
  const [configured, setConfigured] = useState<Record<string, boolean> | null>(null);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getSettings()
      .then((s) => {
        if (alive) setConfigured(s.providerKeysConfigured ?? {});
      });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <>
      {PROVIDER_KEY_OPTIONS.map((p) => (
        <ProviderKeyRow
          key={p.id}
          providerId={p.id}
          label={p.label}
          configured={configured === null ? null : !!configured[p.id]}
          onChange={(next) => setConfigured((c) => ({ ...(c ?? {}), ...next.providerKeysConfigured }))}
        />
      ))}
    </>
  );
}

function ProviderKeyRow({
  providerId,
  label,
  configured,
  onChange,
}: {
  providerId: string;
  label: string;
  configured: boolean | null;
  onChange: (settings: AppSettings) => void;
}): JSX.Element {
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  const apply = (key: string | null): void => {
    setBusy(true);
    void getClient()
      .setProviderKey(providerId, key)
      .then((s) => {
        onChange(s);
        setDraft('');
        setSaved(true);
        setTimeout(() => setSaved(false), 1500);
      })
      .finally(() => setBusy(false));
  };

  const status = configured === null ? 'carregando…' : configured ? 'configurada ✓' : 'não configurada';

  return (
    <SetRow title={label} desc={`Provider id do Pi: ${providerId}`}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
        <input
          type="password"
          placeholder={configured ? '•••• (substituir)' : 'chave de API…'}
          value={draft}
          autoComplete="off"
          disabled={configured === null || busy}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && draft.trim()) apply(draft);
          }}
          style={{ width: 220 }}
        />
        <button disabled={!draft.trim() || busy} onClick={() => apply(draft)}>
          Salvar
        </button>
        {configured ? (
          <button disabled={busy} onClick={() => apply(null)}>
            Remover
          </button>
        ) : null}
        <span style={{ color: 'var(--faint)', fontSize: 12 }}>{saved ? 'salvo ✓' : status}</span>
      </span>
    </SetRow>
  );
}

function SetRow({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }): JSX.Element {
  return (
    <div className="set-row">
      <div className="sr-info">
        <b>{title}</b>
        <p>{desc}</p>
      </div>
      <div>{children}</div>
    </div>
  );
}
