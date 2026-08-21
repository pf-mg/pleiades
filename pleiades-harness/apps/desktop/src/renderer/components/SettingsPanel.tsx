import { useEffect, useRef, useState } from 'react';
import {
  Bot,
  CircleCheck,
  CircleHelp,
  Cpu,
  Download,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Terminal,
  Trash2,
} from 'lucide-react';
import {
  type AppSettings,
  type PiRuntimeUpdateInfo,
  PROVIDER_KEY_OPTIONS,
  type ResourceUpdateEntry,
  type ResourceUpdateStatus,
  type ResourceUpdatesReport,
} from '@pleiades/contracts';
import { getClient, isElectron } from '../client';
import { useApp } from '../store';
import { LoginTerminal } from './LoginTerminal';
import { PanelHead } from './Panels';
import { ProvidersSection } from './ProvidersSection';

/**
 * Configurações. A tela é longa por natureza (servidor, credenciais, privacidade, sandbox,
 * atualizações, runtime), então em vez de um scroll único de ~6 telas ela é dividida em seções
 * navegáveis por uma coluna fixa à esquerda — cada seção cabe em pouco mais de uma tela.
 *
 * O agrupamento é por FREQUÊNCIA e por pergunta do usuário, não pela ordem em que as features
 * foram implementadas: o que se mexe todo dia (aparência) vem primeiro; o que se configura uma
 * vez na instalação (servidor, runtime) fica por último, junto da zona de perigo.
 */
type SettingsSection = 'preferencias' | 'modelos' | 'agente' | 'privacidade' | 'atualizacoes' | 'sistema';

/**
 * `desc` alimenta o subtítulo do cabeçalho, que troca a cada seção. Mantenha cada um em uma única
 * linha (~60 caracteres): um subtítulo de duas linhas empurra a coluna inteira para baixo e o
 * conteúdo dança na tela a cada troca de seção.
 */
const SECTIONS: {
  id: SettingsSection;
  label: string;
  desc: string;
  Icon: typeof SlidersHorizontal;
}[] = [
  {
    id: 'preferencias',
    label: 'Preferências',
    desc: 'Aparência e comportamento da interface nesta máquina.',
    Icon: SlidersHorizontal,
  },
  {
    id: 'modelos',
    label: 'Modelos e chaves',
    desc: 'De onde vêm os modelos: servidores próprios e chaves de API.',
    Icon: Cpu,
  },
  {
    id: 'agente',
    label: 'Agente e dados',
    desc: 'Instruções globais e limites das ferramentas de análise.',
    Icon: Bot,
  },
  {
    id: 'privacidade',
    label: 'Privacidade',
    desc: 'Prompt injection, sandbox e armazenamento das sessões.',
    Icon: ShieldCheck,
  },
  {
    id: 'atualizacoes',
    label: 'Atualizações',
    desc: 'O que está em dia, o que não está e o que não é atualizável.',
    Icon: RefreshCw,
  },
  {
    id: 'sistema',
    label: 'Sistema',
    desc: 'Conexão com o servidor, ambiente e ações destrutivas.',
    Icon: Server,
  },
];

