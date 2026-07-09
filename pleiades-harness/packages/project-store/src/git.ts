/**
 * Real Git integration (node-only) via the `git` CLI — no provider lock-in (RF-010A).
 * Read operations (status/branch/remotes/log) are safe; commits are explicit; push/rebase/reset
 * are intentionally NOT performed here and require confirmation in the UI (§15.4A).
 * Imported only by the Electron main process.
 */
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { promisify } from 'node:util';
import type { GitProjectState, Project } from '@pleiades/contracts';
import { resolveRoot } from './fs-workspace.js';

const run = promisify(execFile);

async function git(root: string, args: string[]): Promise<string> {
  const { stdout } = await run('git', args, { cwd: root, maxBuffer: 8 * 1024 * 1024 });
  return stdout.trim();
}

export async function getGitState(
  projectId: string,
  root: string,
  policy: Project['git_policy'] = 'manual',
): Promise<GitProjectState> {
  const repoRoot = resolveRoot(root);
  const autoCommit = policy === 'auto_on_approval';
  const empty: GitProjectState = {
    project_id: projectId,
    is_git_repo: false,
    repo_root: null,
    current_branch: null,
    remotes: [],
    working_tree_status: { staged: 0, unstaged: 0, untracked: 0 },
    auto_commit_enabled: autoCommit,
    commit_policy: autoCommit ? 'auto_on_approval' : 'manual',
    last_commit_hash: null,
    last_commit_at: null,
    ahead: null,
    behind: null,
  };
  if (!fs.existsSync(repoRoot)) return empty;
  try {
    await git(repoRoot, ['rev-parse', '--is-inside-work-tree']);
  } catch {
    return empty;
  }

  const [branch, remotesRaw, statusRaw, lastRaw, aheadBehind, realRoot] = await Promise.all([
    git(repoRoot, ['rev-parse', '--abbrev-ref', 'HEAD']).catch(() => 'HEAD'),
    git(repoRoot, ['remote', '-v']).catch(() => ''),
    git(repoRoot, ['status', '--porcelain']).catch(() => ''),
    git(repoRoot, ['log', '-1', '--format=%h|%cI']).catch(() => ''),
    getAheadBehind(repoRoot),
    git(repoRoot, ['rev-parse', '--show-toplevel']).catch(() => repoRoot),
  ]);

  const remotes = parseRemotes(remotesRaw);
  const status = parseStatus(statusRaw);
  const sep = lastRaw.indexOf('|');
  const hash = sep >= 0 ? lastRaw.slice(0, sep) : null;
  const when = sep >= 0 ? lastRaw.slice(sep + 1) : null;

  return {
    project_id: projectId,
    is_git_repo: true,
    repo_root: realRoot || repoRoot,
    current_branch: branch,
    remotes,
    working_tree_status: status,
    auto_commit_enabled: autoCommit,
    commit_policy: autoCommit ? 'auto_on_approval' : 'manual',
    last_commit_hash: hash || null,
    last_commit_at: when || null,
    ahead: aheadBehind?.ahead ?? null,
    behind: aheadBehind?.behind ?? null,
  };
}

/** Local-only ahead/behind vs. the configured upstream (no network); null when no upstream. */
async function getAheadBehind(repoRoot: string): Promise<{ ahead: number; behind: number } | null> {
  try {
    const raw = await git(repoRoot, ['rev-list', '--left-right', '--count', 'HEAD...@{upstream}']);
    const m = /^(\d+)\s+(\d+)$/.exec(raw);
    if (!m) return null;
    return { ahead: Number(m[1]), behind: Number(m[2]) };
  } catch {
    return null;
  }
}

/**
 * Conteúdo do .gitignore criado em repositórios inicializados pelo harness. `.pleiades/`
 * guarda estado interno do harness no workspace (ex.: imagens coladas, F11) — entra só
 * no .gitignore que NÓS criamos; um .gitignore pré-existente do usuário não é tocado (§14.5).
 */
