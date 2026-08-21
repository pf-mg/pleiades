import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { dirname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, dialog, ipcMain, nativeTheme, protocol, session } from 'electron';
import type { Session } from 'electron';
import type { AppletSessionInfo, AuditEvent, Project, ToolPackage } from '@pleiades/contracts';
import { APPLET_LIMITS } from '@pleiades/contracts';
import { listWorkspaceFiles, readMention, readWorkspaceBinary, writeWorkspaceFile, resolveRoot } from '@pleiades/project-store/fs-workspace';
import { APPLET_CSP, APPLET_SCHEME, contentTypeFor, diffStat, isBridgeMethod, isHtmlPath, parseBridgeArgs, resolveAppletFile } from './appletProtocol';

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
/** Árvore verificada vinda do cache Pack v2, exposta só na origem sandboxed do applet. */
const appletManagedEntries = new Map<string, { root: string; entry: string }>();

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
  /** Fase 2 — aprovações "até fechar o applet" (F13 §16.3): escrita por arquivo. */
  writeGrants: Set<string>;
  /** Fase 2 — gate de inferência aprovado nesta sessão de uso? */
  inferApproved: boolean;
  /** Timestamps (ms) das chamadas de inferência, para o rate limit por minuto. */
  inferTimes: number[];
  /** Fase 2 — grants de rede por tool (espelha sessionNetworkGrants da F7 Fase 3). */
  networkGrants: Set<string>;
  /** Ferramentas F7 invocáveis: uses_tools ∩ habilitadas no projeto (resolvido ao abrir). */
  tools: Map<string, ToolPackage>;
}

/** Sessões de uso ativas, por token (delimitam aprovações "até fechar" — F13 §9). */
const useSessions = new Map<string, AppletUseSession>();

type AuditFn = (
  kind: string,
  summary: string,
  severity?: AuditEvent['severity'],
  /** F17 Fase 1 — todo evento de applet pertence ao projeto em que ele foi aberto. */
  scope?: { project_id?: string | null; session_id?: string | null },
) => void;
let auditFn: AuditFn = () => {};

/** Inferência local governada, injetada pelo realBackend (rota resolvida pela política). */
type InferFn = (
  project: Project,
  req: { system?: string; messages: { role: 'user' | 'assistant'; content: string }[] },
) => Promise<{ text: string; route: string; model: string }>;
let inferFn: InferFn | null = null;
export function setAppletInfer(fn: InferFn): void {
  inferFn = fn;
}

/** Janela do harness onde os gates renderizam — NUNCA a janela do applet (§3.5). */
function harnessWindow(s: AppletUseSession): BrowserWindow | undefined {
  return BrowserWindow.getAllWindows().find((w) => !w.isDestroyed() && w !== s.win);
}

/**
 * Gate nativo do harness (Fase 2): diálogo modal na janela principal, fora da sala de
 * vidro. A unificação com a UI de gates da conversa (cards com diff completo) é
 * polimento da Fase 3 — o invariante §8.2.5 (gate fora da webview) vale desde já.
 */
async function askGate(
  s: AppletUseSession,
  opts: { title: string; message: string; detail: string; sessionLabel?: string },
): Promise<'once' | 'session' | 'deny'> {
  const parent = harnessWindow(s);
  const buttons = ['Negar', 'Permitir uma vez'];
  if (opts.sessionLabel) buttons.push(opts.sessionLabel);
  const result = parent
    ? await dialog.showMessageBox(parent, {
        type: 'warning',
        title: opts.title,
        message: opts.message,
        detail: opts.detail,
        buttons,
        defaultId: 0,
        cancelId: 0,
        noLink: true,
      })
    : { response: 0 };
  return result.response === 2 ? 'session' : result.response === 1 ? 'once' : 'deny';
}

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
 *
 * Mantido em sincronia manual com theme.css — é o preço de o applet rodar num
 * `BrowserView` isolado, sem acesso ao CSS do renderer. Ao mexer na paleta lá,
 * mexa aqui. Os nomes antigos (`green`, `blue`, `terracotta`, `amber`, `red`,
 * `paper`) continuam publicados como apelidos para não quebrar applets já escritos;
 * apontam para os valores novos, então esses applets mudam de cor junto com o app.
 */
