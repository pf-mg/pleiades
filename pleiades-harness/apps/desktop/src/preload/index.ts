import { contextBridge, ipcRenderer } from 'electron';
import type { HarnessEvent } from '@pleiades/contracts';

/**
 * The only bridge between the sandboxed renderer and the Node backend. The renderer's
 * IpcClient wraps this generic surface into the typed PleiadesClient; in browser-preview
 * mode `window.pleiades` is absent and the renderer uses an in-process mock instead.
 */
const api = {
  invoke<T>(method: string, ...args: unknown[]): Promise<T> {
    return ipcRenderer.invoke('pleiades:invoke', method, args) as Promise<T>;
  },
  selectDirectory(): Promise<string | null> {
    return ipcRenderer.invoke('pleiades:select-directory') as Promise<string | null>;
  },
  onEvent(cb: (event: HarnessEvent) => void): () => void {
    const handler = (_e: unknown, event: HarnessEvent): void => cb(event);
    ipcRenderer.on('pleiades:event', handler);
    return () => ipcRenderer.removeListener('pleiades:event', handler);
  },
};

contextBridge.exposeInMainWorld('pleiades', api);

export type PleiadesBridge = typeof api;
