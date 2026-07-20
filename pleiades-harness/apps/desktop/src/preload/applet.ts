import { contextBridge, ipcRenderer } from 'electron';

/**
 * F13 Fase 0 — preload do applet ("sala de vidro"). Burro de propósito: só serializa a
 * chamada e repassa por IPC ao main. TODA validação, política, gate e auditoria vivem
 * no main (appletHost.ts) — este renderer é considerado hostil por padrão.
 *
 * v1 do bridge no spike: apenas `context.get()`. workspace/infer/tools/storage entram
 * nas Fases 1–2 (docs/feature-f13-applets-governados.md §7, §14).
 */

interface BridgeResult {
  ok: boolean;
  value?: unknown;
  error?: { code: string; message: string };
}

async function call(method: string, args?: unknown): Promise<unknown> {
  const res = (await ipcRenderer.invoke('applet-bridge:call', { method, args })) as BridgeResult;
  if (!res.ok) {
    const err = new Error(res.error?.message ?? 'erro do bridge') as Error & { code?: string };
    err.code = res.error?.code ?? 'BRIDGE_ERROR';
    throw err;
  }
  return res.value;
}

contextBridge.exposeInMainWorld('pleiades', {
  context: {
    get: () => call('context.get'),
  },
  // Bridge v1 de leitura (Fase 1). O preload não decide nada: capabilities, boundary,
  // quota e auditoria são aplicados no main; aqui só repassamos.
  workspace: {
    list: () => call('workspace.list'),
    read: (path: string) => call('workspace.read', { path }),
    readBinary: (path: string) => call('workspace.readBinary', { path }),
    write: (path: string, content: string) => call('workspace.write', { path, content }),
  },
  infer: (req: unknown) => call('infer', req),
  tools: {
    run: (name: string, args: unknown) => call('tools.run', { name, args }),
  },
  storage: {
    get: (key: string) => call('storage.get', { key }),
    set: (key: string, value: unknown) => call('storage.set', { key, value }),
    keys: () => call('storage.keys'),
  },
});
