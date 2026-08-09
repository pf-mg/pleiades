import { useEffect, useState } from 'react';
import {
  Activity,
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
  Layers,
  Package,
  Plus,
  Puzzle,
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
import { CopyToWorkspaceButton, WorkspacesTab, WORKSPACES_TAB_DESC } from './Workspaces';
import { ProvidersSection } from './ProvidersSection';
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
import { useApp, type SkillsTab } from '../store';
import { LoginTerminal } from './LoginTerminal';
import { ZONE_LABEL, relativeTime } from '../util';
import { APP_EYEBROW } from '@shared/brand';
import { PathPill, StatusDot } from './common';

export function PanelHead({ title, desc }: { title: string; desc: string }): JSX.Element {
  return (
    <div className="pv-head">
      <span className="eyebrow">{APP_EYEBROW}</span>
      <h2>{title}</h2>
      <p>{desc}</p>
    </div>
  );
}

/* ── Nodo (Serviços · Modelos · Atividade) ───────────────────────────────── */
/**
 * Os três painéis desta tela são a mesma coisa vista em tempos diferentes — o presente
 * (o que está no ar), o possível (o que dá para usar) e o passado (o que aconteceu) desta
 * máquina. Todos são só leitura: o que se configura vive em Configurações. Por isso são
 * abas de uma tela só, e não três ícones no rail.
 *
 * O `desc` troca a cada aba e alimenta o subtítulo do cabeçalho; mantenha cada um em uma
 * linha (~65 caracteres), senão o conteúdo dança na tela a cada troca de aba.
 */
type NodeTab = 'servicos' | 'modelos' | 'atividade';

const NODE_TABS: { id: NodeTab; label: string; desc: string; Icon: typeof Server }[] = [
  {
    id: 'servicos',
    label: 'Serviços',
    desc: 'Diagnóstico sem terminal — servidor, runtime local e harness Pi.',
    Icon: Server,
  },
  {
    id: 'modelos',
    label: 'Modelos',
    desc: 'Inventário do que está disponível e sob que governança.',
    Icon: Boxes,
  },
  {
    id: 'atividade',
    label: 'Atividade',
    desc: 'Trilha local de eventos de segurança e permissões.',
    Icon: Activity,
  },
];

export function NodePanel(): JSX.Element {
  const [tab, setTab] = useState<NodeTab>('servicos');
  const active = NODE_TABS.find((t) => t.id === tab)!;

  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Nodo" desc={active.desc} />

        <div className="seg" style={{ marginBottom: 12, width: 'fit-content' }}>
          {NODE_TABS.map(({ id, label, Icon }) => (
            <button key={id} data-on={tab === id} onClick={() => setTab(id)}>
              <Icon size={13} /> {label}
            </button>
          ))}
        </div>

        {tab === 'servicos' && <ServicesTab />}
        {tab === 'modelos' && <ModelsTab />}
        {tab === 'atividade' && <ActivityTab />}
      </div>
    </div>
  );
}

