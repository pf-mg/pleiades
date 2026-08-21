/**
 * F16 §8.1 — Configurações → Provedores de modelos.
 *
 * A escolha da zona é o momento pedagógico da feature. Cada opção explica o que significa em
 * termos de **custódia** — quem controla a máquina e até onde o conteúdo viaja — e não em
 * termos de rede, porque é essa a decisão que o usuário está de fato tomando (§2.1).
 *
 * A rede entra como CORROBORAÇÃO (§6.5): mostramos o que o endereço de fato é ao lado da
 * declaração e avisamos na divergência, sem bloquear. A única recusa dura é `machine` fora do
 * loopback — a zona verificável, que sustenta o perfil `local_strict`.
 */
import { useEffect, useState } from 'react';
import { AlertTriangle, Lock, Plus, ShieldCheck, Trash2 } from 'lucide-react';
import {
  TrustZone,
  describeHost,
  zoneCorroborationWarning,
  type ModelRuntime,
  type CertificateInfo,
  type OpenAiProviderInput,
  type OpenAiProviderView,
  type ProviderStatus,
} from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp } from '../store';
import { ZONE_IMPLICATION, ZONE_LABEL } from '../util';

const RUNTIMES: { value: ModelRuntime; label: string }[] = [
  { value: 'vllm', label: 'vLLM' },
  { value: 'llama_cpp', label: 'llama.cpp' },
  { value: 'lm_studio', label: 'LM Studio' },
  { value: 'ollama', label: 'Ollama (API OpenAI-compat)' },
];

function emptyDraft(): OpenAiProviderInput {
  return {
    id: '',
    label: '',
    base_url: '',
    trust_zone: 'institutional',
    enabled: true,
    runtime: 'vllm',
    tls_cert_pem: null,
    tls_fingerprint: null,
  };
}

function toDraft(p: OpenAiProviderView): OpenAiProviderInput {
  return {
    id: p.id,
    label: p.label,
    base_url: p.base_url,
    trust_zone: p.trust_zone,
    enabled: p.enabled,
    runtime: p.runtime,
    tls_cert_pem: null,
    tls_fingerprint: null,
  };
}

