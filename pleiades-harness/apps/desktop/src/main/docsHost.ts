import { existsSync, statSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, Menu, protocol, session, shell } from 'electron';
import type { MenuItemConstructorOptions } from 'electron';
// Reuso deliberado do resolvedor do protocolo de applets: é uma checagem de fronteira
// genérica (nada específico de applet) e já tem suíte própria em appletProtocol.test.ts.
// Uma segunda cópia da lógica seria uma segunda superfície de path traversal para manter.
import { contentTypeFor, isHtmlPath, resolveAppletFile as resolveWithinRoot } from './appletProtocol';

/**
 * Ajuda embutida: serve o site estático gerado a partir de `docs/diataxis/` (MkDocs
 * Material, ver mkdocs.yml e o README) numa janela própria.
 *
 * Por que um protocolo em vez de `file://`: sob `file://` o conteúdo renderiza, mas a
 * busca morre — o worker de busca do Material não pode ser criado a partir dessa
 * origem. Um esquema standard+secure dá uma origem real, e a busca funciona.
 *
 * A janela não tem preload nem bridge: a documentação é conteúdo, não um applet. Ela
 * não precisa falar com o harness, então não recebe nenhum canal para isso.
 */

export const DOCS_SCHEME = 'pleiades-docs';

/** Host fixo da URL. O esquema serve uma única raiz — não há múltiplos bundles. */
const DOCS_HOST = 'help';

/**
 * CSP da ajuda. Mais permissiva que a de applets em dois pontos, ambos necessários e
 * ambos locais: `worker-src` (o worker de busca) e `connect-src` (o worker busca
 * `search/search_index.json`). `connect-src 'self'` mantém a rede externa negada.
 *
 * `unsafe-inline` em script: o Material emite um bloco inline com a configuração da
 * página. Em estilo: ele injeta estilos inline ao alternar tema e ao posicionar o TOC.
 */
const DOCS_CSP = [
  "default-src 'none'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "worker-src 'self'",
].join('; ');

const here = fileURLToPath(new URL('.', import.meta.url));

let docsWindow: BrowserWindow | null = null;

/**
 * Raiz do site em disco.
 *
 * Empacotado: `Resources/docs`, via extraResources (mesmo padrão do Pi embutido).
 * Dev: `pleiades-harness/dist-docs`, quatro níveis acima de `apps/desktop/out/main`.
 */
export function docsRoot(): string {
  return app.isPackaged
    ? join(process.resourcesPath, 'docs')
    : resolve(here, '../../../../dist-docs');
}

/** O site foi gerado? Em dev é comum não ter rodado `npm run docs:build` ainda. */
export function docsAvailable(): boolean {
  const index = join(docsRoot(), 'index.html');
  return existsSync(index) && statSync(index).isFile();
}

/** Precisa rodar ANTES de app.whenReady — privilégios de esquema são imutáveis depois. */
export function registerDocsSchemePrivileges(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: DOCS_SCHEME,
      // supportFetchAPI + corsEnabled: sem eles o worker de busca não consegue
      // buscar o índice e a busca fica silenciosamente vazia.
      privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true },
    },
  ]);
}

async function handleDocsRequest(request: Request): Promise<Response> {
  const url = new URL(request.url);
  if (url.hostname !== DOCS_HOST) return new Response('host desconhecido', { status: 404 });

  const root = docsRoot();
  // Raiz da URL → página inicial. Como o build usa `use_directory_urls: false`, este é
  // o único caso de índice implícito: todo link interno já aponta para um .html.
  const pathname = url.pathname === '' || url.pathname === '/' ? '/index.html' : url.pathname;

  const filePath = resolveWithinRoot(root, pathname);
  if (!filePath || !existsSync(filePath) || !statSync(filePath).isFile()) {
    return new Response('não encontrado', { status: 404 });
  }

  const body = await readFile(filePath);
  const headers: Record<string, string> = {
    'content-type': contentTypeFor(filePath),
    'x-content-type-options': 'nosniff',
  };
  if (isHtmlPath(filePath)) headers['content-security-policy'] = DOCS_CSP;
  return new Response(body, { status: 200, headers });
}

/** Session isolada da ajuda: nada sai para a rede, defesa em profundidade além da CSP. */
function docsSession() {
  const ses = session.fromPartition(`persist:${DOCS_SCHEME}`);
  if (!ses.protocol.isProtocolHandled(DOCS_SCHEME)) {
    ses.protocol.handle(DOCS_SCHEME, handleDocsRequest);
    ses.webRequest.onBeforeRequest((details, callback) => {
      callback({ cancel: !details.url.startsWith(`${DOCS_SCHEME}://`) });
    });
    ses.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  }
  return ses;
}

/**
 * Abre (ou foca) a janela da ajuda. `page` permite ajuda contextual no futuro —
 * por exemplo `guias/trabalho-cotidiano/revisar-e-aprovar-diffs.html`.
 */
export function openDocsWindow(page?: string): BrowserWindow | null {
  if (!docsAvailable()) {
    return null;
  }

  if (docsWindow && !docsWindow.isDestroyed()) {
    docsWindow.show();
    docsWindow.focus();
    if (page) void docsWindow.loadURL(`${DOCS_SCHEME}://${DOCS_HOST}/${page.replace(/^\/+/, '')}`);
    return docsWindow;
  }

  const win = new BrowserWindow({
    width: 1180,
    height: 860,
    minWidth: 480,
    minHeight: 520,
    show: false,
    title: 'Documentação do PLEIADES',
    backgroundColor: '#ffffff',
    webPreferences: {
      session: docsSession(),
      // Sem preload: a documentação é conteúdo e não tem nada a pedir ao harness.
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
    },
  });

  // Links externos (diataxis.fr, o rodapé do Material) vão para o navegador do SO em
  // vez de serem bloqueados em silêncio — bloquear pareceria um link quebrado.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) void shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(`${DOCS_SCHEME}://`)) {
      event.preventDefault();
      if (/^https?:\/\//.test(url)) void shell.openExternal(url);
    }
  });

  win.once('ready-to-show', () => win.show());
  win.on('closed', () => {
    docsWindow = null;
  });

  void win.loadURL(`${DOCS_SCHEME}://${DOCS_HOST}/${(page ?? 'index.html').replace(/^\/+/, '')}`);
  docsWindow = win;
  return win;
}

/**
 * Menu da aplicação com um item de Ajuda.
 *
 * O app não definia menu próprio até aqui, usando o padrão do Electron. O template
 * abaixo reconstrói esse padrão pelos mesmos `role`s embutidos e só acrescenta a
 * Ajuda — nada do comportamento anterior se perde.
 */
export function registerDocsMenu(): void {
  const template: MenuItemConstructorOptions[] = [
    ...(process.platform === 'darwin'
      ? ([{ role: 'appMenu' }] as MenuItemConstructorOptions[])
      : []),
    { role: 'fileMenu' },
    { role: 'editMenu' },
    { role: 'viewMenu' },
    { role: 'windowMenu' },
    {
      role: 'help',
      submenu: [
        {
          label: 'Documentação do PLEIADES',
          accelerator: process.platform === 'darwin' ? 'Cmd+?' : 'F1',
          click: () => {
            openDocsWindow();
          },
        },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}
