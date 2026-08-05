import { contextBridge, ipcRenderer } from 'electron';
import type { HarnessEvent, TemplateDeepLink } from '@pleiades/contracts';

export type WorkspaceFileAction = 'open' | 'reveal';
export interface WorkspaceFileActionResult {
  ok: boolean;
  error: string | null;
}

/**
 * The only bridge between the sandboxed renderer and the Node backend. The renderer's
 * IpcClient wraps this generic surface into the typed PleiadesClient; in browser-preview
 * mode `window.pleiades` is absent and the renderer uses an in-process mock instead.
 */
const api = {
  invoke<T>(method: string, ...args: unknown[]): Promise<T> {
    return ipcRenderer.invoke('pleiades:invoke', method, args) as Promise<T>;
  },
  selectDirectory(title?: string): Promise<string | null> {
    return ipcRenderer.invoke('pleiades:select-directory', title) as Promise<string | null>;
  },
  /** F9 — onde gravar o pacote de recursos (`.zip` ou pasta, pelo nome digitado). */
  selectBundleDestination(suggestedName?: string): Promise<string | null> {
    return ipcRenderer.invoke('pleiades:select-bundle-destination', suggestedName) as Promise<string | null>;
  },
  /** F9 — escolher um pacote `.zip` para importar (pasta usa selectDirectory). */
  selectBundleFile(): Promise<string | null> {
    return ipcRenderer.invoke('pleiades:select-bundle-file') as Promise<string | null>;
  },
  /** Diálogo nativo de arquivos — anexos de conversa avulsa (null = cancelado). */
  selectFiles(): Promise<string[] | null> {
    return ipcRenderer.invoke('pleiades:select-files') as Promise<string[] | null>;
  },
  openWorkspacePath(
    rootPath: string,
    relativePath: string,
    action: WorkspaceFileAction,
  ): Promise<WorkspaceFileActionResult> {
    return ipcRenderer.invoke(
      'pleiades:workspace-file-action',
      rootPath,
      relativePath,
      action,
    ) as Promise<WorkspaceFileActionResult>;
  },
  workspacePathExists(rootPath: string, relativePath: string): Promise<boolean> {
    return ipcRenderer.invoke(
      'pleiades:workspace-file-exists',
      rootPath,
      relativePath,
    ) as Promise<boolean>;
  },
  openSkillFolder(installPath: string): Promise<WorkspaceFileActionResult> {
    return ipcRenderer.invoke('pleiades:open-skill-folder', installPath) as Promise<WorkspaceFileActionResult>;
  },
  openProjectFolder(rootPath: string): Promise<WorkspaceFileActionResult> {
    return ipcRenderer.invoke('pleiades:open-project-folder', rootPath) as Promise<WorkspaceFileActionResult>;
  },
  /**
   * Ajuda embutida numa janela própria (docsHost.ts). `page` é opcional e permite
   * ajuda contextual — ex.: 'guias/trabalho-cotidiano/revisar-e-aprovar-diffs.html'.
   */
  openDocs(page?: string): Promise<WorkspaceFileActionResult> {
    return ipcRenderer.invoke('pleiades:open-docs', page) as Promise<WorkspaceFileActionResult>;
  },
  /** F13 Fase 0 — abre o applet de teste do spike (sala de vidro) numa janela própria. */
  openAppletSpike(): Promise<WorkspaceFileActionResult> {
    return ipcRenderer.invoke('pleiades:applet-spike-open') as Promise<WorkspaceFileActionResult>;
  },
  /**
   * Deep link pendente (F2 fase 3), drenando-o no main. A UI chama na montagem e a
   * cada aviso de `onDeepLink` — o aviso não carrega payload justamente para não
   * haver corrida entre a chegada do link e a montagem do renderer.
   */
  consumeDeepLink(): Promise<TemplateDeepLink | null> {
    return ipcRenderer.invoke('pleiades:consume-deep-link') as Promise<TemplateDeepLink | null>;
  },
  onDeepLink(cb: () => void): () => void {
    const handler = (): void => cb();
    ipcRenderer.on('pleiades:deep-link', handler);
    return () => ipcRenderer.removeListener('pleiades:deep-link', handler);
  },
  onEvent(cb: (event: HarnessEvent) => void): () => void {
    const handler = (_e: unknown, event: HarnessEvent): void => cb(event);
    ipcRenderer.on('pleiades:event', handler);
    return () => ipcRenderer.removeListener('pleiades:event', handler);
  },

  /** Interactive PTY for Pi's OAuth `/login` flow (embedded terminal). */
  pty: {
    start(opts: { cols?: number; rows?: number }): Promise<{ id: string }> {
      return ipcRenderer.invoke('pleiades:pty-start', opts) as Promise<{ id: string }>;
    },
    input(id: string, data: string): void {
      ipcRenderer.send('pleiades:pty-input', { id, data });
    },
    resize(id: string, cols: number, rows: number): void {
      ipcRenderer.send('pleiades:pty-resize', { id, cols, rows });
    },
    kill(id: string): Promise<void> {
      return ipcRenderer.invoke('pleiades:pty-kill', { id }) as Promise<void>;
    },
    onData(cb: (id: string, data: string) => void): () => void {
      const handler = (_e: unknown, payload: { id: string; data: string }): void => cb(payload.id, payload.data);
      ipcRenderer.on('pleiades:pty-data', handler);
      return () => ipcRenderer.removeListener('pleiades:pty-data', handler);
    },
    onExit(cb: (id: string, exitCode: number) => void): () => void {
      const handler = (_e: unknown, payload: { id: string; exitCode: number }): void => cb(payload.id, payload.exitCode);
      ipcRenderer.on('pleiades:pty-exit', handler);
      return () => ipcRenderer.removeListener('pleiades:pty-exit', handler);
    },
  },
};

contextBridge.exposeInMainWorld('pleiades', api);

export type PleiadesBridge = typeof api;
