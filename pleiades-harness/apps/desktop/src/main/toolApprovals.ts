/**
 * Gates de execução de ferramentas (F7 Fase 3 — feature-f7-ferramentas.md §4).
 *
 * O shim (processo do Pi) não fala IPC com o Electron: o handshake de aprovação é por
 * arquivos num diretório por sessão. O shim grava `<request_id>.request.json` e aguarda
 * `<request_id>.decision.json`; este módulo observa o diretório, entrega cada pedido ao
 * harness (que emite o PermissionRequest para a UI) e grava a decisão do usuário.
 */
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, watch, writeFileSync, type FSWatcher } from 'node:fs';
import { join } from 'node:path';
import type { ToolApprovalRequestFile } from '@pleiades/contracts';
import { piConfigDir } from './piRuntime';

const APPROVALS_MAX_AGE_MS = 24 * 60 * 60 * 1000;

function approvalsRootDir(): string {
  return join(piConfigDir(), 'tool-approvals');
}

/** Diretório de aprovações da sessão — criado vazio a cada turno (nada ressuscita). */
export function prepareSessionApprovalsDir(sessionId: string): string {
  const dir = join(approvalsRootDir(), sessionId);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  return dir;
}

/** Grava a decisão para um pedido pendente do shim. */
export function writeApprovalDecision(dir: string, requestId: string, decision: 'approved' | 'denied'): void {
  try {
    writeFileSync(
      join(dir, `${requestId}.decision.json`),
      JSON.stringify({ version: 1, request_id: requestId, decision }),
      'utf8',
    );
  } catch (err) {
    console.error(`[pleiades] falha ao gravar decisão de gate ${requestId}: ${(err as Error).message}`);
  }
}

/**
 * Observa o diretório da sessão e chama `onRequest` uma vez por pedido válido.
 * `fs.watch` pode perder eventos em algumas plataformas; um poll lento cobre o vão.
 */
export class ToolApprovalWatcher {
  private watcher: FSWatcher | null = null;
  private poller: NodeJS.Timeout;
  private seen = new Set<string>();
  private disposed = false;

  constructor(
    private dir: string,
    private onRequest: (request: ToolApprovalRequestFile) => void,
  ) {
    try {
      this.watcher = watch(dir, () => this.scan());
    } catch (err) {
      console.error(`[pleiades] watch de aprovações indisponível: ${(err as Error).message}`);
    }
    this.poller = setInterval(() => this.scan(), 1000);
    if (this.poller.unref) this.poller.unref();
    this.scan();
  }

  private scan(): void {
    if (this.disposed) return;
    let names: string[];
    try {
      names = readdirSync(this.dir);
    } catch {
      return;
    }
    for (const name of names) {
      if (!name.endsWith('.request.json') || this.seen.has(name)) continue;
      const file = join(this.dir, name);
      let request: ToolApprovalRequestFile;
      try {
        request = JSON.parse(readFileSync(file, 'utf8')) as ToolApprovalRequestFile;
      } catch {
        continue; // escrita do shim pode estar em andamento — próxima varredura pega
      }
      if (request?.version !== 1 || !request.request_id || (request.kind !== 'write' && request.kind !== 'network')) {
        this.seen.add(name); // malformado: não insistir
        continue;
      }
      this.seen.add(name);
      try {
        this.onRequest(request);
      } catch (err) {
        console.error(`[pleiades] handler de gate falhou (${request.request_id}): ${(err as Error).message}`);
      }
    }
  }

  dispose(): void {
    this.disposed = true;
    this.watcher?.close();
    clearInterval(this.poller);
  }
}

/** Poda best-effort de diretórios de sessões antigas (startup do backend). */
export function pruneToolApprovals(): void {
  try {
    const root = approvalsRootDir();
    if (!existsSync(root)) return;
    const now = Date.now();
    for (const name of readdirSync(root)) {
      const dir = join(root, name);
      try {
        if (now - statSync(dir).mtimeMs > APPROVALS_MAX_AGE_MS) rmSync(dir, { recursive: true, force: true });
      } catch {
        /* ignorar entrada problemática */
      }
    }
  } catch {
    /* root ainda não existe */
  }
}