/* ── Modelos ─────────────────────────────────────────────────────────────── */
function ModelsTab(): JSX.Element {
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
      items: models.filter((m) => m.provider === 'pleiades_server'),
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
    <>
      <div className="row-between" style={{ gap: 8, flexWrap: 'wrap', marginBottom: 4 }}>
        <span style={{ color: 'var(--faint)', fontSize: 12, maxWidth: '64ch' }}>
          Dual whitelist: um modelo só é usado/compartilhado quando permitido localmente e aprovado
          centralmente. O inventário do Ollama é dinâmico.
        </span>
        <button className="btn ghost" onClick={() => void refresh()} disabled={busy}>
          <RefreshCw size={15} className={busy ? 'spin' : ''} /> Atualizar inventário
        </button>
      </div>

      <div className="stack">
        {groups.map((g, i) => (
          <ModelGroup key={g.title} title={g.title} items={g.items} first={i === 0} />
        ))}
      </div>
    </>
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

/* ── Serviços ────────────────────────────────────────────────────────────── */
const STATE_TEXT: Record<ServiceStatus, string> = {
  active: 'Ativo',
  degraded: 'Degradado',
  registering: 'Registrando',
  disconnected: 'Desconectado',
  unavailable: 'Indisponível',
  unconfigured: 'Não configurado',
  blocked: 'Bloqueado',
};

function ServicesTab(): JSX.Element {
  const { status, refreshStatus } = useApp();
  const [reconnecting, setReconnecting] = useState(false);
  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);
  if (!status) {
    return <p style={{ color: 'var(--faint)', fontSize: 12.5 }}>Consultando o estado dos serviços…</p>;
  }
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
  const items: { key: string; label: string; Icon: typeof Server; detail: string; state: ServiceStatus; recovery?: string; onRecover?: () => void }[] = [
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
    { key: 'ollama', label: 'Runtime local · Ollama', Icon: Cpu, detail: status.ollama.detail, state: status.ollama.state },
    // F16 — uma linha por provedor OpenAI-compat configurado, no lugar do antigo item fixo
    // do LM Studio (que agora é apenas mais um provedor da lista).
    ...(status.providers ?? []).map((prov) => ({
      key: `provider:${prov.provider_id}`,
      label: `${prov.label} · ${ZONE_LABEL[prov.trust_zone]}`,
      Icon: Cpu,
      detail: prov.detail,
      state: prov.state,
    })),
    { key: 'pi', label: 'Harness Pi (RPC JSONL)', Icon: Cpu, detail: status.pi.detail, state: status.pi.state },
  ];
  return (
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
  );
}

/* ── Skills & Ferramentas ────────────────────────────────────────────────── */

/**
 * "Pacote" nesta tela significa só uma coisa: o pacote de recursos do F9. Instalar uma skill
 * é "instalar skill"; por isso a transferência de pacotes ganhou aba própria em vez de botões
 * no cabeçalho, onde era lida como ação da lista visível.
 *
 * `workspaces` (F19 §9.4) entra aqui, e não em Configurações, porque é o mesmo assunto das
 * outras abas: onde as capacidades da instalação moram. A aba corrente vive no store — o
 * seletor da Sidebar precisa abrir esta tela já nela.
 */
const SKILLS_TAB_DESC: Record<SkillsTab, string> = {
  skills:
    'Skills e workflows do Pi embarcado, isolados em ~/.pleiades/pi-home/agent/skills — independentes das skills globais da máquina. Selecionáveis por projeto e por thread.',
  ferramentas:
    'Ferramentas com manifesto tool.json (function calling gerenciado pelo harness), isoladas em ~/.pleiades/pi-home/agent/tools. Quem executa é o harness, com permissões, logs e validações.',
  pacotes:
    'Um pacote de recursos leva um conjunto coerente — assistente, prompts, skills, ferramentas e as wikis do ambiente — de uma máquina para outra em um único arquivo. Nada aqui altera as skills e ferramentas já instaladas até você concluir uma importação.',
  workspaces: WORKSPACES_TAB_DESC,
};

