import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, ipcMain, nativeTheme, protocol, session } from 'electron';
import type { Session } from 'electron';
import type { AppletSessionInfo, AuditEvent, Project, ToolPackage } from '@pleiades/contracts';
import { APPLET_LIMITS } from '@pleiades/contracts';
import { listWorkspaceFiles, readMention } from '@pleiades/project-store/fs-workspace';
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
const bridgeSenders = new Map<number, { appletId: string; sessionToken?: string }>();

/* ────────────────────────────────────────────────────────────────────────────
 * F13 Fase 1 — sessões de uso governadas (bridge de leitura + storage)
 * ──────────────────────────────────────────────────────────────────────────── */

interface AppletUseSession {
  token: string;
  pkg: ToolPackage;
  project: Project;
  capabilities: AppletSessionInfo['capabilities'];
  win: BrowserWindow;
}

/** Sessões de uso ativas, por token (delimitam aprovações "até fechar" — F13 §9). */
const useSessions = new Map<string, AppletUseSession>();

type AuditFn = (kind: string, summary: string, severity?: AuditEvent['severity']) => void;
let auditFn: AuditFn = () => {};

function bridgeError(code: string, message: string): { ok: false; error: { code: string; message: string } } {
  return { ok: false, error: { code, message } };
}

/* Armazenamento próprio do applet (F13 §7.5): chave/valor pequeno, escopado por
 * projeto + applet, com quota do manifesto (teto global em APPLET_LIMITS). Persistido
 * em userData/applet-storage.json — alvo SQLite depois, como todo o resto. */
function storageFilePath(): string {
  return join(app.getPath('userData'), 'applet-storage.json');
}
function loadAppletStorage(): Record<string, Record<string, unknown>> {
  try {
    return JSON.parse(readFileSync(storageFilePath(), 'utf8')) as Record<string, Record<string, unknown>>;
  } catch {
    return {};
  }
}
function saveAppletStorage(data: Record<string, Record<string, unknown>>): void {
  const file = storageFilePath();
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, JSON.stringify(data));
}
function storageBucketKey(s: AppletUseSession): string {
  return `${s.project.project_id}:${s.pkg.tool_package_id}`;
}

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
export function openAppletWindow(
  appletId: string,
  entry: string,
  parent?: BrowserWindow,
  opts: { alwaysOnTop?: boolean } = {},
): BrowserWindow {
  if (!appletRoots.has(appletId)) throw new Error(`applet não registrado: ${appletId}`);
  const theme: 'light' | 'dark' = nativeTheme.shouldUseDarkColors ? 'dark' : 'light';

  const win = new BrowserWindow({
    width: 980,
    height: 720,
    parent,
    // Topmost SÓ no spike (conveniência de validação). Applets governados nunca:
    // os gates verdadeiros renderizam na janela principal (§3.5) e uma janela de
    // applet always-on-top poderia cobri-los (A4/A9).
    alwaysOnTop: opts.alwaysOnTop ?? false,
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
      return bridgeError('PERMISSION_DENIED', 'origem não é um applet registrado');
    }
    const method = (payload as { method?: unknown } | null)?.method;
    const args = (payload as { args?: unknown } | null)?.args;

    const useSession = sender.sessionToken ? useSessions.get(sender.sessionToken) : undefined;
    if (useSession) return handleGovernedCall(useSession, method, args);

    // Sem sessão de uso = janela do spike (Fase 0): só context.get, com stub.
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
    return bridgeError('METHOD_NOT_FOUND', `método desconhecido: ${String(method)}`);
  });
}

/** Bridge v1 de leitura (F13 §7, Fase 1). Fail closed: tudo que não está aqui, erro. */
function handleGovernedCall(s: AppletUseSession, method: unknown, args: unknown): unknown {
  const a = (args ?? {}) as Record<string, unknown>;
  switch (method) {
    case 'context.get':
      return {
        ok: true,
        value: {
          applet: {
            id: s.pkg.tool_package_id,
            name: s.pkg.manifest.name,
            version: s.pkg.version,
          },
          project: {
            id: s.project.project_id,
            name: s.project.name,
            sigilo_profile: s.project.secrecy_profile,
          },
          theme: nativeTheme.shouldUseDarkColors ? 'dark' : 'light',
          locale: 'pt-BR',
          capabilities: s.capabilities,
        },
      };

    case 'workspace.list': {
      if (s.capabilities.filesystem === 'none') {
        auditFn('applet_denied', `Applet ${s.pkg.name}: workspace.list negado (filesystem: none)`, 'warning');
        return bridgeError('PERMISSION_DENIED', 'este applet não declara acesso ao workspace');
      }
      try {
        return { ok: true, value: listWorkspaceFiles(s.project.root_path) };
      } catch (err) {
        return bridgeError('WORKSPACE_ERROR', (err as Error).message);
      }
    }

    case 'workspace.read': {
      if (s.capabilities.filesystem === 'none') {
        auditFn('applet_denied', `Applet ${s.pkg.name}: workspace.read negado (filesystem: none)`, 'warning');
        return bridgeError('PERMISSION_DENIED', 'este applet não declara acesso ao workspace');
      }
      const rel = a.path;
      if (typeof rel !== 'string' || !rel.trim() || rel.includes('\0')) {
        return bridgeError('INVALID_ARGS', 'workspace.read exige { path: string }');
      }
      const res = readMention(s.project.root_path, rel, APPLET_LIMITS.workspace_read_max_mb * 1024 * 1024);
      if (!res.ok) {
        const fora = res.reason === 'fora do workspace';
        if (fora) {
          auditFn('applet_denied', `Applet ${s.pkg.name}: leitura fora do workspace bloqueada (${rel})`, 'warning');
        }
        return bridgeError(fora ? 'OUT_OF_WORKSPACE' : 'READ_ERROR', res.reason ?? 'falha na leitura');
      }
      return { ok: true, value: { path: res.relative_path, text: res.text, truncated: res.truncated } };
    }

    case 'storage.get': {
      if (typeof a.key !== 'string') return bridgeError('INVALID_ARGS', 'storage.get exige { key: string }');
      const bucket = loadAppletStorage()[storageBucketKey(s)] ?? {};
      return { ok: true, value: bucket[a.key] ?? null };
    }
    case 'storage.set': {
      if (typeof a.key !== 'string') return bridgeError('INVALID_ARGS', 'storage.set exige { key: string }');
      const data = loadAppletStorage();
      const key = storageBucketKey(s);
      const bucket = { ...(data[key] ?? {}), [a.key]: a.value ?? null };
      const quotaKb = s.pkg.manifest.applet?.storage_quota_kb ?? APPLET_LIMITS.storage_quota_default_kb;
      if (JSON.stringify(bucket).length > quotaKb * 1024) {
        return bridgeError('QUOTA_EXCEEDED', `storage do applet excede a quota de ${quotaKb} KB`);
      }
      data[key] = bucket;
      saveAppletStorage(data);
      return { ok: true, value: undefined };
    }
    case 'storage.keys': {
      const bucket = loadAppletStorage()[storageBucketKey(s)] ?? {};
      return { ok: true, value: Object.keys(bucket) };
    }

    default:
      return bridgeError('METHOD_NOT_FOUND', `método desconhecido: ${String(method)}`);
  }
}

