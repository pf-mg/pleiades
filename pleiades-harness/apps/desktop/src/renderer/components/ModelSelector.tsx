import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Lock, Search } from 'lucide-react';
import type { InferenceMode, ModelEndpoint, ModelProvider } from '@pleiades/contracts';
import { inferencePathForProvider } from '@pleiades/core';
import { useApp, useActiveSession } from '../store';
import { PATH_LABEL, pathClass } from '../util';

const GROUP_ORDER: { provider: ModelProvider; label: string }[] = [
  { provider: 'local', label: 'Local · Ollama (Pi direto)' },
  { provider: 'pleiades_server', label: 'PLEIADES Server (governado)' },
  { provider: 'openshift_ai', label: 'Red Hat OpenShift AI' },
  { provider: 'pi_authenticated_provider', label: 'Provedores Pi (assinatura)' },
];

const MODE_BY_PROVIDER: Record<ModelProvider, InferenceMode> = {
  local: 'local_only',
  pleiades_server: 'pleiades_server_allowed',
  openshift_ai: 'openshift_ai_allowed',
  pi_authenticated_provider: 'pi_authenticated_providers_allowed',
  future_provider: 'pi_authenticated_providers_allowed',
};

export function ModelSelector(): JSX.Element | null {
  const { models, patchSession } = useApp();
  const session = useActiveSession();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const ref = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  useEffect(() => {
    if (open) {
      setQuery('');
      const id = requestAnimationFrame(() => searchRef.current?.focus());
      return () => cancelAnimationFrame(id);
    }
    return undefined;
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return models;
    return models.filter((m) =>
      [m.display_name, m.model_id, m.runtime, m.size_label, m.provider]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q)),
    );
  }, [models, query]);

  if (!session) return null;
  const current = models.find((m) => m.model_id === session.model);

  const pick = (m: ModelEndpoint): void => {
    if (!m.available) return;
    void patchSession({
      model: m.model_id,
      provider: m.provider,
      inference_path: inferencePathForProvider(m.provider),
      inference_policy: MODE_BY_PROVIDER[m.provider],
    });
    setOpen(false);
  };

  return (
    <div className="selector" ref={ref}>
      <button className={`selector-btn ${pathClass(session.inference_path)}`} onClick={() => setOpen((o) => !o)}>
        <span className="dot" style={{ width: 7, height: 7, borderRadius: 9, background: 'var(--path)' }} />
        <span className="mname">{current?.display_name ?? session.model}</span>
        <span style={{ color: 'var(--muted)', fontSize: 11 }}>· {PATH_LABEL[session.inference_path]}</span>
        <ChevronDown size={15} color="var(--muted)" />
      </button>

      {open && (
        <div className="popover up-right">
          <div className="pop-search">
            <Search size={14} color="var(--muted)" />
            <input
              ref={searchRef}
              type="text"
              placeholder="Buscar modelo…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') {
                  e.stopPropagation();
                  if (query) setQuery('');
                  else setOpen(false);
                }
              }}
            />
          </div>
          {GROUP_ORDER.map(({ provider, label }) => {
            const group = filtered.filter((m) => m.provider === provider);
            if (group.length === 0) return null;
            return (
              <div key={provider}>
                <div className="pop-section eyebrow">{label}</div>
                {group.map((m) => (
                  <ModelOption key={m.model_id} m={m} active={m.model_id === session.model} onPick={() => pick(m)} />
                ))}
              </div>
            );
          })}
          {filtered.length === 0 && (
            <div className="pop-empty">Nenhum modelo encontrado para “{query}”.</div>
          )}
        </div>
      )}
    </div>
  );
}

function ModelOption({
  m,
  active,
  onPick,
}: {
  m: ModelEndpoint;
  active: boolean;
  onPick: () => void;
}): JSX.Element {
  const path = m.inference_path;
  const governed = m.approved_centrally && (path === 'pleiades_server' || path === 'openshift_ai');
  return (
    <button
      className={`model-opt ${pathClass(path)}`}
      data-active={active}
      disabled={!m.available}
      onClick={onPick}
      title={m.blocked_reason ?? undefined}
    >
      <span className="dot" style={{ width: 8, height: 8, borderRadius: 9, background: 'var(--path)' }} />
      <span className="mo-name">
        <b>{m.display_name}</b>
        <span className="mo-sub">
          <span className="mono">{m.runtime}</span>
          {m.size_label && <span>{m.size_label}</span>}
          {m.context_window && <span>{(m.context_window / 1000).toFixed(0)}k ctx</span>}
          {m.blocked_reason && (
            <span style={{ color: 'var(--red)', display: 'inline-flex', gap: 3, alignItems: 'center' }}>
              <Lock size={11} /> {m.blocked_reason}
            </span>
          )}
        </span>
      </span>
      {active ? (
        <Check size={15} color="var(--path)" />
      ) : (
        <span className="traits">
          <span className={`trait ${m.supports_streaming ? 'on' : ''}`}>stream</span>
          {path === 'local_only' && <span className="trait on">offline</span>}
          {governed && <span className="trait on">governado</span>}
          {m.provider === 'pi_authenticated_provider' && <span className="trait on">externo</span>}
        </span>
      )}
    </button>
  );
}