export function SkillsPanel(): JSX.Element {
  const { skills, tools, refreshSkills, refreshTools, skillsTab: tab, setSkillsTab: setTab } = useApp();
  const [installing, setInstalling] = useState(false);
  const [importing, setImporting] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [bundleExport, setBundleExport] = useState(false);
  const [bundleImport, setBundleImport] = useState(false);

  const switchTab = (next: SkillsTab): void => {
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
          <PanelHead title="Skills & Ferramentas" desc={SKILLS_TAB_DESC[tab]} />
          {tab !== 'pacotes' && tab !== 'workspaces' && !installing && !importing && (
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
                <Plus size={15} /> {tab === 'skills' ? 'Instalar skill…' : 'Instalar ferramenta…'}
              </button>
            </div>
          )}
        </div>

        {bundleExport && <ExportBundleModal onClose={() => setBundleExport(false)} />}
        {bundleImport && <ImportBundleModal onClose={() => setBundleImport(false)} />}

        <div className="seg" style={{ margin: '2px 0 12px', width: 'fit-content' }}>
          <button data-on={tab === 'skills'} onClick={() => switchTab('skills')}>
            <Puzzle size={13} /> Skills
          </button>
          <button data-on={tab === 'ferramentas'} onClick={() => switchTab('ferramentas')}>
            <Wrench size={13} /> Ferramentas
          </button>
          <button data-on={tab === 'pacotes'} onClick={() => switchTab('pacotes')}>
            <Package size={13} /> Pacotes
          </button>
          <button data-on={tab === 'workspaces'} onClick={() => switchTab('workspaces')}>
            <Layers size={13} /> Workspaces
          </button>
        </div>

        {tab === 'workspaces' ? (
          <WorkspacesTab />
        ) : tab === 'pacotes' ? (
          <BundleTab onExport={() => setBundleExport(true)} onImport={() => setBundleImport(true)} />
        ) : tab === 'skills' ? (
          <div className="stack">
            {installing && <InstallPackageForm onClose={() => setInstalling(false)} />}
            {importing && <ImportSkillsForm onClose={() => setImporting(false)} />}
            {skills.map((sk) => (
              <SkillCard key={sk.skill_package_id} sk={sk} />
            ))}
            {skills.length === 0 && !installing && (
              <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
                Nenhuma skill instalada. Use <b>Instalar skill…</b> para adicionar uma skill de uma pasta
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

/**
 * F9 — transferência de pacotes de recursos. Os fluxos em si continuam nos modais de
 * `ResourceBundle`; a aba só os apresenta, com espaço para explicar o que cada um faz.
 */
function BundleTab({ onExport, onImport }: { onExport: () => void; onImport: () => void }): JSX.Element {
  return (
    <div className="stack">
      <div className="card">
        <div className="row-between" style={{ alignItems: 'flex-start' }}>
          <div>
            <h3 className="eyebrow" style={{ margin: '0 0 6px' }}>
              Exportar pacote
            </h3>
            <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13, maxWidth: '60ch' }}>
              Escolha o assistente, os prompts, as skills, as ferramentas e as wikis do ambiente que
              devem viajar juntos e gere um único arquivo. Nada é removido daqui.
            </p>
          </div>
          <button className="btn ghost" onClick={onExport} style={{ flexShrink: 0 }}>
            <Download size={15} /> Exportar pacote…
          </button>
        </div>
      </div>

      <div className="card">
        <div className="row-between" style={{ alignItems: 'flex-start' }}>
          <div>
            <h3 className="eyebrow" style={{ margin: '0 0 6px' }}>
              Importar pacote
            </h3>
            <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13, maxWidth: '60ch' }}>
              Abra um pacote gerado em outra máquina. Você revisa o conteúdo e resolve os conflitos antes
              de confirmar — só então as skills e ferramentas desta máquina mudam.
            </p>
          </div>
          <button className="btn ghost" onClick={onImport} style={{ flexShrink: 0 }}>
            <Upload size={15} /> Importar pacote…
          </button>
        </div>
      </div>

      <p style={{ color: 'var(--faint)', fontSize: 12, display: 'flex', gap: 6 }}>
        <ShieldCheck size={14} style={{ flexShrink: 0 }} /> Um pacote carrega recursos de outra máquina:
        vale a mesma cautela de instalar uma skill de origem desconhecida. Revise o conteúdo na importação.
      </p>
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
        {/* F19 §7.5 — a instalação é por Workspace; copiar evita reinstalar da origem. */}
        <CopyToWorkspaceButton
          packageId={tool.tool_package_id}
          kind="tool"
          name={tool.name}
          version={tool.version}
        />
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
function ManifestScanWarning({
  scan,
  verb = 'Instalado',
}: {
  scan: PromptInjectionScanResult;
  /** "Instalado" na instalação, "Atualizado" na reinstalação por cima. */
  verb?: string;
}): JSX.Element {
  return (
    <div className="install-error" style={{ borderColor: 'var(--amber, #d97706)' }}>
      <ShieldAlert size={14} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>
        {verb}, mas o manifesto tem sinais de <b>prompt injection</b> (risco {scan.risk}).
        O texto de um manifesto chega ao modelo — revise a origem antes de habilitar o recurso.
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
  const { setSkillEnabled, removeSkill, updateSkill } = useApp();
  const [busy, setBusy] = useState(false);
  /** Formulário de origem aberto (skill sem origem gravada). */
  const [asking, setAsking] = useState(false);
  const [status, setStatus] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [scanWarning, setScanWarning] = useState<PromptInjectionScanResult | null>(null);

  const runUpdate = async (source?: SkillInstallSource): Promise<boolean> => {
    setBusy(true);
    setStatus(null);
    setScanWarning(null);
    try {
      const result = await updateSkill(sk.skill_package_id, source);
      if (!result.ok) {
        setStatus({ tone: 'error', text: result.error ?? 'Falha ao atualizar.' });
        return false;
      }
      const to = result.pkg?.version ?? sk.version;
      setStatus({
        tone: 'ok',
        text: result.changed
          ? `Atualizada: ${result.previous_version ?? sk.version} → ${to}.`
          : `Já estava atualizada (${to}); nada mudou.`,
      });
      if (result.scan && (result.scan.risk === 'medium' || result.scan.risk === 'high')) {
        setScanWarning(result.scan);
      }
      return true;
    } catch (err) {
      setStatus({ tone: 'error', text: (err as Error).message });
      return false;
    } finally {
      setBusy(false);
    }
  };

  /**
   * Com origem gravada, um clique + confirmação. Sem ela (toda skill instalada antes da
   * gravação de origem), abre o formulário: o usuário informa de onde vem uma vez e a
   * origem fica registrada para as próximas.
   */
  const update = async (): Promise<void> => {
    if (!sk.source) {
      setStatus(null);
      setScanWarning(null);
      setAsking(true);
      return;
    }
    const origem =
      sk.source.kind === 'folder' ? 'da pasta' : sk.source.kind === 'git' ? 'do repositório' : 'do pacote npm';
    const ok = window.confirm(
      `Atualizar "${sk.name}" (versão ${sk.version}) reinstalando ${origem}:\n\n${sk.source.location}\n\n` +
        'A pasta instalada será substituída — edições feitas nela se perdem. ' +
        `O estado (${sk.enabled ? 'habilitada' : 'desabilitada'}) e os vínculos com assistentes e ` +
        'conversas são mantidos.',
    );
    if (!ok) return;
    await runUpdate();
  };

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
    if (!window.confirm(`Remover a skill "${sk.name}"? A pasta instalada será apagada.`)) return;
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
    <div className="card raise" data-disabled={!sk.enabled}>
      <div className="row-between">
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
            className="icon-btn"
            title={
              sk.source
                ? `Atualizar reinstalando de ${sk.source.location}`
                : 'Atualizar (informe de onde reinstalar — esta skill não tem origem registrada)'
            }
            aria-label={`Atualizar ${sk.name}`}
            onClick={() => void update()}
            disabled={busy}
          >
            <RefreshCw size={15} className={busy ? 'spin' : undefined} />
          </button>
          {/* F19 §7.5 — a instalação é por Workspace; copiar evita reinstalar da origem. */}
          <CopyToWorkspaceButton
            packageId={sk.skill_package_id}
            kind="skill"
            name={sk.name}
            version={sk.version}
          />
          <button
            className="icon-btn danger"
            title="Remover skill"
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

      {asking && (
        <SkillUpdateSourceForm
          skill={sk}
          busy={busy}
          onCancel={() => setAsking(false)}
          onConfirm={async (source) => {
            const ok = await runUpdate(source);
            if (ok) setAsking(false);
          }}
        />
      )}

      {status && (
        <div
          className={status.tone === 'error' ? 'install-error' : undefined}
          style={
            status.tone === 'error'
              ? undefined
              : { marginTop: 10, fontSize: 12.5, color: 'var(--green-ink)' }
          }
        >
          {status.tone === 'error' && <ShieldAlert size={14} style={{ flexShrink: 0, marginTop: 1 }} />}
          {status.text}
        </div>
      )}

      {scanWarning && <ManifestScanWarning scan={scanWarning} verb="Atualizado" />}
    </div>
  );
}

/**
 * Origem para atualizar uma skill que não tem nenhuma registrada — o caso de tudo que foi
 * instalado antes da gravação de origem. Informada uma vez, fica gravada e o próximo
 * clique no ícone atualiza direto.
 */
function SkillUpdateSourceForm({
  skill,
  busy,
  onCancel,
  onConfirm,
}: {
  skill: SkillPackage;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (source: SkillInstallSource) => void | Promise<void>;
}): JSX.Element {
  const [kind, setKind] = useState<SkillInstallSource['kind']>('git');
  const [location, setLocation] = useState('');

  const pickFolder = async (): Promise<void> => {
    const selected = await window.pleiades?.selectDirectory?.();
    if (selected) setLocation(selected);
  };

  const confirm = (): void => {
    if (!location.trim()) return;
    void onConfirm({ kind, location: location.trim() });
  };

  return (
    <div className="install-form" style={{ marginTop: 12, paddingLeft: 11 }}>
      <p style={{ fontSize: 12.5, color: 'var(--muted)', margin: 0 }}>
        Esta skill foi instalada antes do registro de origem, então o harness não sabe de onde ela
        veio. Informe a origem: a pasta <span className="mono">{skill.install_path.split('/').pop()}</span> será
        substituída pelo conteúdo novo (edições locais se perdem) e a origem fica gravada para as
        próximas atualizações.
      </p>

      <div className="seg" style={{ marginTop: 10 }}>
        {INSTALL_KINDS.map(({ kind: k, label, Icon }) => (
          <button
            key={k}
            data-on={kind === k}
            onClick={() => {
              setKind(k);
              setLocation('');
            }}
            disabled={busy}
          >
            <Icon size={13} /> {label}
          </button>
        ))}
      </div>

      <div className="form-field" style={{ marginTop: 10 }}>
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
            placeholder={
              kind === 'git'
                ? 'URL do repo, ou a URL da pasta no GitHub (…/tree/main/skills/x)'
                : '@scope/skill ou skill@1.2.3'
            }
            onChange={(e) => setLocation(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') confirm();
            }}
            disabled={busy}
          />
        )}
      </div>

      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 10 }}>
        <button className="btn ghost" onClick={onCancel} disabled={busy}>
          Cancelar
        </button>
        <button className="btn" onClick={confirm} disabled={busy || !location.trim()}>
          {busy ? <RefreshCw size={15} className="spin" /> : <RefreshCw size={15} />}
          {busy ? 'Atualizando…' : 'Atualizar'}
        </button>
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
  {
    kind: 'git',
    label: 'Repositório Git',
    Icon: GitBranch,
    hint:
      'git clone --depth 1 da URL para o diretório gerenciado. Repositório que hospeda várias skills: ' +
      'cole a URL da pasta no GitHub/GitLab (…/tree/main/skills/x) ou use #subpasta — nos dois casos ' +
      'só aquela pasta é instalada.',
  },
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
      setError('Informe a origem da skill.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await installSkill({ kind, location: location.trim() });
      if (!result.ok) {
        setError(result.error ?? 'Falha ao instalar a skill.');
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
          Instalar skill no Pi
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
            placeholder={
              kind === 'git'
                ? 'URL do repo, ou a URL da pasta no GitHub (…/tree/main/skills/x)'
                : '@scope/skill ou skill@1.2.3'
            }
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
function ActivityTab(): JSX.Element {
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
    <>
      <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 10, maxWidth: '64ch' }}>
        No MVP o conteúdo técnico pode ficar em claro; com redação ativa, payloads sensíveis não são
        capturados.
      </p>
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
    </>
  );
}
