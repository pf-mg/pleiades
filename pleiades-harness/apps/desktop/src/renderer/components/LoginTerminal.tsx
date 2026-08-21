/**
 * LoginTerminal — embedded xterm.js terminal that runs the embedded Pi interactively so the
 * user can complete Pi's OAuth `/login` flow inside Pleiades (embedded-pi-spec.md §2.6, B2).
 *
 * The PTY lives in the main process (piLoginTerminal.ts); here we just render it and pipe
 * keystrokes/resizes back. Only available in the Electron shell (needs the preload bridge).
 */
import { useEffect, useRef } from 'react';
import { FitAddon } from '@xterm/addon-fit';
import { Terminal } from '@xterm/xterm';
import '@xterm/xterm/css/xterm.css';
import { X } from 'lucide-react';

export function LoginTerminal({ onClose }: { onClose: () => void }): JSX.Element {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const bridge = window.pleiades;
    const host = hostRef.current;
    if (!bridge?.pty || !host) return;

    // xterm quer cores concretas, não `var()`. Lemos os tokens do tema para que o terminal
    // acompanhe claro/escuro em vez de ficar preso a um fundo fixo.
    const token = (name: string, fallback: string): string =>
      getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

    const term = new Terminal({
      fontFamily: token('--font-mono', 'ui-monospace, monospace'),
      fontSize: 13,
      cursorBlink: true,
      theme: {
        background: token('--term-bg', '#0e1418'),
        foreground: token('--term-fg', '#dee7ea'),
        cursor: token('--accent', '#45bad2'),
      },
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(host);
    fit.fit();

    let sessionId: string | null = null;
    let disposed = false;

    const offData = bridge.pty.onData((id, data) => {
      if (id === sessionId) term.write(data);
    });
    const offExit = bridge.pty.onExit((id) => {
      if (id === sessionId) term.write('\r\n\x1b[2m[sessão encerrada — feche para voltar]\x1b[0m\r\n');
    });

    void bridge.pty
      .start({ cols: term.cols, rows: term.rows })
      .then(({ id }) => {
        if (disposed) {
          void bridge.pty?.kill(id);
          return;
        }
        sessionId = id;
        term.onData((data) => bridge.pty?.input(id, data));
        term.focus();
      })
      .catch((err: unknown) => {
        const msg = err instanceof Error ? err.message : String(err);
        term.write(`\x1b[31mNão foi possível iniciar o Pi no terminal:\x1b[0m\r\n${msg}\r\n`);
      });

    const onResize = (): void => {
      try {
        fit.fit();
        if (sessionId) bridge.pty?.resize(sessionId, term.cols, term.rows);
      } catch {
        /* ignore transient resize errors */
      }
    };
    window.addEventListener('resize', onResize);

    return () => {
      disposed = true;
      window.removeEventListener('resize', onResize);
      offData();
      offExit();
      if (sessionId) void bridge.pty?.kill(sessionId);
      term.dispose();
    };
  }, []);

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(900px, 92vw)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="row-between" style={{ marginBottom: 10 }}>
          <div>
            <strong style={{ fontSize: 15 }}>Login OAuth do Pi (terminal)</strong>
            <p style={{ color: 'var(--muted)', fontSize: 12, margin: '4px 0 0' }}>
              Digite <span className="mono">/login</span> e siga o fluxo. O navegador abre para autenticar; o
              token fica no Pi embarcado isolado (~/.pleiades/pi-home/agent).
            </p>
          </div>
          <button className="btn ghost" onClick={onClose} aria-label="Fechar">
            <X size={16} />
          </button>
        </div>
        <div
          ref={hostRef}
          style={{ height: 460, background: 'var(--term-bg)', borderRadius: 'var(--r-sm)', padding: 8, overflow: 'hidden' }}
        />
      </div>
    </div>
  );
}
