import {
  ArrowRight,
  Boxes,
  Building2,
  CheckCircle2,
  Cpu,
  Globe,
  HardDriveDownload,
  Server,
  XCircle,
} from 'lucide-react';
import { useApp } from '../store';
import { zoneOfPath } from '@pleiades/contracts';
import { zoneClass } from '../util';
import { APP_EYEBROW } from '@shared/brand';

export function Onboarding(): JSX.Element {
  const { finishOnboarding, status } = useApp();

  const detect = [
    { label: 'Ollama local', ok: status?.ollama.state === 'active', detail: status?.ollama.detail ?? '—', Icon: Cpu },
    // F16 — em vez de um item fixo do LM Studio, o agregado dos provedores configurados.
    {
      label: 'Provedores configurados',
      ok: (status?.providers ?? []).some((p) => p.state === 'active'),
      detail:
        (status?.providers ?? []).length === 0
          ? 'nenhum configurado — adicione em Configurações'
          : `${(status?.providers ?? []).filter((p) => p.state === 'active').length}/${(status?.providers ?? []).length} ativo(s)`,
      Icon: Cpu,
    },
    { label: 'Harness Pi/Node', ok: status?.pi.state === 'active', detail: 'RPC JSONL pronto', Icon: Boxes },
    { label: 'PLEIADES Server', ok: status?.server.state === 'active', detail: status?.server.detail ?? '—', Icon: Server },
  ];

  const entries: { path: Parameters<typeof zoneOfPath>[0]; Icon: typeof Cpu; title: string; desc: string }[] = [
    { path: 'local_only', Icon: HardDriveDownload, title: 'Usar só localmente', desc: 'Vai direto à conversa em local_only (Pi → Ollama). Offline, fora da governança central.' },
    { path: 'pleiades_server', Icon: Server, title: 'Conectar a um PLEIADES Server', desc: 'Informe URL + Node Token pela UI; registra o nodo e obtém a Application API Key automaticamente.' },
    { path: 'openai_compat', Icon: Building2, title: 'Conectar um servidor OpenAI-compat', desc: 'Informe URL, chave e a custódia do servidor (institucional ou externo) em Configurações.' },
    { path: 'pi_provider', Icon: Globe, title: 'Usar provedores do Pi', desc: 'Provedores autenticados via /login, conforme política — tratados como destino externo.' },
  ];

  return (
    <div className="onboard">
      <div className="onboard-inner">
        <div className="brand-line">
          <div className="glyph">P</div>
          <span className="eyebrow">{APP_EYEBROW} · v0.1</span>
        </div>
        <h1>Conversa, projetos e harness — com transparência de sigilo.</h1>
        <p className="lede">
          Você escolhe, a cada projeto e mensagem, onde a inferência acontece: localmente, no PLEIADES
          Server, num servidor OpenAI-compat que você configura ou em provedores autenticados do Pi.
          Sem terminal, sem editar configuração à mão.
        </p>

        <div className="detect">
          {detect.map((d) => (
            <div className="dt" key={d.label}>
              {d.ok ? <CheckCircle2 size={18} color="var(--accent)" /> : <XCircle size={18} color="var(--faint)" />}
              <div className="dt-l">
                <b>{d.label}</b>
                <span>{d.detail}</span>
              </div>
            </div>
          ))}
        </div>

        <div className="entry-list">
          {entries.map((e) => (
            <button key={e.title} className={`entry ${zoneClass(zoneOfPath(e.path))}`} onClick={finishOnboarding}>
              <span className="e-ic">
                <e.Icon size={19} />
              </span>
              <span className="e-body">
                <b>{e.title}</b>
                <p>{e.desc}</p>
              </span>
              <ArrowRight size={18} className="e-arrow" />
            </button>
          ))}
        </div>

        <div style={{ marginTop: 18, textAlign: 'center' }}>
          <button className="btn ghost" onClick={finishOnboarding}>
            Configurar depois — entrar em modo local
          </button>
        </div>
      </div>
    </div>
  );
}
