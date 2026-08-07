/**
 * "Mover projeto" — troca a pasta do caso no disco.
 *
 * O fluxo é o mesmo do import de pacote: escolher, **ver o que vai acontecer**, e só então
 * confirmar. A vistoria vem do backend (`inspectProjectMove`) e nada é gravado até o clique
 * final. As conversas não entram na conversa porque não moram na pasta — o que muda de
 * lugar são os arquivos do workspace, o `.git`, o `.AGENTS.md` e as wikis.
 */
import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, FolderOpen, HardDrive, X } from 'lucide-react';
import type { Project, ProjectMoveCheck, ProjectMoveResult } from '@pleiades/contracts';
import { useApp } from '../store';
import { getClient, isElectron } from '../client';
import { useEscapeToClose } from './common';

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} kB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function MoveProjectModal({ project, onClose }: { project: Project; onClose: () => void }): JSX.Element {
  const { moveProject } = useApp();
  const [destPath, setDestPath] = useState<string | null>(null);
  const [check, setCheck] = useState<ProjectMoveCheck | null>(null);
  const [result, setResult] = useState<ProjectMoveResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Enquanto move, Esc não fecha: fechar o diálogo no meio de uma cópia entre volumes
  // esconderia do usuário justamente a operação longa que ele precisa acompanhar.
  useEscapeToClose(onClose, !busy);

  const inspect = useCallback(
    async (path: string): Promise<void> => {
      setBusy(true);
      setError(null);
      try {
        setCheck(await getClient().inspectProjectMove(project.project_id, path));
      } catch (err) {
        setCheck(null);
        setError((err as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [project.project_id],
  );

  useEffect(() => {
    if (destPath) void inspect(destPath);
  }, [destPath, inspect]);

  const chooseFolder = async (): Promise<void> => {
    const selected = await window.pleiades?.selectDirectory?.('Escolher a pasta de destino (vazia)');
    if (selected) setDestPath(selected);
  };

  const submit = async (): Promise<void> => {
    if (!destPath) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await moveProject(project.project_id, destPath));
    } catch (err) {
      setError((err as Error).message);
      // A vistoria pode ter envelhecido (pasta preenchida por outro app, turno iniciado).
      void inspect(destPath);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={() => !busy && onClose()}>
      <div
        className="modal"
        style={{ width: 'min(640px, 100%)' }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="move-project-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="modal-head" style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h3 id="move-project-title" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <FolderOpen size={17} /> Mover projeto
            </h3>
            <p>
              Leva os arquivos de "{project.name}" para outra pasta. As conversas, a auditoria e as
              configurações não se movem — elas nunca estiveram na pasta.
            </p>
          </div>
          <button className="icon-btn" aria-label="Fechar" onClick={onClose} disabled={busy}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {result ? (
            <MoveSummary result={result} />
          ) : (
            <>
              {!isElectron && (
                <div className="card" style={{ marginBottom: 14, fontSize: 12 }}>
                  Pré-visualização no navegador: mover a pasta só funciona no aplicativo desktop.
                </div>
              )}

              <div className="stack" style={{ gap: 6, marginBottom: 14 }}>
                <span className="eyebrow">Pasta atual</span>
                <span className="mono" style={{ fontSize: 12, wordBreak: 'break-all' }}>
                  {check?.source_path ?? project.root_path}
                </span>
              </div>

              <div className="stack" style={{ gap: 6, marginBottom: 14 }}>
                <span className="eyebrow">Pasta de destino</span>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <button className="btn ghost" disabled={!isElectron || busy} onClick={() => void chooseFolder()}>
                    <FolderOpen size={15} /> {destPath ? 'Trocar pasta…' : 'Escolher pasta…'}
                  </button>
                  <span
                    className={destPath ? 'mono' : undefined}
                    style={{ fontSize: 12, color: destPath ? undefined : 'var(--muted)', wordBreak: 'break-all' }}
                  >
                    {destPath ?? 'Precisa ser uma pasta que já existe e está vazia.'}
                  </span>
                </div>
              </div>

              {check && (
                <div className="card" style={{ marginBottom: 14, fontSize: 12 }}>
                  <span className="eyebrow" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <HardDrive size={13} /> O que vai acontecer
                  </span>
                  <p style={{ margin: '6px 0 0' }}>
                    {check.entries} item(ns) no topo · <b>{formatBytes(check.size_bytes)}</b> ·{' '}
                    {check.same_volume
                      ? 'mesma unidade — renomeação, praticamente instantânea'
                      : 'unidades diferentes — cópia e, depois de conferida, remoção da origem'}
                  </p>
                </div>
              )}

              {check && check.blockers.length > 0 && (
                <div className="card" style={{ marginBottom: 14, borderColor: 'var(--danger, #b3261e)' }}>
                  <span className="eyebrow" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <AlertTriangle size={13} /> Não dá para mover assim
                  </span>
                  <ul style={{ margin: '6px 0 0', paddingLeft: 16, fontSize: 12 }}>
                    {check.blockers.map((b) => (
                      <li key={b}>{b}</li>
                    ))}
                  </ul>
                </div>
              )}

              {check && check.warnings.length > 0 && (
                <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 14 }}>
                  <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
                  <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12 }}>
                    {check.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

              {error && <p style={{ color: 'var(--danger, #b3261e)', fontSize: 12, margin: 0 }}>{error}</p>}
            </>
          )}
        </div>

        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose} disabled={busy}>
            {result ? 'Fechar' : 'Cancelar'}
          </button>
          {!result && (
            <button className="btn primary" disabled={busy || !check?.ok} onClick={() => void submit()}>
              {busy ? 'Movendo…' : 'Mover projeto'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function MoveSummary({ result }: { result: ProjectMoveResult }): JSX.Element {
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <CheckCircle2 size={18} style={{ color: 'var(--ok, #2e7d32)', flexShrink: 0, marginTop: 2 }} />
        <div style={{ fontSize: 13 }}>
          <b>"{result.project.name}" agora está em:</b>
          <p className="mono" style={{ margin: '4px 0 0', fontSize: 12, wordBreak: 'break-all' }}>
            {result.project.root_path}
          </p>
          <p style={{ margin: '6px 0 0', fontSize: 12, color: 'var(--muted)' }}>
            {result.strategy === 'copy' ? 'Copiado entre volumes' : 'Renomeado na mesma unidade'}
            {result.knowledge_bundles > 0 && <> · {result.knowledge_bundles} wiki(s) reapontada(s)</>}
            {result.data_sources_refreshed > 0 && (
              <> · {result.data_sources_refreshed} fonte(s) de dados recarregada(s)</>
            )}
          </p>
        </div>
      </div>
      {result.warnings.length > 0 && (
        <div className="card" style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
          <AlertTriangle size={17} style={{ color: 'var(--warn, #a15c00)', flexShrink: 0, marginTop: 2 }} />
          <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12 }}>
            {result.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