const DEFAULT_GITIGNORE = ['node_modules/', '.DS_Store', '*.log', '.pleiades/', ''].join('\n');

/** `git init` na raiz do projeto; cria um .gitignore sensato se ainda não houver um. */
export async function initRepo(root: string): Promise<void> {
  const repoRoot = resolveRoot(root);
  if (!fs.existsSync(repoRoot)) throw new Error('Pasta do projeto não encontrada.');
  await git(repoRoot, ['init']);
  const ignorePath = path.join(repoRoot, '.gitignore');
  if (!fs.existsSync(ignorePath)) fs.writeFileSync(ignorePath, DEFAULT_GITIGNORE, 'utf8');
}

export async function hasChanges(root: string): Promise<boolean> {
  const repoRoot = resolveRoot(root);
  const raw = await git(repoRoot, ['status', '--porcelain']).catch(() => '');
  return raw.trim().length > 0;
}

/** Caminhos (relativos ao repo) dos arquivos alterados/novos na árvore de trabalho. */
export async function changedFiles(root: string): Promise<string[]> {
  const repoRoot = resolveRoot(root);
  // -uall: lista os arquivos dentro de diretórios não rastreados (o padrão mostraria só "dir/").
  const raw = await git(repoRoot, ['status', '--porcelain', '-uall']).catch(() => '');
  const files: string[] = [];
  for (const line of raw.split('\n')) {
    if (!line.trim()) continue;
    // Formato: XY <caminho>[ -> <novo caminho>] (rename mostra o destino).
    let p = line.slice(3);
    const arrow = p.indexOf(' -> ');
    if (arrow >= 0) p = p.slice(arrow + 4);
    if (p.startsWith('"') && p.endsWith('"')) p = p.slice(1, -1);
    if (p) files.push(p);
  }
  return files;
}

export interface CommitResult {
  hash: string;
  files: number;
}

/**
 * `git add -A` + commit. Se o usuário não tem identidade git configurada, usa uma
 * identidade padrão do harness só neste commit (sem tocar na config global).
 */
export async function commit(root: string, message: string, paths?: string[]): Promise<CommitResult> {
  const repoRoot = resolveRoot(root);
  await git(repoRoot, ['add', ...(paths && paths.length ? paths : ['-A'])]);
  const staged = await git(repoRoot, ['diff', '--cached', '--name-only']).catch(() => '');
  const files = staged ? staged.split('\n').filter(Boolean).length : 0;
  if (files === 0) throw new Error('Nada para commitar.');

  const identity = await hasIdentity(repoRoot)
    ? []
    : ['-c', 'user.name=PLEIADES', '-c', 'user.email=pleiades@localhost'];
  await git(repoRoot, [...identity, 'commit', '-m', message]);
  const hash = await git(repoRoot, ['rev-parse', '--short', 'HEAD']);
  return { hash, files };
}

async function hasIdentity(repoRoot: string): Promise<boolean> {
  try {
    const email = await git(repoRoot, ['config', 'user.email']);
    return email.length > 0;
  } catch {
    return false;
  }
}

function parseRemotes(raw: string): { name: string; url: string }[] {
  const seen = new Map<string, string>();
  for (const line of raw.split('\n')) {
    const m = /^(\S+)\s+(\S+)\s+\(fetch\)/.exec(line.trim());
    if (m && m[1] && m[2]) seen.set(m[1], m[2]);
  }
  return [...seen].map(([name, url]) => ({ name, url }));
}

function parseStatus(raw: string): { staged: number; unstaged: number; untracked: number } {
  let staged = 0;
  let unstaged = 0;
  let untracked = 0;
  for (const line of raw.split('\n')) {
    if (!line) continue;
    const x = line[0];
    const y = line[1];
    if (x === '?' && y === '?') untracked++;
    else {
      if (x && x !== ' ') staged++;
      if (y && y !== ' ') unstaged++;
    }
  }
  return { staged, unstaged, untracked };
}