/* ────────────────────────────────────────────────────────────────────────────
 * F13 Fase 1 — abertura/fechamento governados (chamados pelo realBackend)
 * ──────────────────────────────────────────────────────────────────────────── */

export function setAppletAudit(fn: AuditFn): void {
  auditFn = fn;
}

/** Host da URL do protocolo: derivado do nome do pacote (hostnames não têm '_'). */
function protocolHostFor(pkg: ToolPackage): string {
  return pkg.manifest.name.replace(/_/g, '-');
}

/**
 * Abre um applet instalado numa sessão de uso governada. Capabilities resolvidas pelo
 * mais restritivo: no MVP de leitura, filesystem vem do manifesto, inferência e tools
 * ficam fechadas (entram na Fase 2 com gates).
 */
export function openGovernedApplet(pkg: ToolPackage, project: Project): AppletSessionInfo {
  const face = pkg.manifest.applet;
  if (!face) throw new Error(`o pacote ${pkg.name} não tem face applet`);
  const entryFile = join(pkg.install_path, face.entry);
  if (!existsSync(entryFile)) {
    throw new Error(`entrada do applet não encontrada: ${face.entry}`);
  }

  const host = protocolHostFor(pkg);
  appletRoots.set(host, pkg.install_path);

  const token = `apuse_${randomUUID()}`;
  const capabilities: AppletSessionInfo['capabilities'] = {
    filesystem: pkg.manifest.permissions.filesystem,
    inference: false, // Fase 2 (gate de primeira chamada + rate limit)
    tools: [], // Fase 2 (interseção manifesto ∩ habilitadas na thread)
  };

  const win = openAppletWindow(host, face.entry);
  win.setTitle(`${pkg.title} — applet governado`);
  const wcId = win.webContents.id;
  bridgeSenders.set(wcId, { appletId: host, sessionToken: token });

  const s: AppletUseSession = { token, pkg, project, capabilities, win };
  useSessions.set(token, s);
  win.on('closed', () => {
    if (useSessions.delete(token)) {
      auditFn('applet_close', `Applet ${pkg.name} fechado (projeto ${project.name})`);
    }
  });

  auditFn(
    'applet_open',
    `Applet ${pkg.name} v${pkg.version} aberto no projeto ${project.name} ` +
      `(filesystem: ${capabilities.filesystem}, hash ${pkg.hash ? pkg.hash.slice(0, 12) : 'n/d'})`,
  );

  return {
    session_token: token,
    applet: { tool_package_id: pkg.tool_package_id, name: pkg.name, title: pkg.title, version: pkg.version },
    capabilities,
  };
}

/** Encerra a sessão de uso (fecha a janela se ainda estiver aberta). */
export function closeGovernedApplet(sessionToken: string): void {
  const s = useSessions.get(sessionToken);
  if (!s) return;
  useSessions.delete(sessionToken);
  auditFn('applet_close', `Applet ${s.pkg.name} fechado (projeto ${s.project.name})`);
  if (!s.win.isDestroyed()) s.win.close();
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
    openAppletWindow('spike-teste', 'applet/index.html', getMainWindow?.(), { alwaysOnTop: true });
    return { ok: true, error: null };
  });

  if (process.env.PLEIADES_APPLET_SPIKE === '1') {
    const dir = spikeAppletDir();
    if (dir) {
      appletRoots.set('spike-teste', dir);
      openAppletWindow('spike-teste', 'applet/index.html', undefined, { alwaysOnTop: true });
    } else {
      console.warn('[applet-spike] resources/applets/spike-teste não encontrado');
    }
  }
}