export function ProvidersSection(): JSX.Element {
  const { status, refreshStatus, refreshModels } = useApp();
  const [providers, setProviders] = useState<OpenAiProviderView[]>([]);
  const [editing, setEditing] = useState<OpenAiProviderInput | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resuming, setResuming] = useState<{ provider: OpenAiProviderView; cert: CertificateInfo } | null>(null);

  const load = (): void => {
    void getClient()
      .listProviders()
      .then(setProviders)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoaded(true));
  };

  useEffect(load, []);

  const statusOf = (id: string): ProviderStatus | undefined =>
    status?.providers?.find((s) => s.provider_id === id);

  const afterWrite = async (next: OpenAiProviderView[]): Promise<void> => {
    setProviders(next);
    setEditing(null);
    setError(null);
    await Promise.all([refreshStatus(), refreshModels()]);
  };

  const remove = (p: OpenAiProviderView): void => {
    if (!window.confirm(`Remover o provedor "${p.label}"? O token salvo também será apagado.`)) return;
    void getClient()
      .removeProvider(p.id)
      .then(afterWrite)
      .catch((err: Error) => setError(err.message));
  };

  /**
   * Reativar um provedor suspenso NÃO é um clique de "ok, ignore" (§6.3). A suspensão veio de
   * o certificado ter mudado, então o fluxo mostra o certificado ATUAL do servidor e só
   * reativa depois que o usuário confere o fingerprint — que é o passo que ele precisa fazer
   * fora de banda, com quem administra a máquina.
   */
  const resume = (p: OpenAiProviderView): void => {
    if (!p.base_url.startsWith('https:')) {
      void getClient().resumeProvider(p.id, null, null).then(afterWrite).catch((e: Error) => setError(e.message));
      return;
    }
    setError(null);
    void getClient()
      .inspectProviderCertificate(p.base_url)
      .then((cert) => setResuming({ provider: p, cert }))
      .catch((err: Error) => setError(`Não foi possível ler o certificado atual: ${err.message}`));
  };

  if (resuming) {
    return (
      <>
        <p style={{ fontSize: 13, marginBottom: 10 }}>
          O provedor <b>{resuming.provider.label}</b> foi suspenso porque o certificado do
          servidor mudou. Confira o certificado atual com quem administra a máquina antes de
          reativar — se ele não confere, o destino pode não ser o que você declarou.
        </p>
        <CertificateCard cert={resuming.cert} previous={resuming.provider.tls_fingerprint} />
        <div className="prov-actions">
          <button
            className="btn"
            onClick={() => {
              void getClient()
                .resumeProvider(resuming.provider.id, resuming.cert.pem, resuming.cert.fingerprint)
                .then((next) => {
                  setResuming(null);
                  return afterWrite(next);
                })
                .catch((err: Error) => setError(err.message));
            }}
          >
            Conferi — fixar este certificado e reativar
          </button>
          <button className="btn ghost" onClick={() => setResuming(null)}>
            Cancelar
          </button>
        </div>
      </>
    );
  }

  if (editing) {
    return (
      <ProviderForm
        draft={editing}
        existing={providers.find((p) => p.id === editing.id)}
        onCancel={() => {
          setEditing(null);
          setError(null);
        }}
        onSaved={afterWrite}
      />
    );
  }

  return (
    <>
      {error && <div className="prov-warn"><AlertTriangle size={14} /> {error}</div>}

      {loaded && providers.length === 0 && (
        <p style={{ color: 'var(--faint)', fontSize: 13, margin: '4px 0 12px' }}>
          Nenhum provedor configurado. Adicione um servidor com API compatível com OpenAI (vLLM,
          llama.cpp, LM Studio) informando endereço, porta e o nível de sigilo do destino.
        </p>
      )}

      {providers.map((p) => {
        const st = statusOf(p.id);
        const host = describeHost(p.base_url);
        const warning = zoneCorroborationWarning(p.base_url, p.trust_zone);
        return (
          <div className="prov-card" key={p.id}>
            <div className="prov-head">
              <span className="prov-name">{p.label}</span>
              <span className={`pill xs zone-${p.trust_zone}`}>
                <span className="dot" />
                {ZONE_LABEL[p.trust_zone]}
              </span>
              {p.suspended_reason && (
                <span className="pill xs" style={{ '--path': 'var(--danger)' } as React.CSSProperties}>
                  <Lock size={10} /> suspenso
                </span>
              )}
              {!p.enabled && <span className="tag">desabilitado</span>}
              {st && (
                <span style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <span className={`sdot s-${st.state}`} />
                  <span style={{ fontSize: 12, color: 'var(--muted)' }}>{st.detail}</span>
                </span>
              )}
            </div>

            <div className="prov-url" style={{ marginTop: 4 }}>{p.base_url}</div>

            <div className="prov-meta">
              <span>{host.label}</span>
              <span>·</span>
              <span>{RUNTIMES.find((r) => r.value === p.runtime)?.label ?? p.runtime}</span>
              {st?.api_key_configured && (<><span>·</span><span>token configurado</span></>)}
              {p.tls_fingerprint && (
                <>
                  <span>·</span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <ShieldCheck size={12} /> certificado fixado
                  </span>
                </>
              )}
            </div>

            {/* Corroboração (§6.5): avisa na divergência, nunca bloqueia. */}
            {warning && (
              <div className="prov-warn">
                <AlertTriangle size={14} style={{ flex: '0 0 auto', marginTop: 1 }} />
                <span>{warning}</span>
              </div>
            )}

            {p.suspended_reason && (
              <div className="prov-warn">
                <AlertTriangle size={14} style={{ flex: '0 0 auto', marginTop: 1 }} />
                <span>{p.suspended_reason}</span>
              </div>
            )}

            {/* Atestação (§6.4): a trilha existe para que a classificação não possa ser
                reescrita depois — o conteúdo já enviado foi enviado sob a zona da época. */}
            {p.declared_zone_history.length > 1 && (
              <div className="prov-meta" style={{ fontSize: 11 }}>
                <span>
                  zona alterada {p.declared_zone_history.length - 1}×; vigente desde{' '}
                  {new Date(p.declared_at).toLocaleString('pt-BR')}
                </span>
              </div>
            )}

            <div className="prov-actions">
              <button className="btn ghost" onClick={() => setEditing(toDraft(p))}>
                Editar
              </button>
              {p.suspended_reason && (
                <button className="btn ghost" onClick={() => resume(p)}>
                  Reativar
                </button>
              )}
              <button className="btn ghost" onClick={() => remove(p)}>
                <Trash2 size={14} /> Remover
              </button>
            </div>
          </div>
        );
      })}

      <button className="btn" onClick={() => setEditing(emptyDraft())} disabled={!loaded}>
        <Plus size={14} /> Adicionar provedor
      </button>
    </>
  );
}

