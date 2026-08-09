import { existsSync } from 'node:fs';
import { homedir } from 'node:os';
import { extname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron';
import type { HarnessEvent } from '@pleiades/contracts';
import type { OpenDialogOptions } from 'electron';
import type { Backend } from '@shared/backend';
import { isManagedResourcePath } from '@pleiades/project-store/json-store';
import { createRealBackend } from './realBackend';
import { registerPiLoginTerminalIpc } from './piLoginTerminal';
import { registerAppletSchemePrivileges, registerAppletSpike } from './appletHost';
import { registerDeepLinks } from './deepLink';
import { docsAvailable, openDocsWindow, registerDocsMenu, registerDocsSchemePrivileges } from './docsHost';

const dir = fileURLToPath(new URL('.', import.meta.url));

// Em dev o binário é o Electron genérico; setName corrige o nome em diálogos,
// notificações e userData. O rótulo "Electron" na barra de menu do macOS só
// muda no app empacotado (productName no electron-builder.yml).
app.setName('PLEIADES LeIA Hub');

// Windows só exibe notificações (F6 fase 3) de apps com AppUserModelId definido, e ele
// precisa bater com o appId do electron-builder — sem isso o Action Center as descarta.
if (process.platform === 'win32') app.setAppUserModelId('dev.pleiades.harness');

// Ícone do Dock em dev (macOS). No app empacotado, o ícone vem de build/icon.icns.
const devDockIcon = resolve(dir, '../../build/icon.png');
if (process.platform === 'darwin' && existsSync(devDockIcon)) {
  app.whenReady().then(() => app.dock?.setIcon(devDockIcon));
}

// F13 Fase 0 — precisa rodar antes de app.whenReady (privilégios de esquema).
registerAppletSchemePrivileges();
// Ajuda embutida — mesma restrição: privilégios de esquema antes do whenReady.
registerDocsSchemePrivileges();

/**
 * Promise-returning surface of the backend exposed over IPC. Streaming is delivered
 * separately via `pleiades:event` (see backend.tapEvents → webContents.send).
 *
 * **Esta lista é a única porta do renderer para o backend.** Um método que exista no
 * `realBackend` e não esteja aqui funciona no `preview:web` — que chama o mock direto, sem
 * IPC — e falha só no Electron, com `method not invokable over IPC`. Foi assim que
 * `updateSkillPackage` (F18), `estimateProjectBundle` (F17) e os 11 métodos de Workspace
 * (F19 Fase 1d) chegaram quebrados ao app empacotado. O teste `ipc-invokable.test.ts`
 * compara esta lista com as chamadas do `renderer/client.ts` justamente para fechar essa
 * porta: ao acrescentar um método ao cliente, acrescente-o aqui também.
 */
const INVOKABLE = [
  'getSystemStatus', 'listModels', 'refreshModels', 'checkPiUpdate', 'applyPiUpdate', 'revertPiUpdate', 'checkResourceUpdates', 'getSettings', 'saveSettings', 'setOpenRouterKey', 'setProviderKey', 'saveServerConfig', 'testServerConnection', 'reconnectServer', 'listProviders', 'saveProvider', 'removeProvider', 'testProvider', 'inspectProviderCertificate', 'resumeProvider', 'getGlobalInstructions', 'saveGlobalInstructions', 'getProjectInstructions', 'saveProjectInstructions', 'listProjects', 'createProject', 'updateProject', 'deleteProject', 'inspectProjectMove', 'moveProject', 'getGitState', 'gitInit', 'gitCommit', 'generateMethodAnnex',
  'listWorkspaceFiles', 'searchWorkspaceFiles', 'readWorkspaceFile', 'listSessions', 'getSession', 'createSession', 'updateSession',
  'deleteSession', 'getMessages', 'sendMessage', 'stopGeneration', 'summarizeAndContinue',
  'savePastedImage', 'discardPastedImage', 'readPastedImage', 'importAttachedFiles',
  'deleteMessagesFrom',
  'listPersonas', 'savePersona', 'deletePersona', 'importPersonas',
  'listPromptTemplates', 'savePromptTemplate', 'deletePromptTemplate', 'markTemplateUsed', 'importPromptTemplates',
  'exportResourceBundle', 'previewResourceBundle', 'importResourceBundle',
  'exportProjectBundle', 'previewProjectBundle', 'importProjectBundle', 'estimateProjectBundle',
  'listWorkspaces', 'getActiveWorkspace', 'setActiveWorkspace', 'createWorkspace', 'updateWorkspace',
  'setWorkspaceArchived', 'inspectWorkspaceDeletion', 'deleteWorkspace',
  'copySkillPackageToWorkspace', 'copyToolPackageToWorkspace', 'listPackagePresence',
  'listSkillPackages', 'installSkillPackage', 'updateSkillPackage',
  'setSkillPackageEnabled', 'removeSkillPackage', 'listImportableSkills', 'importSkill',
  'listToolPackages', 'installToolPackage', 'setToolPackageEnabled', 'removeToolPackage', 'checkToolRequirements',
  'getToolConfig', 'setToolConfig',
  'listRoutines', 'saveRoutine', 'deleteRoutine', 'previewBatchInput', 'startBatchRun',
  'listBatchRuns', 'getBatchRun', 'listBatchRunItems', 'stopBatchRun', 'resumeBatchRun',
  'describeDataFile',
  'listKnowledgeBundles', 'listWorkspaceKnowledgeBundles', 'readKnowledgeFile', 'registerKnowledgeBundle', 'removeKnowledgeBundle',
  'proposeKnowledgePageUpdate', 'saveKnowledgePageUpdate',
  'listApplets', 'openApplet', 'closeApplet',
  'listAuditEvents',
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

  ipcMain.handle('pleiades:select-directory', async (event, title: unknown) => {
    const owner = BrowserWindow.fromWebContents(event.sender);
    const options: OpenDialogOptions = {
      title: typeof title === 'string' && title.trim() ? title : 'Escolher pasta do projeto',
      properties: ['openDirectory', 'createDirectory'],
    };
    const result = owner
      ? await dialog.showOpenDialog(owner, options)
      : await dialog.showOpenDialog(options);
    return result.canceled ? null : result.filePaths[0] ?? null;
  });

  ipcMain.handle('pleiades:select-files', async (event) => {
    const owner = BrowserWindow.fromWebContents(event.sender);
    const options: OpenDialogOptions = {
      title: 'Anexar arquivos à conversa',
      properties: ['openFile', 'multiSelections'],
    };
    const result = owner
      ? await dialog.showOpenDialog(owner, options)
      : await dialog.showOpenDialog(options);
    return result.canceled || result.filePaths.length === 0 ? null : result.filePaths;
  });

  // F9 — onde gravar o pacote de recursos. `.zip` produz arquivo único; sem extensão,
  // uma pasta (§6). O usuário escolhe pelo nome que digita, então o diálogo aceita ambos.
  ipcMain.handle('pleiades:select-bundle-destination', async (event, suggestedName: unknown) => {
    const owner = BrowserWindow.fromWebContents(event.sender);
    const options = {
      title: 'Salvar pacote de recursos',
      defaultPath: typeof suggestedName === 'string' && suggestedName ? suggestedName : 'kit-pleiades.zip',
      filters: [
        { name: 'Pacote de recursos (.zip)', extensions: ['zip'] },
        { name: 'Pasta (sem extensão)', extensions: ['*'] },
      ],
      properties: ['createDirectory' as const, 'showOverwriteConfirmation' as const],
    };
    const result = owner
      ? await dialog.showSaveDialog(owner, options)
      : await dialog.showSaveDialog(options);
    return result.canceled ? null : result.filePath ?? null;
  });

  // F9 — escolher o .zip a importar. Bundle em pasta usa `pleiades:select-directory`
  // (Windows e Linux não aceitam um diálogo que seja de arquivo E de pasta ao mesmo
  // tempo, então a UI oferece as duas entradas separadamente).
  ipcMain.handle('pleiades:select-bundle-file', async (event) => {
    const owner = BrowserWindow.fromWebContents(event.sender);
    const options: OpenDialogOptions = {
      title: 'Escolher pacote de recursos (.zip)',
      properties: ['openFile'],
      filters: [{ name: 'Pacote de recursos', extensions: ['zip'] }],
      buttonLabel: 'Abrir pacote',
    };
    const result = owner
      ? await dialog.showOpenDialog(owner, options)
      : await dialog.showOpenDialog(options);
    return result.canceled ? null : result.filePaths[0] ?? null;
  });

  ipcMain.handle(
    'pleiades:workspace-file-action',
    async (_event, rootPath: unknown, relativePath: unknown, action: unknown) => {
      try {
        if (typeof rootPath !== 'string' || typeof relativePath !== 'string') {
          throw new Error('caminho inválido');
        }
        if (action !== 'open' && action !== 'reveal') {
          throw new Error('ação inválida');
        }

        const target = resolveWorkspaceTarget(rootPath, relativePath);
        if (!existsSync(target)) {
          throw new Error('arquivo não encontrado');
        }

        if (action === 'reveal') {
          shell.showItemInFolder(target);
          return { ok: true, error: null };
        }

        if (isBrowserHandledFile(target)) {
          await shell.openExternal(pathToFileURL(target).href);
          return { ok: true, error: null };
        }

        const error = await shell.openPath(target);
        if (!error) return { ok: true, error: null };

        await shell.openExternal(pathToFileURL(target).href);
        return { ok: true, error: null };
      } catch (err) {
        return { ok: false, error: (err as Error).message };
      }
    },
  );

  // Verifica se um arquivo existe dentro do projeto, para decidir se uma referência
  // citada no chat vira link mesmo quando não consta na lista de arquivos carregada.
  ipcMain.handle(
    'pleiades:workspace-file-exists',
    async (_event, rootPath: unknown, relativePath: unknown) => {
      try {
        if (typeof rootPath !== 'string' || typeof relativePath !== 'string') return false;
        return existsSync(resolveWorkspaceTarget(rootPath, relativePath));
      } catch {
        return false;
      }
    },
  );

  // Abre a raiz de um projeto no gerenciador de arquivos do SO (Finder/Explorer/etc).
  ipcMain.handle('pleiades:open-project-folder', async (_e, rootPath: unknown) => {
    try {
      if (typeof rootPath !== 'string' || !rootPath.trim() || rootPath.includes('\0')) {
        throw new Error('caminho inválido');
      }
      const expanded = rootPath.startsWith('~') ? join(homedir(), rootPath.slice(1)) : rootPath;
      const target = resolve(expanded);
      if (!existsSync(target)) {
        throw new Error('pasta não encontrada');
      }
      const error = await shell.openPath(target);
      if (error) throw new Error(error);
      return { ok: true, error: null };
    } catch (err) {
      return { ok: false, error: (err as Error).message };
    }
  });

  // Abre a pasta de uma skill ou ferramenta instalada no gerenciador de arquivos do SO,
  // para edição externa. Só aceita caminhos dentro dos dirs gerenciados do Pi embutido.
  ipcMain.handle('pleiades:open-skill-folder', async (_e, installPath: unknown) => {
    try {
      if (typeof installPath !== 'string' || !installPath.trim() || installPath.includes('\0')) {
        throw new Error('caminho inválido');
      }
      const target = resolve(installPath);
      // F19 §7.2: as pastas gerenciadas passaram a ser por Workspace, então o gate consulta
      // o layout em vez de comparar com duas constantes globais que já não existem.
      if (!isManagedResourcePath(target)) {
        throw new Error('caminho fora das pastas gerenciadas');
      }
      if (!existsSync(target)) {
        throw new Error('pasta não encontrada');
      }
      const error = await shell.openPath(target);
      if (error) throw new Error(error);
      return { ok: true, error: null };
    } catch (err) {
      return { ok: false, error: (err as Error).message };
    }
  });

  // Ajuda embutida. Aceita uma página opcional para ajuda contextual (um botão "?"
  // num painel pode abrir direto o guia daquele assunto). Devolve motivo em vez de
  // lançar: em dev é normal o site ainda não ter sido gerado.
  ipcMain.handle('pleiades:open-docs', async (_e, page: unknown) => {
    if (!docsAvailable()) {
      return { ok: false, error: 'documentação não gerada — rode `npm run docs:build`' };
    }
    const target = typeof page === 'string' && page.trim() && !page.includes('\0') ? page : undefined;
    return { ok: openDocsWindow(target) !== null, error: null };
  });

  registerPiLoginTerminalIpc(ipcMain);
}

function resolveWorkspaceTarget(rootPath: string, relativePath: string): string {
  if (!rootPath.trim() || relativePath.includes('\0')) {
    throw new Error('caminho inválido');
  }

  const expandedRoot = rootPath.startsWith('~') ? join(homedir(), rootPath.slice(1)) : rootPath;
  const base = resolve(expandedRoot);
  // Caminho relativo vazio = a própria raiz do projeto (wiki registrada no projeto inteiro);
  // abrir/revelar a raiz já é possível pelo botão de pasta do projeto.
  if (!relativePath.trim()) return base;
  const target = resolve(base, relativePath);
  const rel = relative(base, target);
  if (rel === '' || rel.startsWith('..') || isAbsolute(rel)) {
    throw new Error('arquivo fora do projeto');
  }

  return target;
}

function isBrowserHandledFile(target: string): boolean {
  return new Set(['.html', '.htm', '.xhtml', '.svg']).has(extname(target).toLowerCase());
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

// Instância única (F2 fase 3): no Windows/Linux o SO entrega um deep link relançando
// o app com a URL no argv. Sem o lock isso abriria uma segunda janela em vez de focar
// a existente — com o lock, o relance vira o evento `second-instance` que deepLink.ts
// escuta. No macOS a entrega é por `open-url` e o lock é apenas higiene.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.whenReady().then(() => {
    const backend = createRealBackend();
    registerIpc(backend);
    registerDeepLinks(ipcMain);
    registerAppletSpike(() => BrowserWindow.getAllWindows()[0]);
    registerDocsMenu();
    createWindow(backend);

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow(backend);
    });
  });
}

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
