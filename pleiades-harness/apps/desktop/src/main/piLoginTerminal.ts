/**
 * piLoginTerminal — embedded interactive terminal for Pi's OAuth `/login` (embedded-pi-spec.md §2.6, B2).
 *
 * Pi's `/login` flow is TUI-only (raw mode), so we spawn the embedded Pi inside a real PTY
 * (node-pty) and stream it to an xterm.js terminal in the renderer. The user runs `/login`,
 * picks a subscription/provider, the system browser opens for OAuth, and Pi writes the
 * resulting token into the isolated auth.json (PI_CODING_AGENT_DIR) — same isolation as the
 * rest of the embedded Pi. This is the interim solution until login is fully automated.
 *
 * Native module note: node-pty ships N-API prebuilds (ABI-stable across Node/Electron). The
 * darwin `spawn-helper` must keep its executable bit after packaging — see electron-builder.yml.
 */
import { tmpdir } from 'node:os';
import type { IpcMain, WebContents } from 'electron';
import * as pty from 'node-pty';
import { augmentedPath } from './piHarness';
import { resolvePiRuntime } from './piRuntime';

interface PtySession {
  term: pty.IPty;
  webContents: WebContents;
}

const sessions = new Map<string, PtySession>();
let seq = 0;

/** Wire the PTY-login IPC channels onto the given ipcMain. Call once at startup. */
export function registerPiLoginTerminalIpc(ipcMain: IpcMain): void {
  ipcMain.handle('pleiades:pty-start', (event, opts: { cols?: number; rows?: number } = {}) => {
    const id = `pty_${Date.now().toString(36)}_${(seq++).toString(36)}`;
    const rt = resolvePiRuntime();
    const term = pty.spawn(rt.command, [...rt.prefixArgs], {
      name: 'xterm-256color',
      cols: clampDim(opts.cols, 100),
      rows: clampDim(opts.rows, 30),
      cwd: tmpdir(),
      env: { ...process.env, ...rt.env, PATH: augmentedPath(), TERM: 'xterm-256color' } as Record<string, string>,
    });
    const wc = event.sender;
    sessions.set(id, { term, webContents: wc });

    term.onData((data) => {
      if (!wc.isDestroyed()) wc.send('pleiades:pty-data', { id, data });
    });
    term.onExit(({ exitCode }) => {
      sessions.delete(id);
      if (!wc.isDestroyed()) wc.send('pleiades:pty-exit', { id, exitCode });
    });
    // Clean up if the window goes away while a session is live.
    wc.once('destroyed', () => killSession(id));
    return { id };
  });

  ipcMain.on('pleiades:pty-input', (_e, { id, data }: { id: string; data: string }) => {
    sessions.get(id)?.term.write(data);
  });

  ipcMain.on('pleiades:pty-resize', (_e, { id, cols, rows }: { id: string; cols: number; rows: number }) => {
    try {
      sessions.get(id)?.term.resize(clampDim(cols, 100), clampDim(rows, 30));
    } catch {
      /* resize can race with exit — ignore */
    }
  });

  ipcMain.handle('pleiades:pty-kill', (_e, { id }: { id: string }) => {
    killSession(id);
  });
}

function killSession(id: string): void {
  const session = sessions.get(id);
  if (!session) return;
  sessions.delete(id);
  try {
    session.term.kill();
  } catch {
    /* already gone */
  }
}

function clampDim(value: number | undefined, fallback: number): number {
  if (!Number.isFinite(value) || (value as number) < 1) return fallback;
  return Math.min(500, Math.round(value as number));
}
