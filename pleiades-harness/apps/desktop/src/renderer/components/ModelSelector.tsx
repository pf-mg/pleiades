import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Lock, Search } from 'lucide-react';
import { effectiveAllowedPaths, type InferencePath, type ModelEndpoint, type ModelProvider } from '@pleiades/contracts';
import { inferencePathForProvider } from '@pleiades/core';
import { useActiveProject, useActiveSession, useApp } from '../store';
import { MODE_BY_PROVIDER, PATH_LABEL, pathClass } from '../util';

const GROUP_ORDER: { provider: ModelProvider; label: string }[] = [
  { provider: 'local', label: 'Local · Ollama (Pi direto)' },
  { provider: 'pleiades_server', label: 'PLEIADES Server (governado)' },
  { provider: 'openshift_ai', label: 'Red Hat OpenShift AI' },
  { provider: 'pi_authenticated_provider', label: 'Provedores Pi (assinatura)' },
];

export function ModelSelector(): JSX.Element | null {
  const { models, personas, patchSession } = useApp();
  const session = useActiveSession();
  const project = useActiveProject();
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

  // Governança F1 §7: política efetiva = interseção teto da persona ∩ perfil do projeto.
  // Rotas fora da interseção aparecem desabilitadas com o motivo — ampliar não é possível.
  const persona = session.persona_id ? personas.find((p) => p.persona_id === session.persona_id) : undefined;
  const allowedPaths = new Set<InferencePath>(
    effectiveAllowedPaths([persona?.secrecy_ceiling, project?.secrecy_profile]),
  );
  const blockReason = (m: ModelEndpoint): string | null => {
    if (allowedPaths.has(m.inference_path)) return null;
    if (persona && !effectiveAllowedPaths([persona.secrecy_ceiling]).includes(m.inference_path)) {
      return `bloqueado pelo teto de sigilo da persona ${persona.name}`;
    }
    return `bloqueado pelo perfil de sigilo do projeto ${project?.name ?? ''}`.trim();
  };

  const pick = (m: ModelEndpoint): void => {
    if (!m.available || blockReason(m)) return;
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
      <button
        className={`selector-btn ${pathClass(session.inference_path)}`}
        title={`${current?.display_name ?? session.model} · ${PATH_LABEL[session.inference_path]}`}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="dot" style={{ width: 7, height: 7, borderRadius: 9, background: 'var(--path)' }} />
        <span className="mname">{current?.display_name ?? session.model}</span>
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
                  <ModelOption
                    key={m.model_id}
                    m={m}
                    active={m.model_id === session.model}
                    blocked={blockReason(m)}
                    onPick={() => pick(m)}
                  />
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
  blocked,
  onPick,
}: {
  m: ModelEndpoint;
  active: boolean;
  blocked: string | null;
  onPick: () => void;
}): JSX.Element {
  const path = m.inference_path;
  const governed = m.approved_centrally && (path === 'pleiades_server' || path === 'openshift_ai');
  const reason = blocked ?? m.blocked_reason;
  return (
    <button
      className={`model-opt ${pathClass(path)}`}
      data-active={active}
      disabled={!m.available || !!blocked}
      onClick={onPick}
      title={reason ?? undefined}
    >
      <span className="dot" style={{ width: 8, height: 8, borderRadius: 9, background: 'var(--path)' }} />
      <span className="mo-name">
        <b>{m.display_name}</b>
        <span className="mo-sub">
          <span className="mono">{m.runtime}</span>
          {m.size_label && <span>{m.size_label}</span>}
          {m.context_window && <span>{(m.context_window / 1000).toFixed(0)}k ctx</span>}
          {reason && (
            <span style={{ color: 'var(--red)', display: 'inline-flex', gap: 3, alignItems: 'center' }}>
              <Lock size={11} /> {reason}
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
