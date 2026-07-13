import { existsSync, statSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, ipcMain, nativeTheme, protocol, session } from 'electron';
import type { Session } from 'electron';
import { APPLET_CSP, APPLET_SCHEME, contentTypeFor, isHtmlPath, resolveAppletFile } from './appletProtocol';

/**
 * F13 Fase 0 — spike do host de applets (docs/feature-f13-applets-governados.md §6, §14).
 *
 * O que este módulo prova:
 *  1. protocolo `pleiades-applet://<applet_id>/<arquivo>` servindo APENAS a pasta do
 *     applet registrado (resolveAppletFile, boundary-checked);
 *  2. webview sandboxed: BrowserWindow com sandbox + contextIsolation + session
 *     própria por applet cuja rede nega tudo que não seja o protocolo do applet;
 *  3. CSP restritiva injetada em toda resposta HTML;
 *  4. preload dedicado ("burro de propósito") expondo `window.pleiades.context.get()`
 *     por IPC — validação toda no main, renderer tratado como hostil;
 *  5. tema herdado via variáveis CSS `--pleiades-*` + atributo data-theme.
 *
 * Fora do spike (Fases 1+): manifesto, workspace.*, infer, tools.run, storage, gates.
 */

const here = fileURLToPath(new URL('.', import.meta.url));

/** Applets que o protocolo enxerga: id → pasta raiz do pacote. Registro explícito, fail closed. */
const appletRoots = new Map<string, string>();

/** webContents autorizados a falar no canal do bridge, com o applet a que pertencem. */
const bridgeSenders = new Map<number, { appletId: string }>();

/**
 * Subconjunto dos tokens do design system (styles/theme.css) exposto ao applet como
 * `--pleiades-*`. Applets bem-comportados usam as variáveis e ficam com cara nativa.
 */
const THEME_VARS: Record<'light' | 'dark', Record<string, string>> = {
  light: {
    paper: '#f3efe4', panel: '#fbf9f2', 'panel-2': '#f6f2e7', raise: '#fffdf7',
    ink: '#1b2620', 'ink-soft': '#3a463e', muted: '#6a766c', faint: '#9aa298',
    line: '#d9d0bd', 'line-soft': '#e6dfce',
    green: '#1d6f52', 'green-ink': '#0d3d2c', blue: '#2f5f93', violet: '#6a4d9c',
    amber: '#b9751a', terracotta: '#b1543a', red: '#a4342b', 'on-accent': '#fbf7ec',
    'font-ui': "'Hanken Grotesk', 'Avenir Next', system-ui, sans-serif",
    'font-mono': "'JetBrains Mono', ui-monospace, Menlo, monospace",
    'r-sm': '7px', 'r-md': '10px', 'r-lg': '14px',
  },
  dark: {
    paper: '#14181a', panel: '#1a2022', 'panel-2': '#1e2528', raise: '#222a2d',
    ink: '#e9ead8', 'ink-soft': '#cdd0c0', muted: '#8e978c', faint: '#69716a',
    line: '#313a3b', 'line-soft': '#2a3233',
    green: '#58b78c', 'green-ink': '#9fe0c0', blue: '#6fa3da', violet: '#ab8fe0',
    amber: '#e0a153', terracotta: '#e08a6c', red: '#e07a6e', 'on-accent': '#0d1512',
    'font-ui': "'Hanken Grotesk', 'Avenir Next', system-ui, sans-serif",
    'font-mono': "'JetBrains Mono', ui-monospace, Menlo, monospace",
    'r-sm': '7px', 'r-md': '10px', 'r-lg': '14px',
  },
};

function themeCss(theme: 'light' | 'dark'): string {
  const vars = Object.entries(THEME_VARS[theme])
    .map(([k, v]) => `--pleiades-${k}: ${v};`)
    .join(' ');
  return `:root { ${vars} }`;
}

/**
 * Deve rodar ANTES de app.whenReady: dá ao esquema semântica de origem padrão
 * (necessário para 'self' na CSP funcionar) sem fetch API nem CORS.
 */
export function registerAppletSchemePrivileges(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: APPLET_SCHEME,
      privileges: { standard: true, secure: true, supportFetchAPI: false, corsEnabled: false },
    },
  ]);
}

/** Handler do protocolo: serve só arquivos da pasta do applet, com CSP em HTML. */
async function handleAppletRequest(request: Request): Promise<Response> {
  const url = new URL(request.url);
  // Com scheme "standard", o host da URL é o applet_id (sempre lowercase).
  const rootDir = appletRoots.get(url.hostname);
  if (!rootDir) return new Response('applet não registrado', { status: 404 });

  const filePath = resolveAppletFile(rootDir, url.pathname);
  if (!filePath || !existsSync(filePath) || !statSync(filePath).isFile()) {
    return new Response('não encontrado', { status: 404 });
  }

  const body = await readFile(filePath);
  const headers: Record<string, string> = {
    'content-type': contentTypeFor(filePath),
    'x-content-type-options': 'nosniff',
  };
  if (isHtmlPath(filePath)) headers['content-security-policy'] = APPLET_CSP;
  return new Response(body, { status: 200, headers });
}

