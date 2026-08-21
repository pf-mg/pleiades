/**
 * F5 — Gestão de foco: medidor de contexto e resumo de transição (handoff).
 * Spec: docs/feature-f5-resumo-de-transicao.md
 */
import { useMemo, useState } from 'react';
import { ArrowRight, CornerDownRight } from 'lucide-react';
import {
  CONTEXT_CRITICAL_RATIO,
  CONTEXT_WARN_RATIO,
  estimateTokensFromChars,
  HANDOFF_MAX_MESSAGES,
} from '@pleiades/contracts';
import { useActiveSession, useApp } from '../store';
import { PATH_LABEL, zoneOfSession } from '../util';
import { PathPill, useEscapeToClose } from './common';

/** Uso estimado da janela de contexto da conversa ativa. `null` quando não há o que medir. */
export type ContextUsage = {
  usedTokens: number;
  capacity: number;
  pct: number;
  state: 'ok' | 'warn' | 'critical';
  tooltip: string;
};

/**
 * Estimativa de uso do contexto, compartilhada pela barra fina da composer e pela barra de
 * status. Um cálculo só: quando os dois lugares mostram o mesmo número, ele precisa vir da
 * mesma conta — senão divergem no dia em que alguém ajustar a heurística.
 *
 * Devolve `null` quando o `context_window` do modelo é desconhecido (não inventar, §4) ou
 * quando a conversa ainda está vazia.
 */
export function useContextUsage(draftChars = 0): ContextUsage | null {
  const { messages, models, personas } = useApp();
  const session = useActiveSession();

  const list = session ? messages[session.session_id] ?? [] : [];
  const persona = session?.persona_id
    ? personas.find((p) => p.persona_id === session.persona_id) ?? null
    : null;

  const usedTokens = useMemo(() => {
    let chars = draftChars + (persona?.system_prompt.length ?? 0);
    for (const m of list) {
      chars += m.content.length;
      for (const f of m.mentions) chars += f.size_bytes ?? 0;
    }
    return estimateTokensFromChars(chars);
  }, [list, draftChars, persona?.system_prompt]);

  const capacity = session
    ? models.find((m) => m.model_id === session.model)?.context_window ?? null
    : null;
  if (!session || !capacity || list.length === 0) return null;

  const ratio = usedTokens / capacity;
  const pct = Math.min(100, Math.round(ratio * 100));
  const state = ratio > CONTEXT_CRITICAL_RATIO ? 'critical' : ratio > CONTEXT_WARN_RATIO ? 'warn' : 'ok';
  const tooltip =
    state === 'ok'
      ? `Estimativa: ~${usedTokens.toLocaleString('pt-BR')} de ${capacity.toLocaleString('pt-BR')} tokens (${session.model}).`
      : state === 'warn'
        ? 'A conversa está ficando longa; a qualidade das respostas pode cair. Considere resumir e continuar em uma nova conversa.'
        : 'Contexto quase cheio — resuma e continue em uma nova conversa para manter o foco.';

  return { usedTokens, capacity, pct, state, tooltip };
}

/**
 * Barra fina na composer com a estimativa de uso da janela de contexto do modelo atual.
 * Oculta quando o context_window do modelo é desconhecido (não inventar, §4).
 */
export function ContextMeter({ draftChars }: { draftChars: number }): JSX.Element | null {
  const { suggestHandoff } = useApp();
  const usage = useContextUsage(draftChars);
  const [showHandoff, setShowHandoff] = useState(false);
  if (!usage) return null;
  const { pct, state, tooltip } = usage;

  return (
    <>
      <div className="ctx-meter" data-state={state} title={tooltip}>
        <span className="ctx-track">
          <span className="ctx-fill" style={{ width: `${pct}%` }} />
        </span>
        <span className="ctx-label">~{pct}% do contexto</span>
        {state === 'critical' && suggestHandoff && (
          <button className="ctx-cta" onClick={() => setShowHandoff(true)}>
            Resumir e continuar
          </button>
        )}
      </div>
      {showHandoff && <HandoffModal onClose={() => setShowHandoff(false)} />}
    </>
  );
}

/**
 * Modal de confirmação do handoff (§5.1): mostra o que será incluído no resumo e o
 * destino — mesmo modelo/rota, nada sai do perímetro que a sessão já usa.
 */
export function HandoffModal({ onClose }: { onClose: () => void }): JSX.Element | null {
  const { messages, models, summarizeAndContinue } = useApp();
  const session = useActiveSession();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Mesma guarda do clique fora: durante a sumarização o diálogo não fecha.
  useEscapeToClose(onClose, !busy);

  if (!session) return null;
  const convo = (messages[session.session_id] ?? []).filter((m) => m.role !== 'system');
  const truncated = convo.length > HANDOFF_MAX_MESSAGES;

  const run = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      await summarizeAndContinue();
      onClose();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={() => !busy && onClose()}>
      <div
        className="modal compact"
        role="dialog"
        aria-modal="true"
        aria-labelledby="handoff-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <h3 id="handoff-title">Resumir e continuar em nova conversa</h3>
          <p>
            Um resumo de transição (objetivo, decisões, estado, pendências e caminhos de
            arquivos) será gerado e aberto como primeira mensagem de uma nova conversa.
          </p>
        </div>
        <div className="modal-body">
          <ul className="handoff-facts">
            <li>
              <span>Incluído no resumo</span>
              {convo.length} mensagem(ns) desta conversa — apenas caminhos de arquivos
              mencionados, nunca o conteúdo integral.
            </li>
            {truncated && (
              <li className="warn">
                <span>Conversa muito longa</span>
                Serão sumarizadas apenas as últimas {HANDOFF_MAX_MESSAGES} mensagens.
              </li>
            )}
            <li>
              <span>Destino</span>
              <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                mesmo modelo e rota — <span className="mono" style={{ fontSize: 12 }}>{session.model}</span>
                <PathPill path={session.inference_path} zone={zoneOfSession(session, models)} xs />
              </span>
            </li>
            <li>
              <span>Sessão atual</span>
              Permanece intacta e utilizável; as duas ficam vinculadas nos dois sentidos.
            </li>
          </ul>
          <p style={{ color: 'var(--faint)', fontSize: 12, marginTop: 10 }}>
            O resumo é gerado pelo próprio {PATH_LABEL[session.inference_path]} da sessão —
            nenhum conteúdo sai para um novo destino.
          </p>
          {error && (
            <div className="banner" style={{ marginTop: 10 }}>
              Falha ao gerar o resumo: {error}
            </div>
          )}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" disabled={busy} onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" disabled={busy} onClick={() => void run()}>
            {busy ? (
              <>
                <span className="spinner" /> Gerando resumo…
              </>
            ) : (
              <>
                Gerar resumo e continuar <ArrowRight size={14} />
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Banner navegável de vínculo entre sessões continuadas (§5 UI). */
export function ContinuationBanner({
  direction,
  sessionId,
}: {
  direction: 'from' | 'to';
  sessionId: string;
}): JSX.Element {
  const { sessions, selectSession } = useApp();
  const target = sessions.find((s) => s.session_id === sessionId) ?? null;
  const title = target?.title ?? 'conversa removida';
  return (
    <button
      className="continuation-banner"
      data-dir={direction}
      disabled={!target}
      title={target ? `Ir para "${title}"` : 'A conversa vinculada foi removida'}
      onClick={() => target && selectSession(target.session_id)}
    >
      <CornerDownRight size={13} />
      {direction === 'from' ? (
        <>← Continuação de <b>{title}</b></>
      ) : (
        <>Continuada em → <b>{title}</b></>
      )}
    </button>
  );
}
