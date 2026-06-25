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
import { execFile, spawn } from 'node:child_process';
import { existsSync, readdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { delimiter, join } from 'node:path';
import { promisify } from 'node:util';
import type { HarnessEventType, Project, SendMessageInput, Session } from '@pleiades/contracts';
import { resolveRoot } from '@pleiades/project-store/fs-workspace';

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
const DEFAULT_PI_TIMEOUT_MS = 5 * 60 * 1000;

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

  async canRunAgentic(): Promise<boolean> {
    return this.available();
  }

  resolvePermission(requestId: string, decision: 'approved' | 'denied'): void {
    this.pendingPermissions.get(requestId)?.(decision);
    this.pendingPermissions.delete(requestId);
  }

  async run(session: Session, input: SendMessageInput, project: Project, messageId: string, persist: (text: string) => void): Promise<void> {
    if (!(await this.available())) throw new Error('Pi não encontrado');

    const command = this.piCommand ?? 'pi';
    const args = piArgs(session, input);
    const cwd = resolveRoot(project.root_path);
    const toolCallId = `pi_${Date.now().toString(36)}`;
    let full = '';
    let stderr = '';
    const logLines = [`cwd: ${cwd}`, `comando: ${command} ${redactArgs(args).join(' ')}`];

    this.emit(session.session_id, 'message', {
      message_id: messageId,
      role: 'assistant',
      streaming: true,
      model: session.model,
      inference_path: session.inference_path,
    });
    this.emit(session.session_id, 'token', {
      message_id: messageId,
      text: `Iniciando harness Pi em \`${cwd}\`...\n\n`,
    });
    this.emit(session.session_id, 'tool_call_start', {
      tool_call_id: toolCallId,
      tool_name: 'pi',
      arguments_payload: {
        cwd,
        command,
        args: redactArgs(args),
      },
      status: 'running',
      requires_approval: false,
    });

    await new Promise<void>((resolve, reject) => {
      const child = spawn(command, args, {
        cwd,
        shell: process.platform === 'win32',
        env: { ...process.env, PATH: augmentedPath() },
      });
      const startedAt = Date.now();
      let timedOut = false;
      const timeout = setTimeout(() => {
        timedOut = true;
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'failed',
          log_lines: [`timeout após ${Math.round(piTimeoutMs() / 1000)}s`],
        });
        child.kill();
        reject(new Error(`Pi sem resposta após ${Math.round(piTimeoutMs() / 1000)}s`));
      }, piTimeoutMs());

      child.stdout.setEncoding('utf8');
      child.stderr.setEncoding('utf8');

      child.stdout.on('data', (chunk: string) => {
        full += chunk;
        this.emit(session.session_id, 'token', { message_id: messageId, text: chunk });
      });
      child.stderr.on('data', (chunk: string) => {
        stderr += chunk;
        logLines.push(...chunk.split(/\r?\n/).filter(Boolean).slice(-6));
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'running',
          log_lines: logLines.slice(-12),
        });
      });
      child.on('error', (err) => {
        clearTimeout(timeout);
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'failed',
          log_lines: [`erro ao iniciar: ${err.message}`],
        });
        reject(err);
      });
      child.on('close', (code) => {
        if (timedOut) return;
        clearTimeout(timeout);
        const elapsed = ((Date.now() - startedAt) / 1000).toFixed(1);
        const lines = [
          `finalizado em ${elapsed}s`,
          ...(stderr.trim() ? [`stderr: ${stderr.trim().slice(-2000)}`] : []),
        ];
        if (code === 0) {
          this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'succeeded',
            log_lines: [...logLines, ...lines].slice(-16),
          });
          resolve();
        } else {
          this.emit(session.session_id, 'tool_call_end', {
            tool_call_id: toolCallId,
            status: 'failed',
            log_lines: [`código de saída: ${code}`, ...logLines, ...lines].slice(-16),
          });
          reject(new Error(stderr.trim() || `pi saiu com código ${code}`));
        }
      });
    });

    const content = full.trimEnd();
    persist(content);
    this.emit(session.session_id, 'done', { message_id: messageId });
  }

  async applyDiff(
    _proposalId: string,
    _decisions: Record<string, 'approved' | 'rejected'>,
    _audit: (kind: string, summary: string) => void,
  ): Promise<void> {
    /* Pi writes approved files on disk once enabled; no-op until then. */
  }
}

function piTimeoutMs(): number {
  const raw = Number(process.env.PLEIADES_PI_TIMEOUT_MS);
  return Number.isFinite(raw) && raw > 0 ? raw : DEFAULT_PI_TIMEOUT_MS;
}

function redactArgs(args: string[]): string[] {
  return args.map((arg) => (arg.length > 180 ? `${arg.slice(0, 180)}...` : arg));
}

function piArgs(session: Session, input: SendMessageInput): string[] {
  const args = [
    '--print',
    '--approve',
    '--session-id',
    session.session_id,
    '--name',
    session.title,
  ];

  const model = modelForPi(session);
  if (model) args.push('--model', model);

  for (const mention of input.mentions) {
    args.push(`@${mention.relative_path}`);
  }
  args.push(input.content);
  return args;
}

function modelForPi(session: Session): string | null {
  if (session.provider === 'local') return `ollama/${session.model}`;
  if (session.provider === 'pleiades_server' || session.provider === 'openshift_ai') return `ollama/${session.model}`;
  if (session.provider === 'pi_authenticated_provider') return session.model;
  return null;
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
