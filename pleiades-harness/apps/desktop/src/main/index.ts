import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron';
import type { HarnessEvent } from '@pleiades/contracts';
import type { OpenDialogOptions } from 'electron';
import type { Backend } from '@shared/backend';
import { createRealBackend } from './realBackend';

const dir = fileURLToPath(new URL('.', import.meta.url));

/**
 * Promise-returning surface of the backend exposed over IPC. Streaming is delivered
 * separately via `pleiades:event` (see backend.tapEvents → webContents.send).
 */
const INVOKABLE = [
  'getSystemStatus', 'listModels', 'refreshModels', 'listProjects', 'createProject', 'getGitState',
  'listWorkspaceFiles', 'listSessions', 'getSession', 'createSession', 'updateSession',
  'deleteSession', 'getMessages', 'sendMessage', 'listSkillPackages', 'listAuditEvents',
  'resolvePermission', 'resolveDiff',
] as const;

function registerIpc(backend: Backend): void {
  ipcMain.handle('pleiades:invoke', async (_e, method: string, args: unknown[]) => {
    if (!(INVOKABLE as readonly string[]).includes(method)) {
      throw new Error(`method not invokable over IPC: ${method}`);
    }
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    return (backend as any)[method](...args);
  });

  ipcMain.handle('pleiades:select-directory', async (event) => {
    const owner = BrowserWindow.fromWebContents(event.sender);
    const options: OpenDialogOptions = {
      title: 'Escolher pasta do projeto',
      properties: ['openDirectory', 'createDirectory'],
    };
    const result = owner
      ? await dialog.showOpenDialog(owner, options)
      : await dialog.showOpenDialog(options);
    return result.canceled ? null : result.filePaths[0] ?? null;
  });
}

function createWindow(backend: Backend): void {
  const win = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1040,
    minHeight: 680,
    show: false,
    backgroundColor: '#f4f1e8',
    titleBarStyle: 'hiddenInset',
    trafficLightPosition: { x: 18, y: 22 },
    webPreferences: {
      preload: resolve(dir, '../preload/index.js'),
      sandbox: false,
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  // Forward harness events to this renderer (RF-008 event translation → UI).
  const off = backend.tapEvents((e: HarnessEvent) => {
    if (!win.isDestroyed()) win.webContents.send('pleiades:event', e);
  });
  win.on('closed', off);

  win.once('ready-to-show', () => win.show());
  win.webContents.setWindowOpenHandler(({ url }) => {
    void shell.openExternal(url);
    return { action: 'deny' };
  });

  if (process.env.ELECTRON_RENDERER_URL) {
    void win.loadURL(process.env.ELECTRON_RENDERER_URL);
  } else {
    void win.loadFile(resolve(dir, '../renderer/index.html'));
  }
}

app.whenReady().then(() => {
  const backend = createRealBackend();
  registerIpc(backend);
  createWindow(backend);

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow(backend);
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
