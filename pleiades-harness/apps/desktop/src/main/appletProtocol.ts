import { isAbsolute, normalize, relative, resolve, sep } from 'node:path';
import { z } from 'zod';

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
  // wasm-unsafe-eval: o pdf.js embarcado em applets usa WebAssembly para decodificar
  // algumas imagens (JPEG2000); segue sem eval de JS e sem rede.
  "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "media-src 'self' data: blob:",
  "font-src 'self' data:",
  "worker-src 'self' blob:",
  // Só a origem pleiades-applet (arquivos locais verificados). A session continua
  // bloqueando http/https/ws/file em profundidade.
  "connect-src 'self'",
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

/* ────────────────────────────────────────────────────────────────────────────
 * F13 Fase 3 — validação zod por método do bridge (§9). Puro: o handler em
 * appletHost.ts valida ANTES de tocar em qualquer recurso; método fora desta
 * tabela → METHOD_NOT_FOUND (fail closed).
 * ──────────────────────────────────────────────────────────────────────────── */

export const BRIDGE_ARG_SCHEMAS = {
  'context.get': z.object({}).strip(),
  'workspace.list': z.object({}).strip(),
  'workspace.read': z.object({ path: z.string().min(1).refine((p) => !p.includes('\0')) }),
  'workspace.readBinary': z.object({ path: z.string().min(1).refine((p) => !p.includes('\0')) }),
  'workspace.write': z.object({
    path: z.string().min(1).refine((p) => !p.includes('\0')),
    content: z.string(),
  }),
  'storage.get': z.object({ key: z.string().min(1) }),
  'storage.set': z.object({ key: z.string().min(1), value: z.unknown() }),
  'storage.keys': z.object({}).strip(),
  infer: z.object({
    system: z.string().optional(),
    messages: z
      .array(z.object({ role: z.enum(['user', 'assistant']), content: z.string() }))
      .min(1),
  }),
  'tools.run': z.object({ name: z.string().regex(/^[a-z0-9_]+$/), args: z.record(z.unknown()).default({}) }),
} as const;

export type BridgeMethod = keyof typeof BRIDGE_ARG_SCHEMAS;

export function isBridgeMethod(method: unknown): method is BridgeMethod {
  // hasOwnProperty, não `in`: '__proto__'/'constructor' vêm da cadeia de protótipos
  // e NÃO são métodos do bridge (renderer é hostil por padrão).
  return typeof method === 'string' && Object.prototype.hasOwnProperty.call(BRIDGE_ARG_SCHEMAS, method);
}

/** Valida os args de um método; retorna os args normalizados ou uma mensagem de erro. */
export function parseBridgeArgs(
  method: BridgeMethod,
  args: unknown,
): { ok: true; args: Record<string, unknown> } | { ok: false; message: string } {
  const parsed = BRIDGE_ARG_SCHEMAS[method].safeParse(args ?? {});
  if (!parsed.success) {
    const issues = parsed.error.issues.map((i) => `${i.path.join('.') || '(raiz)'}: ${i.message}`).join('; ');
    return { ok: false, message: `argumentos inválidos para ${method} — ${issues}` };
  }
  return { ok: true, args: parsed.data as Record<string, unknown> };
}

/** Estatística de diff simples (±linhas) para o texto do gate de escrita. */
export function diffStat(before: string, after: string): string {
  const a = before.split('\n');
  const b = after.split('\n');
  const setA = new Map<string, number>();
  for (const l of a) setA.set(l, (setA.get(l) ?? 0) + 1);
  let same = 0;
  for (const l of b) {
    const n = setA.get(l) ?? 0;
    if (n > 0) {
      same += 1;
      setA.set(l, n - 1);
    }
  }
  return `+${b.length - same} −${a.length - same} linhas (${a.length} → ${b.length})`;
}