/** Session por applet (partition in-memory), com rede negada fora do protocolo. */
function appletSession(appletId: string): Session {
  const ses = session.fromPartition(`applet:${appletId}`);
  if (!ses.protocol.isProtocolHandled(APPLET_SCHEME)) {
    ses.protocol.handle(APPLET_SCHEME, handleAppletRequest);
    // Defesa em profundidade além da CSP: qualquer request cujo esquema não seja o do
    // applet (http, https, ws, file, devtools à parte) é cancelado na session.
    ses.webRequest.onBeforeRequest((details, callback) => {
      callback({ cancel: !details.url.startsWith(`${APPLET_SCHEME}://`) });
    });
    ses.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  }
  return ses;
}

function appletPreloadPath(): string {
  return resolve(here, '../preload/applet.js');
}

/** Abre um applet registrado numa janela sandboxed ("sala de vidro"). */
export function openAppletWindow(appletId: string, entry: string, parent?: BrowserWindow): BrowserWindow {
  if (!appletRoots.has(appletId)) throw new Error(`applet não registrado: ${appletId}`);
  const theme: 'light' | 'dark' = nativeTheme.shouldUseDarkColors ? 'dark' : 'light';

  const win = new BrowserWindow({
    width: 980,
    height: 720,
    parent,
    // Topmost SÓ no spike (conveniência de validação). Não levar para a Fase 1:
    // os gates verdadeiros renderizam na janela principal (§3.5) e uma janela de
    // applet always-on-top poderia cobri-los (A4/A9) — no MVP o applet ocupa a
    // área principal, sem janela própria (§16.8).
    alwaysOnTop: true,
    title: `Applet — ${appletId} (spike F13)`,
    backgroundColor: theme === 'dark' ? '#14181a' : '#f4f1e8',
    webPreferences: {
      preload: appletPreloadPath(),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      session: appletSession(appletId),
      webSecurity: true,
    },
  });

  const wcId = win.webContents.id;
  bridgeSenders.set(wcId, { appletId });
  win.on('closed', () => bridgeSenders.delete(wcId));

  // Nenhuma navegação para fora do próprio applet, nem janelas novas.
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, target) => {
    if (!target.startsWith(`${APPLET_SCHEME}://${appletId}/`)) event.preventDefault();
  });

  // Tema herdado (F13 §6.5): variáveis + data-theme, injetados pelo host.
  win.webContents.on('dom-ready', () => {
    void win.webContents.insertCSS(themeCss(theme));
    void win.webContents.executeJavaScript(
      `document.documentElement.dataset.theme = ${JSON.stringify(theme)};`,
      true,
    );
  });

  void win.loadURL(`${APPLET_SCHEME}://${appletId}/${entry.replace(/^\/+/, '')}`);
  return win;
}

/**
 * Canal do bridge (F13 §7/§9): o preload só serializa; TODA validação acontece aqui.
 * No spike só existe `context.get`; qualquer outra coisa → erro estruturado (fail closed).
 */
function registerBridgeIpc(): void {
  ipcMain.handle('applet-bridge:call', (event, payload: unknown) => {
    const sender = bridgeSenders.get(event.sender.id);
    if (!sender) {
      return { ok: false, error: { code: 'PERMISSION_DENIED', message: 'origem não é um applet registrado' } };
    }
    const method = (payload as { method?: unknown } | null)?.method;
    if (method === 'context.get') {
      return {
        ok: true,
        value: {
          applet: { id: sender.appletId, name: sender.appletId, version: '0.0.0-spike' },
          project: { id: 'spike', name: 'Spike F13 (sem projeto)', sigilo_profile: 'local_strict' },
          theme: nativeTheme.shouldUseDarkColors ? 'dark' : 'light',
          locale: 'pt-BR',
          capabilities: { filesystem: 'none', inference: false, tools: [] },
        },
      };
    }
    return { ok: false, error: { code: 'METHOD_NOT_FOUND', message: `método desconhecido: ${String(method)}` } };
  });
}

/** Localiza o applet de teste embutido (dev: apps/desktop/resources; empacotado: Resources). */
function spikeAppletDir(): string | null {
  const candidates = [
    process.resourcesPath ? join(process.resourcesPath, 'applets', 'spike-teste') : null,
    join(here, '..', '..', 'resources', 'applets', 'spike-teste'),
    join(app.getAppPath(), 'resources', 'applets', 'spike-teste'),
  ].filter((p): p is string => !!p);
  return candidates.find((p) => existsSync(join(p, 'applet', 'index.html'))) ?? null;
}

/**
 * Registra o IPC do spike e, com PLEIADES_APPLET_SPIKE=1, abre o applet de teste ao
 * iniciar. Chamar depois de app.whenReady.
 */
export function registerAppletSpike(getMainWindow?: () => BrowserWindow | undefined): void {
  registerBridgeIpc();

  ipcMain.handle('pleiades:applet-spike-open', () => {
    const dir = spikeAppletDir();
    if (!dir) return { ok: false, error: 'applet de teste não encontrado (resources/applets/spike-teste)' };
    appletRoots.set('spike-teste', dir);
    openAppletWindow('spike-teste', 'applet/index.html', getMainWindow?.());
    return { ok: true, error: null };
  });

  if (process.env.PLEIADES_APPLET_SPIKE === '1') {
    const dir = spikeAppletDir();
    if (dir) {
      appletRoots.set('spike-teste', dir);
      openAppletWindow('spike-teste', 'applet/index.html');
    } else {
      console.warn('[applet-spike] resources/applets/spike-teste não encontrado');
    }
  }
}
