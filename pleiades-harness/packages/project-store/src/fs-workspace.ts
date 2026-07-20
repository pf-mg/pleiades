/**
 * Real workspace filesystem access (node-only). Walks the project root for the file tree
 * (RF-010) and reads file content for @-mentions (RF-011), always enforcing the workspace
 * boundary: a resolved path that escapes the root is refused (§15.2 "never index files outside
 * the workspace"). Imported only by the Electron main process.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import type { WorkspaceFile } from '@pleiades/contracts';

const IGNORE = new Set(['.git', 'node_modules', '.DS_Store', 'dist', 'out', '.vite', '.next', '__pycache__', '.venv']);
const MAX_ENTRIES = 4000;
const MAX_DEPTH = 6;
const MAX_PER_DIR = 50;

export function resolveRoot(root: string): string {
  const expanded = root.startsWith('~') ? path.join(os.homedir(), root.slice(1)) : root;
  return path.resolve(expanded);
}

export function listWorkspaceFiles(root: string): WorkspaceFile[] {
  const base = resolveRoot(root);
  let count = 0;

  const walk = (dir: string, rel: string, depth: number): WorkspaceFile[] => {
    if (depth > MAX_DEPTH || count > MAX_ENTRIES) return [];
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return [];
    }
    const nodes: WorkspaceFile[] = [];
    const visible = entries.filter(
      (e) => !IGNORE.has(e.name) && !e.name.startsWith('.') && (e.isDirectory() || e.isFile()),
    );
    visible.sort((a, b) => {
      if (a.isDirectory() !== b.isDirectory()) return a.isDirectory() ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    for (const e of visible.slice(0, MAX_PER_DIR)) {
      if (++count > MAX_ENTRIES) break;
      const childRel = rel ? `${rel}/${e.name}` : e.name;
      const abs = path.join(dir, e.name);
      if (e.isDirectory()) {
        nodes.push({
          file_id: childRel,
          name: e.name,
          relative_path: childRel,
          kind: 'dir',
          size_bytes: null,
          children: walk(abs, childRel, depth + 1),
        });
      } else if (e.isFile()) {
        let size: number | null = null;
        try {
          size = fs.statSync(abs).size;
        } catch {
          /* ignore */
        }
        nodes.push({ file_id: childRel, name: e.name, relative_path: childRel, kind: 'file', size_bytes: size });
      }
    }
    if (visible.length > MAX_PER_DIR) {
      const omitted = visible.length - MAX_PER_DIR;
      nodes.push({
        file_id: `${rel}::more`,
        name: `… mais ${omitted} ${omitted === 1 ? 'arquivo' : 'arquivos'}`,
        relative_path: rel,
        kind: 'more',
        size_bytes: null,
      });
    }
    return nodes;
  };

  return walk(base, '', 0);
}

/**
 * Full-tree substring search for the @-mention/attach picker (RF-011). Unlike `listWorkspaceFiles`
 * (capped at `MAX_PER_DIR` per folder for the Files tab display), this walks every directory so a
 * file past that display cutoff can still be found and mentioned/attached — it just never shows
 * up in the Files tab tree itself. Still bounded by `MAX_ENTRIES`/`MAX_DEPTH` for pathological repos.
 */
export function searchWorkspaceFiles(root: string, query: string, limit = 30): WorkspaceFile[] {
  const base = resolveRoot(root);
  const q = query.trim().toLowerCase();
  const results: WorkspaceFile[] = [];
  let count = 0;

  const walk = (dir: string, rel: string, depth: number): void => {
    if (results.length >= limit || depth > MAX_DEPTH || count > MAX_ENTRIES) return;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (results.length >= limit || ++count > MAX_ENTRIES) return;
      if (IGNORE.has(e.name) || e.name.startsWith('.')) continue;
      const childRel = rel ? `${rel}/${e.name}` : e.name;
      const abs = path.join(dir, e.name);
      if (e.isDirectory()) {
        walk(abs, childRel, depth + 1);
      } else if (e.isFile() && (!q || childRel.toLowerCase().includes(q))) {
        let size: number | null = null;
        try {
          size = fs.statSync(abs).size;
        } catch {
          /* ignore */
        }
        results.push({ file_id: childRel, name: e.name, relative_path: childRel, kind: 'file', size_bytes: size });
      }
    }
  };

  walk(base, '', 0);
  return results;
}

