/**
 * Real workspace filesystem access (node-only). Walks the project root for the file tree
 * (RF-010) and reads file content for @-mentions (RF-011), always enforcing the workspace
 * boundary: a resolved path that escapes the root is refused (§15.2 "never index files outside
 * the workspace"). Imported only by the Electron main process.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {
  frontmatterScalar,
  normalizeRelativeFolder,
  OKF_ENTRY_CANDIDATES,
  parseFrontmatterTags,
  stripFrontmatter,
  type OkfCatalogEntry,
  type WorkspaceFile,
} from '@pleiades/contracts';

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
  /**
   * Sumário encontrado na raiz da pasta (`index.md` e outros nomes usuais de vault), ou
   * null quando nenhum candidato existe. Substitui o antigo `has_index` booleano.
   */
  entry_file: string | null;
  /** Total (limitado) de páginas Markdown sob a pasta. */
  doc_count: number;
}

const fail = (reason: string): KnowledgeDirInspection => ({ ok: false, reason, entry_file: null, doc_count: 0 });

/** Primeiro sumário existente na raiz da wiki: `preferred`, se informado, ou os candidatos OKF. */
export function findKnowledgeEntryFile(dir: string, preferred?: string): string | null {
  const names = preferred?.trim() ? [preferred.trim()] : OKF_ENTRY_CANDIDATES;
  for (const name of names) {
    try {
      if (fs.statSync(path.join(dir, name)).isFile()) return name;
    } catch {
      /* próximo candidato */
    }
  }
  return null;
}

/**
 * Valida a pasta de uma wiki de conhecimento (F3): dentro do workspace e existente;
 * informa qual sumário foi encontrado na raiz e quantas páginas `.md` existem.
 * `relativeFolder` vazio (ou `.`) registra a raiz do projeto inteira como wiki — o caso
 * de um vault Obsidian aberto como projeto. Aceita pastas ocultas como `.llm-wiki/` (a
 * restrição a nomes ocultos vale só para o conteúdo interno, herdada do walker padrão).
 */
export function inspectKnowledgeDir(
  root: string,
  relativeFolder: string,
  preferredEntryFile?: string,
): KnowledgeDirInspection {
  const base = resolveRoot(root);
  const rel = normalizeRelativeFolder(relativeFolder);
  const dir = path.resolve(base, rel || '.');
  if (dir !== base && !dir.startsWith(base + path.sep)) {
    return fail('Pasta fora do workspace do projeto.');
  }
  let stat: fs.Stats;
  try {
    stat = fs.statSync(dir);
  } catch {
    return fail(`Pasta não encontrada no projeto: ${rel}`);
  }
  if (!stat.isDirectory()) {
    return fail(`"${rel}" não é uma pasta.`);
  }

  const entryFile = findKnowledgeEntryFile(dir, preferredEntryFile);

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

  return { ok: true, entry_file: entryFile, doc_count: count };
}

/**
 * Teto de páginas do catálogo (§5.2). É um pré-filtro barato — evita ler o topo de
 * milhares de arquivos de um vault grande; quem decide de fato o que cabe no prompt é o
 * orçamento em caracteres de `buildOkfCatalogBlock`, porque o custo por página varia
 * demais com o tamanho da `description`. Acima do teto o catálogo do bundle é suprimido
 * inteiro — ver `OkfBundleCatalog.over_limit` para por que não se trunca.
 */
const MAX_CATALOG_ENTRIES = 400;
/** Frontmatter e primeiro heading vivem no topo; ler o arquivo inteiro seria desperdício. */
const CATALOG_HEAD_BYTES = 4096;
const CATALOG_HEADING_RE = /^#[ \t]+(.+)$/m;

/** Lê só o começo de um arquivo de texto (o resto não interessa ao catálogo). */
function readHead(abs: string, bytes: number): string {
  let fd: number | null = null;
  try {
    fd = fs.openSync(abs, 'r');
    const buf = Buffer.alloc(bytes);
    const read = fs.readSync(fd, buf, 0, bytes, 0);
    return buf.subarray(0, read).toString('utf8');
  } catch {
    return '';
  } finally {
    if (fd !== null) {
      try {
        fs.closeSync(fd);
      } catch {
        /* ignore */
      }
    }
  }
}