const THEME_VARS: Record<'light' | 'dark', Record<string, string>> = {
  light: {
    ground: '#e8ecee', panel: '#f5f8f9', 'panel-2': '#dde4e7', raise: '#ffffff',
    ink: '#0f181c', 'ink-soft': '#33454c', muted: '#4e6169', faint: '#74858c',
    line: '#c6d0d4', 'line-soft': '#d7dee1',
    accent: '#0b6d82', 'accent-ink': '#064e5e',
    'zone-inst': '#3b4cb8', 'zone-ext': '#8e5a0c',
    warn: '#8e5a0c', danger: '#a33228', ok: '#0a7154', change: '#5b47a8',
    'on-accent': '#f2f7f8',
    'font-ui': "'IBM Plex Sans Variable', 'IBM Plex Sans', system-ui, sans-serif",
    'font-display': "'IBM Plex Sans Condensed', system-ui, sans-serif",
    'font-mono': "'IBM Plex Mono', ui-monospace, Menlo, monospace",
    'r-sm': '3px', 'r-md': '4px', 'r-lg': '6px',
    // apelidos legados
    paper: '#e8ecee', green: '#0b6d82', 'green-ink': '#064e5e', blue: '#3b4cb8',
    violet: '#5b47a8', amber: '#8e5a0c', terracotta: '#8e5a0c', red: '#a33228',
  },
  dark: {
    ground: '#0e1418', panel: '#161e23', 'panel-2': '#1d272c', raise: '#212c32',
    ink: '#dee7ea', 'ink-soft': '#b1c0c6', muted: '#7c8f96', faint: '#5d6e75',
    line: '#2a363c', 'line-soft': '#222c31',
    accent: '#45bad2', 'accent-ink': '#9fe2f0',
    'zone-inst': '#8b9aea', 'zone-ext': '#dfa352',
    warn: '#dfa352', danger: '#e67d6c', ok: '#4fc79e', change: '#a99ae8',
    'on-accent': '#08161a',
    'font-ui': "'IBM Plex Sans Variable', 'IBM Plex Sans', system-ui, sans-serif",
    'font-display': "'IBM Plex Sans Condensed', system-ui, sans-serif",
    'font-mono': "'IBM Plex Mono', ui-monospace, Menlo, monospace",
    'r-sm': '3px', 'r-md': '4px', 'r-lg': '6px',
    // apelidos legados
    paper: '#0e1418', green: '#45bad2', 'green-ink': '#9fe2f0', blue: '#8b9aea',
    violet: '#a99ae8', amber: '#dfa352', terracotta: '#dfa352', red: '#e67d6c',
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

  const managed = appletManagedEntries.get(url.hostname);
  const managedPrefix = '/__managed_entry__/';
  const filePath = managed && url.pathname.startsWith(managedPrefix)
    ? resolveAppletFile(managed.root, url.pathname.slice(managedPrefix.length))
    : resolveAppletFile(rootDir, url.pathname);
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
      // blob: é local ao próprio renderer (mídia montada a partir do bridge);
      // rede de verdade (http/https/ws/file) segue negada.
      const ok = details.url.startsWith(`${APPLET_SCHEME}://`) || details.url.startsWith('blob:');
      callback({ cancel: !ok });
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

/** Bridge v1 (F13 §7). Fail closed: tudo que não está aqui, erro estruturado. */
async function handleGovernedCall(s: AppletUseSession, method: unknown, args: unknown): Promise<unknown> {
  // Fase 3 — validação zod por método (fail closed) ANTES de tocar qualquer recurso.
  if (!isBridgeMethod(method)) {
    return bridgeError('METHOD_NOT_FOUND', `método desconhecido: ${String(method)}`);
  }
  const validated = parseBridgeArgs(method, args);
  if (!validated.ok) return bridgeError('INVALID_ARGS', validated.message);
  const a = validated.args;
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
        auditFn('applet_denied', `Applet ${s.pkg.name}: workspace.list negado (filesystem: none)`, 'warning', { project_id: s.project.project_id });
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
        auditFn('applet_denied', `Applet ${s.pkg.name}: workspace.read negado (filesystem: none)`, 'warning', { project_id: s.project.project_id });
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
          auditFn('applet_denied', `Applet ${s.pkg.name}: leitura fora do workspace bloqueada (${rel})`, 'warning', { project_id: s.project.project_id });
        }
        return bridgeError(fora ? 'OUT_OF_WORKSPACE' : 'READ_ERROR', res.reason ?? 'falha na leitura');
      }
      return { ok: true, value: { path: res.relative_path, text: res.text, truncated: res.truncated } };
    }

    /* Leitura binária (mídia): mesma capability e boundary do read textual; conteúdo
     * volta em base64 e o applet exibe via blob: (CSP permite img/media blob:). */
    case 'workspace.readBinary': {
      if (s.capabilities.filesystem === 'none') {
        auditFn('applet_denied', `Applet ${s.pkg.name}: workspace.readBinary negado (filesystem: none)`, 'warning', { project_id: s.project.project_id });
        return bridgeError('PERMISSION_DENIED', 'este applet não declara acesso ao workspace');
      }
      const rel = a.path as string;
      const res = readWorkspaceBinary(s.project.root_path, rel, APPLET_LIMITS.workspace_read_max_mb * 1024 * 1024);
      if (!res.ok) {
        const fora = res.reason === 'fora do workspace';
        if (fora) {
          auditFn('applet_denied', `Applet ${s.pkg.name}: leitura fora do workspace bloqueada (${rel})`, 'warning', { project_id: s.project.project_id });
        }
        return bridgeError(fora ? 'OUT_OF_WORKSPACE' : 'READ_ERROR', res.reason ?? 'falha na leitura');
      }
      return { ok: true, value: { path: res.relative_path, base64: res.base64, size_bytes: res.size_bytes } };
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

    /* ── Fase 2 — escrita gated com aprovação por arquivo+applet+sessão (§7.2) ── */
    case 'workspace.write': {
      if (s.capabilities.filesystem !== 'workspace_write') {
        auditFn('applet_denied', `Applet ${s.pkg.name}: workspace.write negado (manifesto: ${s.capabilities.filesystem})`, 'warning', { project_id: s.project.project_id });
        return bridgeError('PERMISSION_DENIED', 'este applet não declara workspace_write');
      }
      const rel = a.path;
      const content = a.content;
      if (typeof rel !== 'string' || !rel.trim() || rel.includes('\0') || typeof content !== 'string') {
        return bridgeError('INVALID_ARGS', 'workspace.write exige { path: string, content: string }');
      }
      const before = readMention(s.project.root_path, rel, APPLET_LIMITS.workspace_read_max_mb * 1024 * 1024);
      const stat = diffStat(before.ok ? before.text : '', content);
      if (!s.writeGrants.has(rel)) {
        const answer = await askGate(s, {
          title: 'Applet quer gravar arquivo',
          message: `O applet "${s.pkg.title}" quer gravar ${rel}`,
          detail: `Projeto: ${s.project.name}\nMudança: ${stat}${before.ok ? '' : '\n(arquivo novo)'}\n\nO gate é do harness — o applet não consegue desenhar este diálogo.`,
          sessionLabel: 'Permitir neste arquivo até fechar o applet',
        });
        if (answer === 'deny') {
          auditFn('applet_write_denied', `Applet ${s.pkg.name}: escrita em ${rel} NEGADA pelo usuário`, 'notice', { project_id: s.project.project_id });
          return bridgeError('PERMISSION_DENIED', 'o usuário negou a escrita');
        }
        if (answer === 'session') s.writeGrants.add(rel);
      }
      try {
        writeWorkspaceFile(s.project.root_path, rel, content);
      } catch (err) {
        auditFn('applet_denied', `Applet ${s.pkg.name}: escrita bloqueada (${(err as Error).message})`, 'warning', { project_id: s.project.project_id });
        return bridgeError('OUT_OF_WORKSPACE', (err as Error).message);
      }
      auditFn('applet_write', `Applet ${s.pkg.name} gravou ${rel} (${stat})`, 'notice', { project_id: s.project.project_id });
      return { ok: true, value: { path: rel, diff_stat: stat } };
    }

    /* ── Fase 2 — inferência governada (§7.3): gate na 1ª chamada + rate limit ── */
    case 'infer': {
      if (!s.capabilities.inference || !s.pkg.manifest.applet?.inference) {
        return bridgeError('PERMISSION_DENIED', 'este applet não declara inferência no manifesto');
      }
      if (!inferFn) return bridgeError('ROUTE_UNAVAILABLE', 'inferência indisponível neste harness');
      const messages = a.messages;
      if (!Array.isArray(messages) || messages.length === 0) {
        return bridgeError('INVALID_ARGS', 'infer exige { messages: [{role, content}] }');
      }
      const limit = Math.min(
        s.pkg.manifest.applet.inference.max_calls_per_minute,
        APPLET_LIMITS.inference_max_calls_per_minute,
      );
      const now = Date.now();
      s.inferTimes = s.inferTimes.filter((t) => now - t < 60_000);
      if (s.inferTimes.length >= limit) {
        return bridgeError('RATE_LIMITED', `limite de ${limit} chamadas/min atingido`);
      }
      if (!s.inferApproved) {
        const answer = await askGate(s, {
          title: 'Applet quer usar IA',
          message: `O applet "${s.pkg.title}" quer usar inferência`,
          detail: `Propósito declarado: ${s.pkg.manifest.applet.inference.purpose}\nProjeto: ${s.project.name} (perfil ${s.project.secrecy_profile})\nRota: resolvida pela política do projeto (local).\nVale até fechar o applet, com teto de ${limit} chamadas/min.`,
          sessionLabel: 'Permitir até fechar o applet',
        });
        if (answer === 'deny') {
          auditFn('applet_infer_denied', `Applet ${s.pkg.name}: inferência NEGADA pelo usuário`, 'notice', { project_id: s.project.project_id });
          return bridgeError('PERMISSION_DENIED', 'o usuário negou o uso de IA');
        }
        s.inferApproved = answer === 'session';
      }
      s.inferTimes.push(now);
      try {
        const req = {
          system: typeof a.system === 'string' ? a.system : undefined,
          messages: (messages as { role: string; content: string }[])
            .filter((m) => (m.role === 'user' || m.role === 'assistant') && typeof m.content === 'string')
            .map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content })),
        };
        const started = Date.now();
        const out = await inferFn(s.project, req);
        auditFn(
          'applet_infer',
          `Applet ${s.pkg.name}: inferência via ${out.route}/${out.model} ` +
            `(${req.messages.reduce((n, m) => n + m.content.length, 0)}→${out.text.length} chars, ${Date.now() - started}ms)`,
          'info',
          { project_id: s.project.project_id },
        );
        return { ok: true, value: { text: out.text, route: out.route, model: out.model } };
      } catch (err) {
        return bridgeError('INFER_ERROR', (err as Error).message);
      }
    }

    /* ── Fase 2 — tools.run (§7.4): interseção de habilitação + gates da tool ── */
    case 'tools.run': {
      const name = a.name;
      if (typeof name !== 'string' || !s.capabilities.tools.includes(name)) {
        auditFn('applet_denied', `Applet ${s.pkg.name}: tools.run('${String(name)}') fora da interseção habilitada`, 'warning', { project_id: s.project.project_id });
        return bridgeError('TOOL_NOT_ENABLED', `ferramenta não habilitada para este applet: ${String(name)}`);
      }
      const tool = s.tools.get(name);
      if (!tool?.manifest.execution) return bridgeError('TOOL_NOT_ENABLED', 'ferramenta sem face executável');
      const params = (a.args ?? {}) as Record<string, unknown>;
      if (typeof params !== 'object' || Array.isArray(params)) {
        return bridgeError('INVALID_ARGS', 'tools.run exige { name, args: object }');
      }
      const schema = tool.manifest.parameters as { required?: string[] };
      for (const req of schema.required ?? []) {
        if (!(req in params)) return bridgeError('INVALID_ARGS', `argumento obrigatório ausente: ${req}`);
      }
      // Os gates da PRÓPRIA tool valem (o applet não lava permissão): escrita a cada
      // chamada; rede uma vez por sessão de uso (espelha sessionNetworkGrants F7 F3).
      if (tool.manifest.permissions.filesystem === 'workspace_write') {
        const answer = await askGate(s, {
          title: 'Ferramenta quer escrever no workspace',
          message: `"${tool.title}" (chamada pelo applet ${s.pkg.title}) pode escrever no workspace`,
          detail: `Permissão workspace_write declarada no manifesto de ${tool.name}.`,
        });
        if (answer === 'deny') {
          auditFn('applet_tool_denied', `Applet ${s.pkg.name}: escrita da tool ${tool.name} negada`, 'notice', { project_id: s.project.project_id });
          return bridgeError('PERMISSION_DENIED', 'o usuário negou a escrita da ferramenta');
        }
      }
      if (tool.manifest.permissions.network && !s.networkGrants.has(tool.name)) {
        const answer = await askGate(s, {
          title: 'Ferramenta quer acessar a rede',
          message: `"${tool.title}" (chamada pelo applet ${s.pkg.title}) quer acessar a rede`,
          detail: `Permissão network declarada no manifesto de ${tool.name}.`,
          sessionLabel: 'Permitir até fechar o applet',
        });
        if (answer === 'deny') {
          auditFn('applet_tool_denied', `Applet ${s.pkg.name}: rede da tool ${tool.name} negada`, 'notice', { project_id: s.project.project_id });
          return bridgeError('PERMISSION_DENIED', 'o usuário negou o acesso à rede');
        }
        if (answer === 'session') s.networkGrants.add(tool.name);
      }
      try {
        const started = Date.now();
        const result = await runToolSubprocess(tool, params, resolveRoot(s.project.root_path));
        auditFn('applet_tool_run', `Applet ${s.pkg.name} executou ${tool.name} (${Date.now() - started}ms)`, 'notice', { project_id: s.project.project_id });
        return { ok: true, value: { result } };
      } catch (err) {
        auditFn('applet_tool_error', `Applet ${s.pkg.name}: ${tool.name} falhou — ${(err as Error).message}`, 'warning', { project_id: s.project.project_id });
        return bridgeError('TOOL_ERROR', (err as Error).message);
      }
    }

    default:
      return bridgeError('METHOD_NOT_FOUND', `método desconhecido: ${String(method)}`);
  }
}