/**
 * Lista os NOMES de todos os arquivos de UMA pasta do workspace (não recursivo), sem o corte
 * de exibição `MAX_PER_DIR` — é a fonte do resolvedor de lotes (F6), onde um corte silencioso
 * mentiria na tela de confirmação. Recusa pastas fora do workspace e ignora ocultos/artefatos.
 */
export function listFolderFileNames(root: string, relativeFolder: string): string[] {
  const base = resolveRoot(root);
  const dir = path.resolve(base, relativeFolder || '.');
  if (dir !== base && !dir.startsWith(base + path.sep)) {
    throw new Error('Pasta fora do workspace.');
  }
  let entries: fs.Dirent[];
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    throw new Error(`Pasta não encontrada no workspace: ${relativeFolder || '(raiz)'}`);
  }
  return entries
    .filter((e) => e.isFile() && !IGNORE.has(e.name) && !e.name.startsWith('.'))
    .map((e) => e.name)
    .sort((a, b) => a.localeCompare(b));
}

/**
 * Grava texto (UTF-8) em um arquivo do workspace — usado pelo modo "saída em arquivo"
 * das rotinas (F6). Recusa caminhos fora do workspace; cria a pasta de destino se preciso.
 */
export function writeWorkspaceFile(root: string, relativePath: string, text: string): void {
  const base = resolveRoot(root);
  const abs = path.resolve(base, relativePath);
  if (abs === base || !abs.startsWith(base + path.sep)) {
    throw new Error(`Destino fora do workspace: ${relativePath}`);
  }
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  fs.writeFileSync(abs, text, 'utf8');
}

/** Existe um arquivo neste caminho relativo do workspace? (fora do workspace = false) */
export function workspaceFileExists(root: string, relativePath: string): boolean {
  const base = resolveRoot(root);
  const abs = path.resolve(base, relativePath);
  if (!abs.startsWith(base + path.sep)) return false;
  try {
    return fs.statSync(abs).isFile();
  } catch {
    return false;
  }
}

/** Diagnóstico da pasta de uma wiki OKF candidata a registro (F3, validação mínima D6). */
export interface KnowledgeDirInspection {
  ok: boolean;
  reason?: string;
  /** `index.md` presente na raiz da pasta (sumário OKF). */
  has_index: boolean;
  /** Total (limitado) de páginas Markdown sob a pasta. */
  doc_count: number;
}

/**
 * Valida a pasta de uma wiki de conhecimento (F3): dentro do workspace, existente e
 * diferente da raiz do projeto; informa se há `index.md` e quantas páginas `.md` existem.
 * Aceita pastas ocultas como `.llm-wiki/` (a restrição a nomes ocultos vale só para o
 * conteúdo interno, herdada do walker padrão).
 */
export function inspectKnowledgeDir(root: string, relativeFolder: string): KnowledgeDirInspection {
  const base = resolveRoot(root);
  const rel = relativeFolder.trim();
  const dir = path.resolve(base, rel || '.');
  if (!rel || dir === base) {
    return { ok: false, reason: 'Indique uma subpasta do projeto (ex.: docs/wiki), não a raiz inteira.', has_index: false, doc_count: 0 };
  }
  if (!dir.startsWith(base + path.sep)) {
    return { ok: false, reason: 'Pasta fora do workspace do projeto.', has_index: false, doc_count: 0 };
  }
  let stat: fs.Stats;
  try {
    stat = fs.statSync(dir);
  } catch {
    return { ok: false, reason: `Pasta não encontrada no projeto: ${rel}`, has_index: false, doc_count: 0 };
  }
  if (!stat.isDirectory()) {
    return { ok: false, reason: `"${rel}" não é uma pasta.`, has_index: false, doc_count: 0 };
  }

  let hasIndex = false;
  try {
    hasIndex = fs.statSync(path.join(dir, 'index.md')).isFile();
  } catch {
    hasIndex = false;
  }

  let count = 0;
  const walk = (d: string, depth: number): void => {
    if (depth > MAX_DEPTH || count > MAX_ENTRIES) return;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(d, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (count > MAX_ENTRIES) return;
      if (IGNORE.has(e.name) || e.name.startsWith('.')) continue;
      if (e.isDirectory()) walk(path.join(d, e.name), depth + 1);
      else if (e.isFile() && e.name.toLowerCase().endsWith('.md')) count += 1;
    }
  };
  walk(dir, 0);

  return { ok: true, has_index: hasIndex, doc_count: count };
}

