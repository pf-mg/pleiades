/**
 * Real Git integration (node-only) via the `git` CLI — no provider lock-in (RF-010A).
 * Read operations (status/branch/remotes/log) are safe; commits are explicit; push/rebase/reset
 * are intentionally NOT performed here and require confirmation in the UI (§15.4A).
 * Imported only by the Electron main process.
 */
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import { promisify } from 'node:util';
import type { GitProjectState } from '@pleiades/contracts';
import { resolveRoot } from './fs-workspace.js';

const run = promisify(execFile);

async function git(root: string, args: string[]): Promise<string> {
  const { stdout } = await run('git', args, { cwd: root, maxBuffer: 8 * 1024 * 1024 });
  return stdout.trim();
}

export async function getGitState(projectId: string, root: string): Promise<GitProjectState> {
  const repoRoot = resolveRoot(root);
  const empty: GitProjectState = {
    project_id: projectId,
    is_git_repo: false,
    repo_root: null,
    current_branch: null,
    remotes: [],
    working_tree_status: { staged: 0, unstaged: 0, untracked: 0 },
    auto_commit_enabled: false,
    commit_policy: 'manual',
    last_commit_hash: null,
    last_commit_at: null,
  };
  if (!fs.existsSync(repoRoot)) return empty;
  try {
    await git(repoRoot, ['rev-parse', '--is-inside-work-tree']);
  } catch {
    return empty;
  }

  const [branch, remotesRaw, statusRaw, lastRaw] = await Promise.all([
    git(repoRoot, ['rev-parse', '--abbrev-ref', 'HEAD']).catch(() => 'HEAD'),
    git(repoRoot, ['remote', '-v']).catch(() => ''),
    git(repoRoot, ['status', '--porcelain']).catch(() => ''),
    git(repoRoot, ['log', '-1', '--format=%h|%cI']).catch(() => ''),
  ]);

  const remotes = parseRemotes(remotesRaw);
  const status = parseStatus(statusRaw);
  const sep = lastRaw.indexOf('|');
  const hash = sep >= 0 ? lastRaw.slice(0, sep) : null;
  const when = sep >= 0 ? lastRaw.slice(sep + 1) : null;

  return {
    project_id: projectId,
    is_git_repo: true,
    repo_root: repoRoot,
    current_branch: branch,
    remotes,
    working_tree_status: status,
    auto_commit_enabled: false,
    commit_policy: 'manual',
    last_commit_hash: hash || null,
    last_commit_at: when || null,
  };
}

export async function commit(root: string, message: string, paths?: string[]): Promise<string> {
  const repoRoot = resolveRoot(root);
  await git(repoRoot, ['add', ...(paths && paths.length ? paths : ['-A'])]);
  await git(repoRoot, ['commit', '-m', message]);
  return git(repoRoot, ['rev-parse', '--short', 'HEAD']);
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
