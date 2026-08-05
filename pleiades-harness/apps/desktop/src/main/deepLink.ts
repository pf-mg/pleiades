/**
 * Deep link `pleiades://` (F2 fase 3 — `docs/feature-f2-biblioteca-de-prompts.md` §6).
 *
 * Reproduz o mecanismo dos links de demonstração do LeIA Hub: um link numa página
 * de intranet, num POP ou num slide abre o PLEIADES já com o formulário do template
 * preenchido. As invariantes de segurança vivem em `parseTemplateDeepLink` /
 * `applyDeepLinkValues` (contracts); aqui cuidamos só do transporte.
 *
 * Entrega ao renderer em duas etapas para não perder link em cold start:
 * o link fica guardado aqui e a UI o *drena* com `consumeDeepLink()` — na montagem
 * e a cada aviso. O evento empurrado não carrega payload, só cutuca a UI, então não
 * existe corrida entre "janela existe" e "renderer montou".
 */
import path from 'node:path';
import { app, BrowserWindow, type IpcMain } from 'electron';
import { DEEP_LINK_SCHEME, parseTemplateDeepLink, type TemplateDeepLink } from '@pleiades/contracts';

type AuditFn = (
  kind: string,
  summary: string,
  severity?: 'info' | 'notice' | 'warning',
  /** F17 Fase 1 — paridade com o applet host; deep link ainda não carrega escopo. */
  scope?: { project_id?: string | null; session_id?: string | null },
) => void;

let pending: TemplateDeepLink | null = null;
let audit: AuditFn | null = null;

/** Ligado pelo realBackend, que é quem tem o store (mesmo padrão de setAppletAudit). */
export function setDeepLinkAudit(fn: AuditFn): void {
  audit = fn;
}

/** Primeiro argumento de linha de comando que seja um link nosso (Windows/Linux). */
export function firstDeepLinkArg(argv: string[]): string | undefined {
  return argv.find((a) => a.startsWith(`${DEEP_LINK_SCHEME}://`));
}

function focusMainWindow(): void {
  const win = BrowserWindow.getAllWindows()[0];
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function handleRaw(raw: string | undefined): void {
  if (!raw) return;
  const link = parseTemplateDeepLink(raw);
  if (!link) {
    // Link malformado é evento de segurança: alguém mandou algo que não é a rota.
    audit?.('deeplink.reject', `Deep link ignorado (rota ou formato inválido): ${raw.slice(0, 120)}`, 'warning');
    return;
  }
  pending = link;
  focusMainWindow();
  const win = BrowserWindow.getAllWindows()[0];
  if (win && !win.isDestroyed()) win.webContents.send('pleiades:deep-link');
}

/** Registra o esquema, os dois caminhos de entrega do SO e o canal de drenagem. */
export function registerDeepLinks(ipcMain: IpcMain): void {
  // Em dev o executável é o Electron genérico: registrar sem apontar binário +
  // script faria o SO associar `pleiades://` ao Electron, não ao PLEIADES.
  if (process.defaultApp) {
    const script = process.argv[1];
    if (script) app.setAsDefaultProtocolClient(DEEP_LINK_SCHEME, process.execPath, [path.resolve(script)]);
  } else {
    app.setAsDefaultProtocolClient(DEEP_LINK_SCHEME);
  }

  // macOS entrega por evento, com o app já rodando ou recém-aberto.
  app.on('open-url', (event, url) => {
    event.preventDefault();
    handleRaw(url);
  });

  // Windows/Linux relançam o app com o link no argv; o lock de instância única
  // (main/index.ts) converte esse relance neste evento.
  app.on('second-instance', (_event, argv) => handleRaw(firstDeepLinkArg(argv)));

  // Cold start no Windows/Linux: o link já está no argv desta instância.
  handleRaw(firstDeepLinkArg(process.argv));

  ipcMain.handle('pleiades:consume-deep-link', () => {
    const link = pending;
    pending = null;
    if (link) {
      audit?.('deeplink.open', `Deep link abriu o template ${link.template_id} para preenchimento`, 'info');
    }
    return link;
  });
}
