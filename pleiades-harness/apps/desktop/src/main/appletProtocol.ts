import { isAbsolute, normalize, relative, resolve, sep } from 'node:path';

/**
 * F13 Fase 0 — parte pura do protocolo `pleiades-applet://` (sem dependência de
 * Electron, para teste unitário). O handler real vive em appletHost.ts.
 *
 * Uma URL `pleiades-applet://<applet_id>/<caminho>` só pode servir arquivos contidos
 * na pasta do applet instalado — mesma lógica boundary-checked do fs-workspace.ts.
 */

export const APPLET_SCHEME = 'pleiades-applet';

/**
 * CSP injetada em toda resposta HTML (F13 §6.3): scripts/estilos só do próprio pacote
 * (inline permitido para applets de arquivo único), imagens locais, nenhuma conexão
 * de rede — fetch/XHR/WebSocket morrem aqui, além do bloqueio da session.
 */
export const APPLET_CSP = [
  "default-src 'none'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "connect-src 'none'",
].join('; ');

const CONTENT_TYPES: Record<string, string> = {
  '.html': 'text/html; charset=utf-8',
  '.htm': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.woff2': 'font/woff2',
};

export function contentTypeFor(filePath: string): string {
  const dot = filePath.lastIndexOf('.');
  const ext = dot >= 0 ? filePath.slice(dot).toLowerCase() : '';
  return CONTENT_TYPES[ext] ?? 'application/octet-stream';
}

export function isHtmlPath(filePath: string): boolean {
  const lower = filePath.toLowerCase();
  return lower.endsWith('.html') || lower.endsWith('.htm');
}

/**
 * Resolve o pathname de uma URL do protocolo para um arquivo DENTRO de `rootDir`.
 * Fail closed: qualquer tentativa de escape (`..`, caminho absoluto, byte nulo,
 * encoding malicioso) retorna null — o handler responde 404 sem tocar o disco.
 */
export function resolveAppletFile(rootDir: string, urlPathname: string): string | null {
  let decoded: string;
  try {
    decoded = decodeURIComponent(urlPathname);
  } catch {
    return null; // percent-encoding inválido
  }
  if (!decoded || decoded.includes('\0')) return null;

  // Normaliza separadores; rejeita backslash para não depender de semântica Windows.
  if (decoded.includes('\\')) return null;

  const clean = normalize(decoded.replace(/^\/+/, ''));
  if (!clean || clean === '.' || isAbsolute(clean) || clean.split(sep).includes('..')) {
    return null;
  }

  const base = resolve(rootDir);
  const target = resolve(base, clean);
  const rel = relative(base, target);
  if (rel === '' || rel.startsWith('..') || isAbsolute(rel)) return null;

  return target;
}
