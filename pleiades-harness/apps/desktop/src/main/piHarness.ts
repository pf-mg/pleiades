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
import { promisify } from 'node:util';
import type { HarnessEventType, Project, SendMessageInput, Session } from '@pleiades/contracts';

const run = promisify(execFile);

type Emit = (session_id: string, type: HarnessEventType, payload: unknown) => void;

export class PiHarness {
  private emit: Emit;
  private cachedAvailable: boolean | null = null;
  private pendingPermissions = new Map<string, (d: 'approved' | 'denied') => void>();

  constructor(emit: Emit) {
    this.emit = emit;
  }

  async available(): Promise<boolean> {
    if (this.cachedAvailable !== null) return this.cachedAvailable;
    try {
      await run('pi', ['--version'], { timeout: 4000 });
      this.cachedAvailable = true;
    } catch {
      this.cachedAvailable = false;
    }
    return this.cachedAvailable;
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