export function SettingsPanel(): JSX.Element {
  const [section, setSection] = useState<SettingsSection>('preferencias');
  const activeDesc = SECTIONS.find((s) => s.id === section)?.desc ?? '';

  return (
    <div className="panel-view">
      <div className="pv-inner">
        <PanelHead title="Configurações" desc={activeDesc} />

        <div className="set-layout">
          <nav className="set-nav" aria-label="Seções de configuração">
            {SECTIONS.map(({ id, label, Icon }) => (
              <button
                key={id}
                className="set-nav-btn"
                data-active={section === id}
                aria-current={section === id ? 'page' : undefined}
                onClick={() => setSection(id)}
              >
                <Icon size={15} strokeWidth={1.9} /> {label}
              </button>
            ))}
          </nav>

          <div className="stack">
            {section === 'preferencias' && <PreferencesSection />}
            {section === 'modelos' && <ModelsSection />}
            {section === 'agente' && <AgentSection />}
            {section === 'privacidade' && <PrivacySection />}
            {section === 'atualizacoes' && <UpdatesSection />}
            {section === 'sistema' && <SystemSection />}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── Preferências ────────────────────────────────────────────────────────── */
function PreferencesSection(): JSX.Element {
  const { theme, setTheme, density, setDensity, showAgentSteps, setShowAgentSteps, suggestHandoff, setSuggestHandoff } = useApp();
  return (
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
      <SetRow
        title="Densidade"
        desc="Quanto respiro a interface usa."
        help="Compacta encurta a escala de espaçamento inteira; não muda o layout nem esconde nada."
      >
        <span className="seg">
          <button data-on={density === 'comfortable'} onClick={() => setDensity('comfortable')}>
            Confortável
          </button>
          <button data-on={density === 'compact'} onClick={() => setDensity('compact')}>
            Compacta
          </button>
        </span>
      </SetRow>
      <SetRow
        title="Passos de execução do agente"
        desc="Mostra os callouts de cada comando executado pelo agente."
        help="Útil para depuração. Pedidos de permissão e diffs continuam visíveis mesmo quando os passos estão ocultos."
      >
        <span className="seg">
          <button data-on={showAgentSteps} onClick={() => setShowAgentSteps(true)}>
            Mostrar
          </button>
          <button data-on={!showAgentSteps} onClick={() => setShowAgentSteps(false)}>
            Ocultar
          </button>
        </span>
      </SetRow>
      <SetRow
        title="Sugestão de resumo de transição"
        desc="Ao passar de 90% do contexto do modelo, sugere resumir e continuar em nova conversa."
        help="O comando manual no cabeçalho da conversa permanece disponível mesmo com a sugestão desligada."
      >
        <span className="seg">
          <button data-on={suggestHandoff} onClick={() => setSuggestHandoff(true)}>
            Sugerir
          </button>
          <button data-on={!suggestHandoff} onClick={() => setSuggestHandoff(false)}>
            Não sugerir
          </button>
        </span>
      </SetRow>
    </div>
  );
}

/* ── Modelos e chaves ────────────────────────────────────────────────────── */
function ModelsSection(): JSX.Element {
  return (
    <>
      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          Servidores próprios (API compatível com OpenAI)
        </h3>
        <ProvidersSection />
        <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 12 }}>
          vLLM, llama.cpp ou LM Studio rodando nesta máquina, na rede institucional ou numa VPS sua. O
          nível de sigilo que você declara define em que projetos o servidor pode ser usado — um projeto
          de sigilo máximo só aceita destinos que não saem desta máquina. Tokens vão para o cofre cifrado
          e nunca são exibidos de volta.
        </p>
      </div>

      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          Chaves de provedores comerciais
        </h3>
        <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 8 }}>
          Habilita modelos por assinatura ou chave de API no Pi embarcado. Guardadas apenas no auth.json
          isolado do Pi (~/.pleiades/pi-home/agent), com permissão 600 — nunca exibidas de volta nem
          versionadas.
        </p>
        <LoginOAuthRow />
        <ProviderKeysSection />
      </div>
    </>
  );
}

/* ── Agente e dados ──────────────────────────────────────────────────────── */
function AgentSection(): JSX.Element {
  return (
    <>
      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          Instruções globais (AGENTS.md)
        </h3>
        <GlobalInstructionsForm />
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

      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          Tempo limite
        </h3>
        <PiTimeoutRow />
      </div>
    </>
  );
}

/* ── Privacidade ─────────────────────────────────────────────────────────── */
function PrivacySection(): JSX.Element {
  return (
    <div className="card">
      <PromptInjectionRow />
      <SetRow
        title="Perfil de sandbox"
        desc="O agente só acessa o workspace do projeto."
        help="Comandos executados pelo agente não herdam segredos do ambiente desta máquina."
      >
        <span className="tag">
          <ShieldCheck size={12} /> Workspace isolado
        </span>
      </SetRow>
      <SetRow
        title="Armazenamento de sessões"
        desc="Nesta versão o conteúdo das conversas é gravado em claro, para depuração."
        help="Redação (REDACTED) e criptografia por projeto ou thread estão previstas, mas ainda não implementadas — por isso não há opção a escolher aqui."
      >
        <span className="tag">Em claro</span>
      </SetRow>
    </div>
  );
}