/**
 * Catálogo de frontmatter de uma wiki (F3 §5.2): para cada página `.md`, `title`,
 * `description` e `tags`. É o mesmo material que o §7 mandaria para o embedder, usado
 * direto no prompt — sem vetor, sem índice, sem reindexação.
 *
 * Os caminhos saem relativos à raiz do **projeto** (não à do bundle), para casar com a
 * convenção de citação do bloco 📚 e com o que o agente precisa passar para `read`.
 */
export function readKnowledgeCatalog(
  root: string,
  relativeFolder: string,
  limit: number = MAX_CATALOG_ENTRIES,
): { entries: OkfCatalogEntry[]; over_limit: boolean } {
  const base = resolveRoot(root);
  const rel = normalizeRelativeFolder(relativeFolder);
  const dir = path.resolve(base, rel || '.');
  if (dir !== base && !dir.startsWith(base + path.sep)) return { entries: [], over_limit: false };

  const paths: string[] = [];
  let overLimit = false;
  const walk = (d: string, depth: number): void => {
    if (overLimit || depth > MAX_DEPTH) return;
    let dirEntries: fs.Dirent[];
    try {
      dirEntries = fs.readdirSync(d, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of dirEntries) {
      if (overLimit) return;
      if (IGNORE.has(e.name) || e.name.startsWith('.')) continue;
      if (e.isDirectory()) walk(path.join(d, e.name), depth + 1);
      else if (e.isFile() && e.name.toLowerCase().endsWith('.md')) {
        // Passar do teto encerra a varredura: o catálogo já não vai ser emitido, e
        // continuar andando na árvore só gastaria IO.
        if (paths.length >= limit) {
          overLimit = true;
          return;
        }
        paths.push(path.relative(base, path.join(d, e.name)).split(path.sep).join('/'));
      }
    }
  };
  walk(dir, 0);
  if (overLimit) return { entries: [], over_limit: true };

  const entries = paths.sort().map((relativePath) => {
    const { body, fields } = stripFrontmatter(readHead(path.resolve(base, relativePath), CATALOG_HEAD_BYTES));
    const heading = CATALOG_HEADING_RE.exec(body)?.[1]?.trim();
    return {
      relative_path: relativePath,
      // Vault Obsidian raramente tem frontmatter: cair no heading e depois no nome do
      // arquivo é o que mantém o catálogo útil fora de bundles OKF bem formados.
      title: frontmatterScalar(fields.get('title')) || heading || path.basename(relativePath, '.md'),
      description: frontmatterScalar(fields.get('description')),
      tags: parseFrontmatterTags(fields.get('tags'), 6),
    };
  });
  return { entries, over_limit: false };
}

/**
 * Cria uma wiki OKF mínima no workspace, com pasta e sumário (`index.md` por padrão).
 * Aceita a raiz do projeto (`relativeFolder` vazio): nesse caso só o sumário é criado.
 * Devolve o nome do arquivo de sumário criado (ou já existente).
 */
export function createKnowledgeSkeleton(
  root: string,
  relativeFolder: string,
  title?: string,
  entryFile?: string,
): string {
  const base = resolveRoot(root);
  const rel = normalizeRelativeFolder(relativeFolder);
  const dir = path.resolve(base, rel || '.');
  if (dir !== base && !dir.startsWith(base + path.sep)) {
    throw new Error('Pasta fora do workspace do projeto.');
  }
  fs.mkdirSync(dir, { recursive: true });
  const existing = findKnowledgeEntryFile(dir, entryFile);
  if (existing) return existing;
  const name = entryFile?.trim() || 'index.md';
  const heading = (title?.trim() || rel.split('/').pop() || 'Wiki').replace(/\s+/g, ' ');
  fs.writeFileSync(
    path.join(dir, name),
    `# ${heading}\n\n## Páginas\n\n- Adicione links para as páginas da wiki aqui.\n`,
    'utf8',
  );
  return name;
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