/* ────────────────────────────────────────────────────────────────────────────
 * F13 Fase 1 — abertura/fechamento governados (chamados pelo realBackend)
 * ──────────────────────────────────────────────────────────────────────────── */

/**
 * Executor de tool para o bridge (Fase 2) — mesma semântica do shim F7
 * (pleiadesToolsExtension.executeSubprocess): path_arguments boundary-checked,
 * tokens do command resolvidos na pasta da tool, ambiente mínimo, args via stdin.
 */
async function runToolSubprocess(
  tool: ToolPackage,
  params: Record<string, unknown>,
  workspaceRoot: string,
): Promise<unknown> {
  const exec = tool.manifest.execution!;
  if (exec.kind !== 'subprocess') throw new Error("execution.kind 'http' é reservado");
  for (const argName of exec.path_arguments) {
    const value = params[argName];
    if (typeof value !== 'string' || !value) continue;
    const cleaned = value.startsWith('@') ? value.slice(1) : value;
    const target = resolve(workspaceRoot, cleaned);
    // path.sep, não '/': em Windows resolve() devolve '\' e a comparação com '/'
    // bloquearia TODO caminho relativo (falso positivo de fora-do-workspace).
    if (target !== workspaceRoot && !target.startsWith(workspaceRoot + sep)) {
      throw new Error(`Caminho fora do workspace bloqueado: ${value}`);
    }
    if (cleaned !== value) params[argName] = cleaned;
  }
  const [program, ...rest] = exec.command;
  if (!program) throw new Error('Manifesto sem comando executável.');
  const argv = rest.map((token) => {
    const inToolDir = join(tool.install_path, token);
    return existsSync(inToolDir) ? inToolDir : token;
  });
  return new Promise((resolvePromise, reject) => {
    const child = spawn(program, argv, {
      cwd: workspaceRoot,
      env: {
        PATH: process.env.PATH ?? '',
        HOME: process.env.HOME ?? '',
        LANG: process.env.LANG ?? '',
        TMPDIR: process.env.TMPDIR ?? '',
      },
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    let stdout = '';
    let stderr = '';
    let settled = false;
    const finish = (fn: () => void): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      fn();
    };
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      finish(() => reject(new Error(`Ferramenta "${tool.name}" excedeu ${exec.timeout_seconds}s.`)));
    }, Math.max(1, exec.timeout_seconds) * 1000);
    child.stdout.on('data', (c: Buffer) => { stdout += c.toString(); });
    child.stderr.on('data', (c: Buffer) => { stderr += c.toString(); });
    child.on('error', (err: Error) => finish(() => reject(new Error(`Não foi possível executar "${program}": ${err.message}`))));
    child.on('close', (code: number | null) => {
      finish(() => {
        if (code !== 0) {
          reject(new Error(`Ferramenta "${tool.name}" falhou (exit ${code ?? '?'}): ${stderr.slice(-500) || 'sem stderr'}`));
          return;
        }
        const text = stdout.trim();
        if (exec.output === 'json') {
          try {
            resolvePromise(JSON.parse(text));
          } catch {
            reject(new Error(`Saída não é JSON válido: ${text.slice(0, 200)}`));
          }
        } else {
          resolvePromise(text);
        }
      });
    });
    try {
      child.stdin.write(JSON.stringify({ arguments: params, workspace_root: workspaceRoot, config: {} }));
      child.stdin.end();
    } catch (err) {
      child.kill('SIGKILL');
      finish(() => reject(new Error(`Falha ao enviar argumentos: ${(err as Error).message}`)));
    }
  });
}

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
export function openGovernedApplet(
  pkg: ToolPackage,
  project: Project,
  availableTools: ToolPackage[] = [],
  resolveManaged: (
    dependencyId: string,
    executable: string,
  ) => { root: string; entry: string } | null = () => null,
): AppletSessionInfo {
  const face = pkg.manifest.applet;
  if (!face) throw new Error(`o pacote ${pkg.name} não tem face applet`);
  const entryFile = join(pkg.install_path, face.entry);
  if (!existsSync(entryFile)) {
    throw new Error(`entrada do applet não encontrada: ${face.entry}`);
  }

  const host = protocolHostFor(pkg);
  appletRoots.set(host, pkg.install_path);
  // Uma versão nova sem managed_entry não herda por acidente a árvore registrada pela
  // versão anterior do mesmo applet.
  appletManagedEntries.delete(host);
  let effectiveEntry = face.entry;
  if (face.managed_entry) {
    const managed = resolveManaged(face.managed_entry.dependency_id, face.managed_entry.executable);
    if (!managed) {
      throw new Error(
        `entrada gerenciada ${face.managed_entry.dependency_id}.${face.managed_entry.executable} não está ativa neste Workspace`,
      );
    }
    appletManagedEntries.set(host, managed);
    const rel = managed.entry.slice(managed.root.length).replace(/^[/\\]+/, '').replace(/\\/g, '/');
    effectiveEntry = `__managed_entry__/${rel.split('/').map(encodeURIComponent).join('/')}`;
  }

  const token = `apuse_${randomUUID()}`;
  // Interseção uses_tools ∩ habilitadas (calculada pelo realBackend) — §7.4.
  const usable = availableTools.filter(
    (t) => face.uses_tools.includes(t.manifest.name) && t.enabled && t.manifest.execution?.kind === 'subprocess',
  );
  const capabilities: AppletSessionInfo['capabilities'] = {
    filesystem: pkg.manifest.permissions.filesystem,
    inference: !!face.inference && !!inferFn,
    tools: usable.map((t) => t.manifest.name),
  };

  const win = openAppletWindow(host, effectiveEntry);
  win.setTitle(`${pkg.title} — applet governado`);
  const wcId = win.webContents.id;
  bridgeSenders.set(wcId, { appletId: host, sessionToken: token });

  const s: AppletUseSession = {
    token, pkg, project, capabilities, win,
    writeGrants: new Set(), inferApproved: false, inferTimes: [],
    networkGrants: new Set(), tools: new Map(usable.map((t) => [t.manifest.name, t])),
  };
  useSessions.set(token, s);
  win.on('closed', () => {
    if (useSessions.delete(token)) {
      auditFn('applet_close', `Applet ${pkg.name} fechado (projeto ${project.name})`, 'info', {
        project_id: project.project_id,
      });
    }
  });

  auditFn(
    'applet_open',
    `Applet ${pkg.name} v${pkg.version} aberto no projeto ${project.name} ` +
      `(filesystem: ${capabilities.filesystem}, hash ${pkg.hash ? pkg.hash.slice(0, 12) : 'n/d'})`,
    'info',
    { project_id: project.project_id },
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
  auditFn('applet_close', `Applet ${s.pkg.name} fechado (projeto ${s.project.name})`, 'info', {
    project_id: s.project.project_id,
  });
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
