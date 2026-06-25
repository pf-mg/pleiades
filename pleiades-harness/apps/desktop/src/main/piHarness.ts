/**
 * PiHarness — the real PleiadesHarnessAdapter (spec §7, §14.8).
 *
 * Spawns Pi as an isolated subprocess and translates its agent events (tokens, tool calls,
 * errors) into PLEIADES HarnessEvents. This is the agentic engine for project sessions.
 *
 * Staged rollout: `available()` reports whether the Pi binary exists (drives node status);
 * `canRunAgentic()` gates whether we route project turns through Pi vs. falling back to plain
 * streaming chat. Until the local provider wiring (Pi → Ollama) is validated end-to-end, this
 * stays conservative so we never ship a half-working agentic path — honest degradation (§5).
 */
import { execFile } from 'node:child_process';
import { existsSync, readdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { delimiter, join } from 'node:path';
import { promisify } from 'node:util';
import type { HarnessEventType, Project, SendMessageInput, Session } from '@pleiades/contracts';

const run = promisify(execFile);
const BASE_PATHS = [
  '/opt/homebrew/bin',
  '/usr/local/bin',
  '/usr/bin',
  '/bin',
  '/usr/sbin',
  '/sbin',
];
const WINDOWS_EXEC_NAMES = ['pi.cmd', 'pi.exe', 'pi.bat', 'pi.ps1'];

type Emit = (session_id: string, type: HarnessEventType, payload: unknown) => void;

export class PiHarness {
  private emit: Emit;
  private cachedAvailable: boolean | null = null;
  private piCommand: string | null = null;
  private pendingPermissions = new Map<string, (d: 'approved' | 'denied') => void>();

  constructor(emit: Emit) {
    this.emit = emit;
  }

  async available(force = false): Promise<boolean> {
    if (!force && this.cachedAvailable !== null) return this.cachedAvailable;
    for (const command of piCandidates()) {
      try {
        await run(command, ['--version'], {
          timeout: 4000,
          shell: process.platform === 'win32',
          env: { ...process.env, PATH: augmentedPath() },
        });
        this.piCommand = command;
        this.cachedAvailable = true;
        return true;
      } catch {
        /* try the next candidate */
      }
    }
    this.piCommand = null;
    this.cachedAvailable = false;
    return this.cachedAvailable;
  }

  commandLabel(): string {
    return this.piCommand ?? 'pi';
  }

  /**
   * Whether project turns should be routed through Pi. Conservative until the Pi↔Ollama
   * provider path is verified; today returns false so agentic sessions fall back to real
   * streaming chat (with @-mention file context). Flip to true once piHarness.run is wired.
   */
  async canRunAgentic(): Promise<boolean> {
    return false;
  }

  resolvePermission(requestId: string, decision: 'approved' | 'denied'): void {
    this.pendingPermissions.get(requestId)?.(decision);
    this.pendingPermissions.delete(requestId);
  }

  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  async run(_session: Session, _input: SendMessageInput, _project: Project, _messageId: string, _persist: (text: string) => void): Promise<void> {
    throw new Error('PiHarness.run not yet enabled');
  }

  async applyDiff(
    _proposalId: string,
    _decisions: Record<string, 'approved' | 'rejected'>,
    _audit: (kind: string, summary: string) => void,
  ): Promise<void> {
    /* Pi writes approved files on disk once enabled; no-op until then. */
  }
}

function augmentedPath(): string {
  const parts = [...nodeManagerBinDirs(), ...platformBasePaths(), process.env.PATH ?? ''];
  return [...new Set(parts.filter(Boolean))].join(delimiter);
}

function piCandidates(): string[] {
  const candidates = ['pi'];
  for (const dir of nodeManagerBinDirs()) {
    for (const name of executableNames()) {
      const candidate = join(dir, name);
      if (existsSync(candidate)) candidates.push(candidate);
    }
  }
  return [...new Set(candidates)];
}

function executableNames(): string[] {
  return process.platform === 'win32' ? WINDOWS_EXEC_NAMES : ['pi'];
}

function nodeManagerBinDirs(): string[] {
  if (process.platform === 'win32') return windowsNodeBinDirs();
  return unixNvmBinDirs();
}

function unixNvmBinDirs(): string[] {
  const versionsDir = join(homedir(), '.nvm', 'versions', 'node');
  try {
    return readdirSync(versionsDir)
      .filter((name) => name.startsWith('v'))
      .sort()
      .reverse()
      .map((name) => join(versionsDir, name, 'bin'));
  } catch {
    return [];
  }
}

function windowsNodeBinDirs(): string[] {
  return [
    process.env.NVM_SYMLINK,
    process.env.NVM_HOME,
    process.env.APPDATA ? join(process.env.APPDATA, 'npm') : undefined,
    process.env.LOCALAPPDATA ? join(process.env.LOCALAPPDATA, 'Programs', 'nodejs') : undefined,
    process.env.ProgramFiles ? join(process.env.ProgramFiles, 'nodejs') : undefined,
    process.env['ProgramFiles(x86)'] ? join(process.env['ProgramFiles(x86)'], 'nodejs') : undefined,
    join(homedir(), 'AppData', 'Roaming', 'npm'),
  ].filter((p): p is string => !!p);
}

function platformBasePaths(): string[] {
  if (process.platform !== 'win32') return BASE_PATHS;
  return [
    process.env.SystemRoot ? join(process.env.SystemRoot, 'System32') : undefined,
    process.env.SystemRoot,
  ].filter((p): p is string => !!p);
}