/* ── Sistema ─────────────────────────────────────────────────────────────── */
function SystemSection(): JSX.Element {
  const { status } = useApp();
  return (
    <>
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

      {/* Estas duas linhas eram `set-row`s com um toggle e uma tag que nada configuravam.
          Como estado do ambiente elas informam o mesmo em um terço do espaço. */}
      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          Ambiente
        </h3>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <span className="tag mono">pi · rpc-jsonl</span>
        </div>
        {/* A tag "Atualizações automáticas" que ficava aqui afirmava uma capacidade que não
            existe: nada se atualiza sozinho. Quem atualiza é a seção Atualizações, a pedido. */}
        <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 10 }}>
          Informativo, não configurável aqui. O Pi roda como subprocesso Node isolado via RPC JSONL —
          sem ele o app degrada para chat básico. Atualizar o runtime Pi e as skills é feito na seção
          <b> Atualizações</b>, sempre a pedido — nada se atualiza sozinho.
        </p>
      </div>

      <DangerZoneCard />
    </>
  );
}

/* ── Zona de perigo ──────────────────────────────────────────────────────── */
const CONFIRM_DELETE_PROJECTS = 'quero realmente remover todos os projetos';
const CONFIRM_DELETE_LOOSE_SESSIONS = 'quero realmente remover todas as conversas avulsas';

function DangerZoneCard(): JSX.Element {
  const { projects, sessions, deleteProject, deleteSession } = useApp();
  const looseSessions = sessions.filter((s) => !s.project_id);

  return (
    <div className="card" style={{ borderColor: 'var(--danger)' }}>
      <h3 className="eyebrow" style={{ marginBottom: 4, color: 'var(--danger)', display: 'flex', alignItems: 'center', gap: 6 }}>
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
      desc={`Tempo máximo de espera por resposta do Pi antes de abortar. ${PI_TIMEOUT_MIN}–${PI_TIMEOUT_MAX}s.`}
      help="Aumente em CPUs ou GPUs lentas. A variável de ambiente PLEIADES_PI_TIMEOUT_MS sobrepõe este valor."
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
      desc="Verifica arquivos, bases de conhecimento e resultados de ferramentas antes de enviar ao modelo."
      help="Projetos local_strict continuam protegidos mesmo com a checagem desligada — o piso de segurança do sigilo não depende desta opção."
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
      desc="Abre um terminal embarcado com o Pi para o fluxo /login."
      help="Ex.: GitHub Copilot ou assinatura Anthropic. O token fica isolado no Pi embarcado."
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
          <span style={{ color: 'var(--danger-ink)', fontSize: 12 }}>{error}</span>
        ) : saved ? (
          <span style={{ color: 'var(--faint)', fontSize: 12 }}>salvo ✓</span>
        ) : testResult ? (
          <span style={{ color: testResult.ok ? 'var(--accent-ink)' : 'var(--danger-ink)', fontSize: 12 }}>
            {testResult.ok ? `conectado · ${testResult.detail}` : `falhou · ${testResult.detail}`}
          </span>
        ) : null}
      </div>
    </>
  );
}

/* ── Atualizações (F18) ──────────────────────────────────────────────────── */

const UPDATE_STATUS_LABEL: Record<ResourceUpdateStatus, string> = {
  update_available: 'atualização disponível',
  up_to_date: 'em dia',
  pinned: 'origem fixada',
  no_source: 'sem origem',
  check_failed: 'não verificada',
};

/** Só o que realmente falhou usa cor de alerta: `pinned` e `no_source` são estados normais. */
const UPDATE_STATUS_STYLE: Record<ResourceUpdateStatus, React.CSSProperties> = {
  update_available: { color: 'var(--accent-ink)' },
  up_to_date: {},
  pinned: {},
  no_source: {},
  check_failed: { color: 'var(--danger-ink)' },
};

