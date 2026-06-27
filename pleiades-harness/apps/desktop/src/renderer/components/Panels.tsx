import { useEffect, useState } from 'react';
import {
  Boxes,
  CircleCheck,
  CircleSlash,
  Cpu,
  KeyRound,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { ModelEndpoint, ServiceStatus, SystemStatus } from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp } from '../store';
import { relativeTime } from '../util';
import { PathPill, StatusDot } from './common';

function PanelHead({ title, desc }: { title: string; desc: string }): JSX.Element {
  return (
    <div className="pv-head">
      <span className="eyebrow">PLEIADES Harness</span>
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
  const local = models.filter((m) => m.provider === 'local');
  const governed = models.filter((m) => m.provider !== 'local');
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
          <h3 className="eyebrow" style={{ marginTop: 8 }}>
            Locais · Ollama
          </h3>
          <div className="gov-list">
            {local.map((m) => (
              <GovItem key={m.model_id} m={m} />
            ))}
          </div>

          <h3 className="eyebrow" style={{ marginTop: 18 }}>
            Distribuídos e remotos
          </h3>
          <div className="gov-list">
            {governed.map((m) => (
              <GovItem key={m.model_id} m={m} />
            ))}
          </div>
        </div>
      </div>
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
  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);
  if (!status) return <div className="panel-view" />;
  const items: { key: keyof SystemStatus; label: string; Icon: typeof Server; detail: string; state: ServiceStatus; recovery?: string }[] = [
    { key: 'node', label: 'Nodo PLEIADES', Icon: Cpu, detail: status.node.detail, state: status.node.state },
    { key: 'server', label: 'PLEIADES Server', Icon: Server, detail: status.server.detail, state: status.server.state, recovery: 'Tentar reconectar' },
    { key: 'openshift_ai', label: 'Red Hat OpenShift AI', Icon: Server, detail: status.openshift_ai.detail, state: status.openshift_ai.state, recovery: 'Ver endpoint' },
    { key: 'ollama', label: 'Runtime local · Ollama', Icon: Cpu, detail: status.ollama.detail, state: status.ollama.state, recovery: 'Ver diagnóstico' },
    { key: 'pi', label: 'Harness Pi (RPC JSONL)', Icon: Cpu, detail: status.pi.detail, state: status.pi.state, recovery: 'Reiniciar harness' },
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
                {it.recovery && it.state !== 'active' && (
                  <button className="btn ghost sm">{it.recovery}</button>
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

/* ── Skills ──────────────────────────────────────────────────────────────── */
export function SkillsPanel(): JSX.Element {
  const { skills } = useApp();
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <div className="row-between">
          <PanelHead title="Skills, workflows e ferramentas" desc="Pacotes instalados globalmente, selecionáveis por projeto e por thread. Descobertos em ~/.agents/skills (modelo de skills em Markdown do Pi) e ~/.pleiades/skills." />
          <button className="btn ghost">Instalar pacote…</button>
        </div>
        <div className="stack">
          {skills.map((sk) => (
            <div className="card raise row-between" key={sk.skill_package_id}>
              <div style={{ minWidth: 0 }}>
                <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
                  <b style={{ fontSize: 14 }}>{sk.name}</b>
                  <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                    {sk.version}
                  </span>
                  <span className="tag">{sk.kind}</span>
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
              <span className="toggle" data-on={sk.enabled} />
            </div>
          ))}
          <p style={{ color: 'var(--faint)', fontSize: 12, display: 'flex', gap: 6 }}>
            <ShieldCheck size={14} style={{ flexShrink: 0 }} /> No piloto a origem não é restrita além de avisos,
            metadados e permission gates. Distribuição central pelo PLEIADES Server é pós-MVP.
          </p>
        </div>
      </div>
    </div>
  );
}

/* ── Atividade ───────────────────────────────────────────────────────────── */
export function ActivityPanel(): JSX.Element {
  const { audit } = useApp();
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Atividade e auditoria local" desc="Eventos de segurança e permissões. No MVP o conteúdo técnico pode ficar em claro; com redação ativa, payloads sensíveis não são capturados." />
        <div className="card">
          <div className="timeline">
            {audit.map((e) => (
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
  const { status, theme, setTheme } = useApp();
  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Configurações" desc="Servidor, credenciais, privacidade, sandbox, atualizações e runtime Pi/Node." />

        <div className="stack">
          <div className="card">
            <h3 className="eyebrow" style={{ marginBottom: 8 }}>
              Servidor PLEIADES
            </h3>
            <div className="form-field">
              <label>PLEIADES_API_URL</label>
              <input type="text" defaultValue={status?.server.url ?? ''} />
            </div>
            <div className="form-field" style={{ marginTop: 12 }}>
              <label>Node Token</label>
              <input type="text" defaultValue="••••••••••••••••" />
            </div>
            <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 10 }}>
              Configurado pela UI (sem terminal). Segredos vão para o cofre do SO; Node Token só registra e
              envia heartbeat.
            </p>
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
            <SetRow title="Atualizações automáticas" desc="Controláveis pela TI; configurações e sessões sobrevivem a atualizações.">
              <span className="toggle" data-on />
            </SetRow>
            <SetRow title="Runtime do harness" desc="Pi como subprocesso Node isolado via RPC JSONL. Sem Pi, o app degrada para chat básico.">
              <span className="tag mono">pi · rpc-jsonl</span>
            </SetRow>
            <PiTimeoutRow />
          </div>
        </div>
      </div>
    </div>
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