/** Cria uma wiki OKF mínima no workspace, com pasta e `index.md`. */
export function createKnowledgeSkeleton(root: string, relativeFolder: string, title?: string): void {
  const base = resolveRoot(root);
  const rel = relativeFolder.trim();
  const dir = path.resolve(base, rel || '.');
  if (!rel || dir === base) {
    throw new Error('Indique uma subpasta do projeto (ex.: docs/wiki), não a raiz inteira.');
  }
  if (!dir.startsWith(base + path.sep)) {
    throw new Error('Pasta fora do workspace do projeto.');
  }
  fs.mkdirSync(dir, { recursive: true });
  const indexPath = path.join(dir, 'index.md');
  if (!fs.existsSync(indexPath)) {
    const heading = (title?.trim() || rel.split('/').pop() || 'Wiki').replace(/\s+/g, ' ');
    fs.writeFileSync(indexPath, `# ${heading}\n\n## Páginas\n\n- Adicione links para as páginas da wiki aqui.\n`, 'utf8');
  }
}

export interface MentionContent {
  relative_path: string;
  ok: boolean;
  truncated: boolean;
  text: string;
  reason?: string;
}

export interface BinaryContent {
  relative_path: string;
  ok: boolean;
  size_bytes: number;
  /** Conteúdo integral em base64 (nunca truncado: mídia parcial é inútil). */
  base64: string;
  reason?: string;
}

/** Read a file's raw bytes as base64, refusing anything outside the workspace boundary. */
export function readWorkspaceBinary(root: string, relativePath: string, maxBytes: number): BinaryContent {
  const base = resolveRoot(root);
  const abs = path.resolve(base, relativePath);
  if (abs !== base && !abs.startsWith(base + path.sep)) {
    return { relative_path: relativePath, ok: false, size_bytes: 0, base64: '', reason: 'fora do workspace' };
  }
  try {
    const stat = fs.statSync(abs);
    if (!stat.isFile()) {
      return { relative_path: relativePath, ok: false, size_bytes: stat.size, base64: '', reason: 'não é um arquivo' };
    }
    if (stat.size > maxBytes) {
      return {
        relative_path: relativePath, ok: false, size_bytes: stat.size, base64: '',
        reason: `arquivo excede o limite de leitura (${Math.round(maxBytes / (1024 * 1024))} MB)`,
      };
    }
    const buf = fs.readFileSync(abs);
    return { relative_path: relativePath, ok: true, size_bytes: stat.size, base64: buf.toString('base64') };
  } catch (err) {
    return { relative_path: relativePath, ok: false, size_bytes: 0, base64: '', reason: (err as Error).message };
  }
}

/** Read a mentioned file's text, refusing anything outside the workspace boundary. */
export function readMention(root: string, relativePath: string, maxBytes = 200_000): MentionContent {
  const base = resolveRoot(root);
  const abs = path.resolve(base, relativePath);
  if (abs !== base && !abs.startsWith(base + path.sep)) {
    return { relative_path: relativePath, ok: false, truncated: false, text: '', reason: 'fora do workspace' };
  }
  try {
    const stat = fs.statSync(abs);
    const truncated = stat.size > maxBytes;
    const fd = fs.openSync(abs, 'r');
    const buf = Buffer.alloc(Math.min(stat.size, maxBytes));
    fs.readSync(fd, buf, 0, buf.length, 0);
    fs.closeSync(fd);
    return { relative_path: relativePath, ok: true, truncated, text: buf.toString('utf8') };
  } catch (err) {
    return { relative_path: relativePath, ok: false, truncated: false, text: '', reason: (err as Error).message };
  }
}