function ProviderForm({
  draft,
  existing,
  onCancel,
  onSaved,
}: {
  draft: OpenAiProviderInput;
  existing?: OpenAiProviderView;
  onCancel: () => void;
  onSaved: (next: OpenAiProviderView[]) => Promise<void>;
}): JSX.Element {
  const [form, setForm] = useState<OpenAiProviderInput>(draft);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cert, setCert] = useState<CertificateInfo | null>(null);
  const [inspecting, setInspecting] = useState(false);

  const set = <K extends keyof OpenAiProviderInput>(key: K, value: OpenAiProviderInput[K]): void => {
    setForm((f) => ({ ...f, [key]: value }));
    setTestResult(null);
    setError(null);
  };

  const url = form.base_url.trim();
  const host = describeHost(url);
  const loopback = host.kind === 'loopback';
  // `machine` é a única zona verificada: fora do loopback ela é recusada, não avisada (§6.2).
  const machineBlocked = !loopback && !!url;
  const warning = url ? zoneCorroborationWarning(url, form.trust_zone) : null;
  const canSubmit = !!form.label.trim() && !!url && !(form.trust_zone === 'machine' && machineBlocked);

  const save = (): void => {
    if (busy || !canSubmit) return;
    setBusy(true);
    void getClient()
      .saveProvider({ ...form, label: form.label.trim(), base_url: url }, token.trim() ? token.trim() : null)
      .then(onSaved)
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  };

  /**
   * Lê o certificado do servidor para conferência. Só faz handshake TLS — nenhum token e
   * nenhum conteúdo trafegam (§6.3), então é seguro fazer isto antes de confiar no servidor.
   */
  const inspect = (): void => {
    if (inspecting || !url) return;
    setInspecting(true);
    setError(null);
    void getClient()
      .inspectProviderCertificate(url)
      .then((c) => {
        setCert(c);
        // A fixação só entra no formulário aqui; salvar sem passar por este passo mantém o
        // que já estava fixado (o backend trata `null` como "preserva").
        setForm((f) => ({ ...f, tls_cert_pem: c.pem, tls_fingerprint: c.fingerprint }));
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setInspecting(false));
  };

  const test = (): void => {
    if (testing || !url) return;
    setTesting(true);
    setTestResult(null);
    void getClient()
      .testProvider({ ...form, base_url: url }, token.trim() ? token.trim() : null)
      .then(setTestResult)
      .catch((err: Error) => setTestResult({ ok: false, detail: err.message }))
      .finally(() => setTesting(false));
  };

  return (
    <>
      <div className="form-field">
        <label>Nome</label>
        <input
          type="text"
          value={form.label}
          placeholder="Laboratório · vLLM"
          disabled={busy}
          onChange={(e) => set('label', e.target.value)}
        />
      </div>

      <div className="form-field" style={{ marginTop: 12 }}>
        <label>Endereço do servidor (host/IP e porta)</label>
        <input
          type="text"
          value={form.base_url}
          placeholder="https://10.32.0.60:8000"
          disabled={busy}
          onChange={(e) => set('base_url', e.target.value)}
        />
        {url && (
          <p style={{ fontSize: 12, color: 'var(--muted)', marginTop: 5 }}>
            {/* Corroboração de rede — informa o que o endereço é, sem decidir por ele. */}
            {host.label}
          </p>
        )}
      </div>

      <div style={{ marginTop: 16 }}>
        <label style={{ fontSize: 12, fontWeight: 650, display: 'block', marginBottom: 8 }}>
          Nível de sigilo do destino
        </label>
        {TrustZone.options.map((zone) => {
          const disabled = zone === 'machine' && machineBlocked;
          return (
            <label
              key={zone}
              className={`zone-choice zone-${zone}`}
              data-active={form.trust_zone === zone}
              data-disabled={disabled}
            >
              <span style={{ display: 'flex', gap: 9, alignItems: 'flex-start' }}>
                <input
                  type="radio"
                  name="trust-zone"
                  checked={form.trust_zone === zone}
                  disabled={disabled || busy}
                  onChange={() => set('trust_zone', zone)}
                  style={{ marginTop: 3 }}
                />
                <span>
                  <span className="zc-title">{ZONE_LABEL[zone]}</span>
                  <span className="zc-desc">{ZONE_IMPLICATION[zone]}</span>
                  {disabled && (
                    <span className="zc-desc" style={{ color: 'var(--danger)' }}>
                      Indisponível: exige endereço de loopback (127.0.0.1, ::1 ou localhost).
                    </span>
                  )}
                </span>
              </span>
            </label>
          );
        })}
        {warning && (
          <div className="prov-warn">
            <AlertTriangle size={14} style={{ flex: '0 0 auto', marginTop: 1 }} />
            <span>{warning}</span>
          </div>
        )}
      </div>

      <div className="form-field" style={{ marginTop: 16 }}>
        <label>Runtime</label>
        <select
          value={form.runtime}
          disabled={busy}
          onChange={(e) => set('runtime', e.target.value as ModelRuntime)}
        >
          {RUNTIMES.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </div>

      {/* §6.3 — TLS com CA própria/self-signed exige pinagem; nunca desligamos a verificação. */}
      {url.startsWith('https:') && (
        <div style={{ marginTop: 16 }}>
          <label style={{ fontSize: 12, fontWeight: 650, display: 'block', marginBottom: 8 }}>
            Certificado do servidor
          </label>
          {cert ? (
            <CertificateCard cert={cert} previous={existing?.tls_fingerprint} />
          ) : (
            <p style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 8 }}>
              {existing?.tls_fingerprint
                ? 'Há um certificado fixado. Verifique de novo apenas se o servidor renovou o dele.'
                : 'Se o servidor usa certificado interno (CA própria ou self-signed), verifique e fixe-o aqui — é o que permite detectar depois que a máquina do outro lado mudou.'}
            </p>
          )}
          <button className="btn ghost" disabled={inspecting || busy} onClick={inspect}>
            {inspecting ? 'Lendo…' : cert ? 'Verificar de novo' : 'Verificar certificado'}
          </button>
        </div>
      )}

      <div className="form-field" style={{ marginTop: 12 }}>
        <label>Token de API (opcional)</label>
        <input
          type="password"
          value={token}
          autoComplete="off"
          disabled={busy}
          placeholder={
            existing ? '•••• (deixe em branco para manter o token atual)' : 'sem token — servidor sem autenticação'
          }
          onChange={(e) => setToken(e.target.value)}
        />
      </div>

      <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12, fontSize: 13 }}>
        <input
          type="checkbox"
          checked={form.enabled}
          disabled={busy}
          onChange={(e) => set('enabled', e.target.checked)}
        />
        Habilitado (desabilitado, o provedor não oferece modelos)
      </label>

      {error && (
        <div className="prov-warn">
          <AlertTriangle size={14} style={{ flex: '0 0 auto', marginTop: 1 }} />
          <span>{error}</span>
        </div>
      )}
      {testResult && (
        <p style={{ fontSize: 12, marginTop: 10, color: testResult.ok ? 'var(--accent)' : 'var(--danger)' }}>
          {testResult.ok ? '✓ ' : '✗ '}
          {testResult.detail}
        </p>
      )}

      <div className="prov-actions" style={{ marginTop: 14 }}>
        <button className="btn" disabled={busy || !canSubmit} onClick={save}>
          {busy ? 'Salvando…' : 'Salvar'}
        </button>
        <button className="btn ghost" disabled={testing || !url} onClick={test}>
          {testing ? 'Testando…' : 'Testar'}
        </button>
        <button className="btn ghost" disabled={busy} onClick={onCancel}>
          Cancelar
        </button>
      </div>
    </>
  );
}


