/**
 * F5 — Gestão de foco: resumo de transição (handoff).
 * Spec: docs/feature-f5-resumo-de-transicao.md
 */
import { useState } from 'react';
import { ArrowRight, CornerDownRight } from 'lucide-react';
import { HANDOFF_MAX_MESSAGES } from '@pleiades/contracts';
import { useActiveSession, useApp } from '../store';
import { PATH_LABEL, zoneOfSession } from '../util';
import { PathPill, useEscapeToClose } from './common';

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
