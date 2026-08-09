import { useEffect, useState } from 'react';
import { LayoutGrid, ShieldCheck, Sparkles, X } from 'lucide-react';
import type { AppletSummary, Project, Session } from '@pleiades/contracts';
import { getClient } from '../client';
import { useEscapeToClose } from './common';

/**
 * F13 — galeria de applets da conversa (docs/feature-aba-recursos.md §4.2).
 * Abre em overlay pelo launcher da barra da conversa; clicar num card habilitado abre
 * o applet numa sessão de uso governada (janela sandboxed, Fase 1). A gestão
 * (habilitar/desabilitar) continua na aba Recursos e em Skills & Ferramentas.
 *
 * Em conversa avulsa não há projeto (`project` null): o applet abre no escopo da própria
 * sessão — sandbox de arquivos no diretório da conversa e nenhuma ferramenta além da
 * própria face tool do pacote.
 */
export function AppletGalleryOverlay({
  project,
  session,
  applets,
  onClose,
}: {
  project: Project | null;
  session: Session | null;
  applets: AppletSummary[];
  onClose: () => void;
}): JSX.Element {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEscapeToClose(onClose);

  const open = async (applet: AppletSummary): Promise<void> => {
    if (busyId) return;
    setBusyId(applet.tool_package_id);
    setError(null);
    try {
      await getClient().openApplet(
        project?.project_id ?? null,
        applet.tool_package_id,
        session?.session_id ?? null,
      );
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ maxWidth: 680 }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head" style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h3 style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <LayoutGrid size={17} /> {project ? `Applets de ${project.name}` : 'Applets'}
            </h3>
            <p>
              {project
                ? 'Mini-aplicações governadas: arquivos, IA e ferramentas passam pelos mesmos gates e auditoria do restante do projeto.'
                : 'Mini-aplicações governadas. Nesta conversa avulsa o applet enxerga apenas o diretório da própria conversa, com os mesmos gates e auditoria.'}
            </p>
          </div>
          <button className="icon-btn" aria-label="Fechar" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        <div className="modal-body">
          {applets.length === 0 && (
            <div className="card kb-empty">
              <LayoutGrid size={20} />
              <p>
                Nenhum applet instalado. Applets são pacotes de ferramenta com face visual —
                instale em <b>Skills &amp; Ferramentas</b> e gerencie na aba <b>Recursos</b>.
              </p>
            </div>
          )}
          {applets.map((a) => {
            const threadDisabled =
              a.enabled && session && !session.enabled_tool_ids.includes(a.tool_package_id);
            const disabled = !a.enabled || !!threadDisabled;
            const reason = !a.enabled ? a.disabled_reason : threadDisabled ? 'desativado nesta thread (aba Recursos)' : null;
            const risky = a.permissions.filesystem === 'workspace_write';
            return (
              <button
                key={a.tool_package_id}
                type="button"
                className="card"
                style={{
                  width: '100%',
                  textAlign: 'left',
                  cursor: disabled ? 'not-allowed' : 'pointer',
                  opacity: disabled ? 0.55 : 1,
                  marginBottom: 8,
                  display: 'flex',
                  gap: 12,
                  alignItems: 'flex-start',
                }}
                disabled={disabled || busyId === a.tool_package_id}
                title={reason ?? `Abrir ${a.title}`}
                onClick={() => void open(a)}
              >
                <span style={{ fontSize: 22, lineHeight: '26px' }} aria-hidden="true">
                  {a.icon ?? '🧩'}
                </span>
                <span style={{ flex: 1, minWidth: 0 }}>
                  <b>{a.title}</b>{' '}
                  <span className="mono" style={{ fontSize: 11, color: 'var(--faint)' }}>
                    v{a.version}
                  </span>
                  <span style={{ display: 'block', fontSize: 12.5, color: 'var(--muted)', marginTop: 2 }}>
                    {a.description}
                  </span>
                  <span style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
                    <span className="tag" style={{ fontSize: 10 }}>applet</span>
                    {a.category && <span className="tag" style={{ fontSize: 10 }}>{a.category}</span>}
                    <span className="tag" style={{ fontSize: 10, color: risky ? 'var(--amber-ink)' : undefined }}>
                      {a.permissions.filesystem === 'none'
                        ? 'sem arquivos'
                        : a.permissions.filesystem === 'workspace_read'
                          ? 'leitura'
                          : 'escrita (gate)'}
                    </span>
                    {a.has_inference && (
                      <span className="tag" style={{ fontSize: 10, display: 'inline-flex', gap: 3, alignItems: 'center' }}>
                        <Sparkles size={10} /> IA
                      </span>
                    )}
                    {reason && (
                      <span style={{ fontSize: 11, color: 'var(--amber-ink)' }}>{reason}</span>
                    )}
                  </span>
                </span>
              </button>
            );
          })}
          {error && (
            <p className="kb-form-error" style={{ marginTop: 8 }}>{error}</p>
          )}
          <p className="ctx-footnote" style={{ marginTop: 12 }}>
            <ShieldCheck size={14} />
            <span>
              O applet roda numa sala de vidro: sem rede, sem Node, enxergando só o que o harness
              entrega pelo bridge — e cada operação relevante fica na trilha de auditoria.
            </span>
          </p>
        </div>
      </div>
    </div>
  );
}