type ApplyOutcome = { tone: 'ok' | 'warn' | 'error'; text: string };

const OUTCOME_COLOR: Record<ApplyOutcome['tone'], string> = {
  ok: 'var(--accent-ink)',
  warn: 'var(--danger-ink)',
  error: 'var(--danger-ink)',
};

/**
 * F18 — o único lugar que responde "estou atualizado?".
 *
 * Três decisões que explicam o formato desta tela:
 * — **nada verifica sozinho.** Verificar é rede (registro npm, `git ls-remote` por skill), e
 *   abrir Configurações não deve disparar N requisições. O botão é explícito e o `checked_at`
 *   fica visível para o usuário saber a idade do que está lendo;
 * — **skill sem origem não abre formulário aqui.** A linha manda para Skills & Ferramentas,
 *   onde o formulário de origem já existe. Duplicá-lo seria duas implementações divergindo;
 * — **o lote é sequencial e o Pi vai por último.** Trocar o runtime invalida o Pi resolvido e
 *   repovoa o inventário de modelos; no meio da fila isso pegaria as skills seguintes.
 */
function UpdatesSection(): JSX.Element {
  const { refreshModels, updateSkill, setView } = useApp();
  const [report, setReport] = useState<ResourceUpdatesReport | null>(null);
  const [piInfo, setPiInfo] = useState<PiRuntimeUpdateInfo | null>(null);
  const [phase, setPhase] = useState<'idle' | 'checking' | 'applying' | 'reverting'>('idle');
  const [error, setError] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, ApplyOutcome>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const cancelled = useRef(false);

  const check = async (): Promise<void> => {
    setPhase('checking');
    setError(null);
    setOutcomes({});
    try {
      // Duas consultas em vez de uma: `activeSource`/`previousVersion` — de que o botão
      // Reverter depende — só existem no PiRuntimeUpdateInfo. É um GET a mais por clique,
      // preferível a enfiar campos específicos do Pi num contrato genérico de linha.
      const [next, pi] = await Promise.all([
        getClient().checkResourceUpdates(),
        getClient().checkPiUpdate(),
      ]);
      setReport(next);
      setPiInfo(pi);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPhase('idle');
    }
  };

  /** Marca a linha como em dia sem re-verificar tudo (seria outra rodada de rede). */
  const markUpToDate = (id: string, installedVersion?: string): void => {
    setReport((r) =>
      r
        ? {
            ...r,
            entries: r.entries.map((e) =>
              e.id === id
                ? {
                    ...e,
                    status: 'up_to_date',
                    installed_version: installedVersion ?? e.installed_version,
                    available_version: null,
                    detail: undefined,
                  }
                : e,
            ),
          }
        : r,
    );
  };

  const applySkill = async (e: ResourceUpdateEntry): Promise<ApplyOutcome> => {
    try {
      const result = await updateSkill(e.id);
      if (!result.ok) return { tone: 'error', text: result.error ?? 'Falha ao atualizar.' };
      const to = result.pkg?.version ?? e.installed_version;
      markUpToDate(e.id, to);
      const risk = result.scan?.risk;
      if (risk === 'medium' || risk === 'high') {
        return {
          tone: 'warn',
          text: `Atualizada para ${to}, mas o conteúdo novo levantou suspeita de prompt injection (risco ${risk}). Revise em Skills & Ferramentas.`,
        };
      }
      return result.changed
        ? { tone: 'ok', text: `Atualizada: ${result.previous_version ?? e.installed_version} → ${to}.` }
        : { tone: 'ok', text: `Já estava atualizada (${to}); nada mudou.` };
    } catch (err) {
      return { tone: 'error', text: (err as Error).message };
    }
  };

  const applyPi = async (e: ResourceUpdateEntry): Promise<ApplyOutcome> => {
    try {
      const next = await getClient().applyPiUpdate(e.available_version);
      setPiInfo(next);
      markUpToDate(e.id, next.activeVersion ?? e.installed_version);
      void refreshModels();
      return { tone: 'ok', text: `Runtime Pi v${next.activeVersion} ativo — inventário de modelos atualizado.` };
    } catch (err) {
      return { tone: 'error', text: (err as Error).message };
    }
  };

  const applyOne = async (e: ResourceUpdateEntry): Promise<ApplyOutcome> => {
    setBusyId(e.id);
    try {
      const outcome = e.kind === 'pi_runtime' ? await applyPi(e) : await applySkill(e);
      setOutcomes((prev) => ({ ...prev, [e.id]: outcome }));
      return outcome;
    } finally {
      setBusyId(null);
    }
  };

  const confirmSkillReplacement = (count: number): boolean =>
    window.confirm(
      `Atualizar ${count} recurso(s) reinstalando cada um da origem registrada.\n\n` +
        'As pastas instaladas serão substituídas — edições feitas nelas se perdem. O estado ' +
        '(habilitada/desabilitada) e os vínculos com personas e conversas são mantidos.',
    );

  const applyAll = async (): Promise<void> => {
    const targets = (report?.entries ?? []).filter((e) => e.status === 'update_available');
    if (targets.length === 0) return;
    if (!confirmSkillReplacement(targets.length)) return;

    // Skills primeiro, Pi por último — ver o cabeçalho desta seção.
    const ordered = [
      ...targets.filter((e) => e.kind === 'skill'),
      ...targets.filter((e) => e.kind === 'pi_runtime'),
    ];
    cancelled.current = false;
    setPhase('applying');
    setError(null);
    try {
      for (const e of ordered) {
        // Cancelar age ENTRE itens: a troca de pasta do update é atômica e interrompê-la
        // no meio deixaria a instalação num estado que ninguém pediu.
        if (cancelled.current) break;
        await applyOne(e);
      }
    } finally {
      setPhase('idle');
    }
  };

  const revertPi = async (): Promise<void> => {
    setPhase('reverting');
    setError(null);
    try {
      const next = await getClient().revertPiUpdate();
      setPiInfo(next);
      markUpToDate('pi', next.activeVersion ?? undefined);
      setOutcomes((prev) => ({
        ...prev,
        pi: {
          tone: 'ok',
          text:
            next.activeSource === 'managed'
              ? `Revertido para o Pi v${next.activeVersion}.`
              : 'Revertido para o Pi embutido no app.',
        },
      }));
      void refreshModels();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPhase('idle');
    }
  };

  const busy = phase !== 'idle';
  const entries = report?.entries ?? [];
  const pending = entries.filter((e) => e.status === 'update_available').length;
  const piSourceLabel =
    piInfo?.activeSource === 'managed'
      ? 'atualização instalada'
      : piInfo?.activeSource === 'embedded'
        ? 'embutido no app'
        : piInfo?.activeSource === 'system'
          ? 'pi do sistema'
          : null;

  return (
    <>
      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          Recursos verificáveis
        </h3>
        <p style={{ color: 'var(--faint)', fontSize: 12, marginBottom: 12 }}>
          Verificar consulta o registro npm e os repositórios de origem das skills — só metadados,
          nunca o conteúdo dos pacotes. Nada é verificado em segundo plano: a checagem acontece
          quando você pede.
        </p>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
          <button className="btn ghost" disabled={busy} onClick={() => void check()}>
            <RefreshCw size={15} className={phase === 'checking' ? 'spin' : ''} /> Verificar tudo
          </button>
          {pending > 0 && (
            <button className="btn" disabled={busy} onClick={() => void applyAll()}>
              <Download size={15} /> {phase === 'applying' ? 'Atualizando…' : `Atualizar todas (${pending})`}
            </button>
          )}
          {phase === 'applying' && (
            <button className="btn ghost" onClick={() => (cancelled.current = true)}>
              Cancelar após o item atual
            </button>
          )}
          {report && (
            <span style={{ color: 'var(--faint)', fontSize: 12 }}>
              verificado em {new Date(report.checked_at).toLocaleString('pt-BR')}
            </span>
          )}
          {error && <span style={{ color: 'var(--danger-ink)', fontSize: 12 }}>{error}</span>}
        </div>

        {!report && phase !== 'checking' && (
          <p style={{ color: 'var(--faint)', fontSize: 12 }}>
            Nenhuma verificação nesta sessão ainda.
          </p>
        )}

        {entries.map((e) => {
          const outcome = outcomes[e.id];
          const isPi = e.kind === 'pi_runtime';
          const versions =
            e.status === 'update_available' && e.available_version
              ? `${e.installed_version} → ${e.available_version}`
              : e.installed_version;
          return (
            <div className="set-row" key={e.id}>
              <div className="sr-info">
                <b>{e.name}</b>
                <p>
                  <span className="mono">{versions}</span>
                  {isPi && piSourceLabel ? ` · ${piSourceLabel}` : ''}
                  {e.source ? ` · ${e.source.kind}` : ''}
                  {e.detail ? ` — ${e.detail}` : ''}
                </p>
                {outcome && (
                  <p style={{ color: OUTCOME_COLOR[outcome.tone] }}>{outcome.text}</p>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span className="tag" style={UPDATE_STATUS_STYLE[e.status]}>
                  {UPDATE_STATUS_LABEL[e.status]}
                </span>
                {e.status === 'update_available' && (
                  <button
                    className="btn ghost"
                    disabled={busy || busyId === e.id}
                    onClick={() => {
                      if (!confirmSkillReplacement(1)) return;
                      void applyOne(e);
                    }}
                  >
                    {busyId === e.id ? (
                      <RefreshCw size={15} className="spin" />
                    ) : (
                      <Download size={15} />
                    )}
                    {busyId === e.id ? 'Atualizando…' : 'Atualizar'}
                  </button>
                )}
                {e.status === 'no_source' && (
                  <button className="btn ghost" disabled={busy} onClick={() => setView('skills')}>
                    Abrir em Skills
                  </button>
                )}
                {isPi && piInfo?.activeSource === 'managed' && (
                  <button className="btn ghost" disabled={busy} onClick={() => void revertPi()}>
                    {phase === 'reverting'
                      ? 'Revertendo…'
                      : `Reverter para ${piInfo.previousVersion ? `v${piInfo.previousVersion}` : 'o Pi embutido'}`}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="card">
        <h3 className="eyebrow" style={{ marginBottom: 8 }}>
          O que não é atualizado aqui
        </h3>
        <SetRow
          title="Ferramentas"
          desc="Não têm caminho de atualização: para trocar a versão, remova e instale de novo."
          help="Remover uma ferramenta apaga também os valores de configuração e os segredos guardados no cofre — uma ferramenta configurada (como o send_email) precisa ser configurada outra vez depois de reinstalada. Atualização preservando configuração está prevista para uma fase seguinte."
        >
          <span className="tag">
            <ShieldAlert size={12} /> Remover e reinstalar perde a configuração
          </span>
        </SetRow>
        <SetRow
          title="Pacotes de recursos"
          desc="São arquivos de transporte, sem origem remota — não há versão nova a consultar."
          help="Para receber uma versão nova de um kit, importe o pacote novo em Skills & Ferramentas → Pacotes; a tela de conflito decide item a item o que substituir."
        >
          <span className="tag">Importar o pacote novo</span>
        </SetRow>
        <SetRow
          title="O aplicativo PLEIADES"
          desc="Ainda não há canal de distribuição; a atualização é feita por quem instalou o app."
          help="Quando houver distribuição, a verificação do app passa a aparecer na lista acima, junto dos demais recursos."
        >
          <span className="tag mono">v{__APP_VERSION__}</span>
        </SetRow>
      </div>
    </>
  );
}

/**
 * Multi-provider API-key editor. Keys are write-only: the backend stores them in the isolated
 * Pi auth.json (~/.pleiades/pi-home/agent/auth.json) and only ever reports whether each provider
 * is configured — we never read secrets back into the renderer.
 *
 * Só os provedores JÁ configurados viram linha. Os demais (a maioria — são 12 no catálogo) ficam
 * atrás de um seletor: renderizar as 12 linhas de uma vez custava ~970px de tela para campos que
 * quase sempre continuam vazios.
 */
function ProviderKeysSection(): JSX.Element {
  const [configured, setConfigured] = useState<Record<string, boolean> | null>(null);
  const [adding, setAdding] = useState<string | null>(null);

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

  const onChange = (next: AppSettings): void =>
    setConfigured((c) => ({ ...(c ?? {}), ...next.providerKeysConfigured }));

  if (configured === null) {
    return <p style={{ color: 'var(--faint)', fontSize: 12, margin: '8px 0 0' }}>carregando…</p>;
  }

  const active = PROVIDER_KEY_OPTIONS.filter((p) => configured[p.id]);
  const available = PROVIDER_KEY_OPTIONS.filter((p) => !configured[p.id] && p.id !== adding);
  const addingOption = adding ? PROVIDER_KEY_OPTIONS.find((p) => p.id === adding) : null;

  return (
    <>
      {active.map((p) => (
        <ProviderKeyRow key={p.id} providerId={p.id} label={p.label} configured onChange={onChange} />
      ))}

      {addingOption && (
        <ProviderKeyRow
          key={addingOption.id}
          providerId={addingOption.id}
          label={addingOption.label}
          configured={false}
          autoFocus
          onCancel={() => setAdding(null)}
          onChange={(s) => {
            onChange(s);
            setAdding(null);
          }}
        />
      )}

      {!addingOption && available.length > 0 && (
        <SetRow
          title="Adicionar chave"
          desc={
            active.length === 0
              ? 'Nenhuma chave configurada. Escolha um provedor para informar a chave de API.'
              : 'Escolha um provedor para informar a chave de API.'
          }
        >
          <select
            value=""
            onChange={(e) => {
              if (e.target.value) setAdding(e.target.value);
            }}
            style={{ minWidth: 220 }}
          >
            <option value="">{`Escolher provedor… (${available.length})`}</option>
            {available.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </SetRow>
      )}
    </>
  );
}

function ProviderKeyRow({
  providerId,
  label,
  configured,
  autoFocus,
  onChange,
  onCancel,
}: {
  providerId: string;
  label: string;
  configured: boolean;
  autoFocus?: boolean;
  onChange: (settings: AppSettings) => void;
  onCancel?: () => void;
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

  return (
    <SetRow title={label} desc={`Provider id do Pi: ${providerId}`}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
        <input
          type="password"
          placeholder={configured ? '•••• (substituir)' : 'chave de API…'}
          value={draft}
          autoComplete="off"
          autoFocus={autoFocus}
          disabled={busy}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && draft.trim()) apply(draft);
            if (e.key === 'Escape' && onCancel) onCancel();
          }}
          style={{ width: 220 }}
        />
        <button disabled={!draft.trim() || busy} onClick={() => apply(draft)}>
          Salvar
        </button>
        {configured && (
          <button disabled={busy} onClick={() => apply(null)}>
            Remover
          </button>
        )}
        {onCancel && (
          <button className="btn ghost" disabled={busy} onClick={onCancel}>
            Cancelar
          </button>
        )}
        <span style={{ color: 'var(--faint)', fontSize: 12 }}>
          {saved ? 'salvo ✓' : configured ? 'configurada ✓' : 'não configurada'}
        </span>
      </span>
    </SetRow>
  );
}

/**
 * Linha de configuração. `desc` é a frase curta que fica sempre visível; `help` é o detalhe que
 * antes ocupava a terceira e a quarta linha de cada descrição e agora fica atrás do ícone de
 * ajuda — o texto continua acessível, sem empilhar parágrafos ao longo da tela.
 */
function SetRow({
  title,
  desc,
  help,
  children,
}: {
  title: string;
  desc: string;
  help?: string;
  children: React.ReactNode;
}): JSX.Element {
  return (
    <div className="set-row">
      <div className="sr-info">
        <b>{title}</b>
        <p>
          {desc}
          {help && (
            <button
              type="button"
              className="sr-help"
              data-tip={help}
              data-tip-wrap
              data-tip-align="left"
              aria-label={`Detalhes sobre ${title}`}
            >
              <CircleHelp size={13} />
            </button>
          )}
        </p>
      </div>
      <div>{children}</div>
    </div>
  );
}