/**
 * Certificado apresentado pelo servidor, para conferência FORA DE BANDA (§6.3). O fingerprint
 * vem em destaque porque é o único campo que o usuário consegue comparar com quem administra
 * a máquina — assunto e emissor são contexto, não prova.
 */
function CertificateCard({ cert, previous }: { cert: CertificateInfo; previous?: string | null }): JSX.Element {
  const changed = !!previous && previous.replace(/[^a-fA-F0-9]/g, '') !== cert.fingerprint.replace(/[^a-fA-F0-9]/g, '');
  return (
    <div className="prov-card">
      <div className="prov-head">
        <ShieldCheck size={15} />
        <span className="prov-name">Certificado apresentado pelo servidor</span>
      </div>
      <div className="prov-meta" style={{ display: 'block' }}>
        <div style={{ marginTop: 6 }}>
          <span style={{ display: 'block', fontSize: 11, textTransform: 'uppercase', letterSpacing: '.04em' }}>
            Fingerprint SHA-256
          </span>
          <code style={{ fontSize: 11, wordBreak: 'break-all', color: 'var(--ink)' }}>{cert.fingerprint}</code>
        </div>
        <div style={{ marginTop: 8 }}>Assunto: {cert.subject || '—'}</div>
        <div>Emissor: {cert.issuer || '—'}</div>
        <div>Válido até: {cert.validTo || '—'}</div>
        {changed && (
          <div style={{ marginTop: 8 }}>
            <span style={{ display: 'block', fontSize: 11, textTransform: 'uppercase', letterSpacing: '.04em' }}>
              Fingerprint fixado antes
            </span>
            <code style={{ fontSize: 11, wordBreak: 'break-all' }}>{previous}</code>
          </div>
        )}
      </div>
      {changed && (
        <div className="prov-warn">
          <AlertTriangle size={14} style={{ flex: '0 0 auto', marginTop: 1 }} />
          <span>
            O certificado é diferente do que estava fixado. Isso pode ser uma renovação legítima —
            ou outra máquina respondendo por este endereço. Só reative se confirmou a troca com quem
            administra o servidor.
          </span>
        </div>
      )}
    </div>
  );
}
