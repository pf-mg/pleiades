/**
 * Global and per-project instruction files (AGENTS.md-style), always prepended to prompts.
 * Global instructions live in the app's own data dir (independent of Pi's own `AGENTS.md`
 * discovery, so the same text is never counted twice for agentic/project sessions). Per-project
 * instructions live as a hidden `.AGENTS.md` in the project root — hidden from the Files tab
 * (which already filters dotfiles, see fs-workspace.ts) and, being a dotfile, not picked up by
 * Pi's own AGENTS.md/CLAUDE.md auto-discovery either; both files are read here and injected
 * manually into the prompt (realBackend.ts), the same mechanism personas already use.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { dataDir } from '@pleiades/project-store/json-store';
import { resolveRoot } from '@pleiades/project-store/fs-workspace';

function globalInstructionsPath(): string {
  return join(dataDir(), 'AGENTS.md');
}

function projectInstructionsPath(rootPath: string): string {
  return join(resolveRoot(rootPath), '.AGENTS.md');
}

function readFileOrEmpty(path: string): string {
  try {
    return existsSync(path) ? readFileSync(path, 'utf8') : '';
  } catch {
    return '';
  }
}

export function readGlobalInstructions(): string {
  return readFileOrEmpty(globalInstructionsPath());
}

export function writeGlobalInstructions(text: string): void {
  mkdirSync(dataDir(), { recursive: true });
  writeFileSync(globalInstructionsPath(), text, 'utf8');
}

export function readProjectInstructions(rootPath: string): string {
  return readFileOrEmpty(projectInstructionsPath(rootPath));
}

export function writeProjectInstructions(rootPath: string, text: string): void {
  writeFileSync(projectInstructionsPath(rootPath), text, 'utf8');
}
