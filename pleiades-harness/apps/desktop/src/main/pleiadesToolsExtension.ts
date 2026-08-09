// pleiades-shim-version: 5
/**
 * Extensão-shim do PLEIADES para o Pi embarcado (F7 — feature-f7-ferramentas.md §3).
 *
 * Este arquivo NÃO roda no Electron: o harness copia seu código-fonte (via import ?raw
 * em piToolsShim.ts) para `<PI_CODING_AGENT_DIR>/extensions/pleiades-tools.ts`, de onde
 * o Pi o carrega a cada spawn. Ele lê o registro de ferramentas da sessão corrente
 * (caminho em PLEIADES_TOOLS_REGISTRY) e registra cada uma via pi.registerTool(),
 * executando o subprocess do manifesto com o protocolo stdin JSON.
 *
 * Regra de ouro (aprendida no spike): uma exceção não capturada na factory TRAVA o Pi
 * em modo --print. Tudo aqui degrada para "sem ferramentas" com log no stderr.
 */
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { isAbsolute, join, relative, resolve } from 'node:path';

interface ShimExecution {
  kind: string;
  runtime?: 'path' | 'embedded_node';
  command: string[];
  timeout_seconds: number;
  output: 'json' | 'text';
  path_arguments: string[];
}

interface ShimPermissions {
  filesystem?: 'none' | 'workspace_read' | 'workspace_write';
  network?: boolean;
}

interface ShimRegistryEntry {
  tool_package_id: string;
  name: string;
  title: string;
  description: string;
  parameters: Record<string, unknown>;
  execution: ShimExecution;
  permissions?: ShimPermissions;
  tool_dir: string;
  /** Config F7: valores não-secretos efetivos (defaults + usuário) — entregues via stdin. */
  config?: Record<string, unknown>;
  /** Dependências gerenciadas já resolvidas e verificadas pelo main. */
  environment?: Record<string, string>;
}

interface ShimRegistry {
  version: number;
  workspace_root: string;
  tools: ShimRegistryEntry[];
}

interface ToolResult {
  content: Array<{ type: 'text'; text: string }>;
  details: Record<string, unknown>;
}

type OnUpdate = ((update: ToolResult) => void) | undefined;

const log = (message: string): void => console.error(`[pleiades-tools] ${message}`);

/**
 * Variáveis PLEIADES_* a repassar ao subprocess (ex.: F4 aponta o DuckDB do projeto).
 * Segredos de configuração (PLEIADES_TOOL_<NOME>_*) são filtrados por dono: cada
 * ferramenta só enxerga os do próprio prefixo — nunca os das demais ferramentas do turno.
 */
function forwardPleiadesEnv(toolName: string): Record<string, string> {
  const prefix = `PLEIADES_TOOL_${toolName.replace(/[^a-zA-Z0-9]+/g, '_').toUpperCase()}_`;
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (!key.startsWith('PLEIADES_') || typeof value !== 'string') continue;
    if (key.startsWith('PLEIADES_TOOL_') && !key.startsWith(prefix)) continue;
    out[key] = value;
  }
  return out;
}

export default function (pi: {
  registerTool: (definition: Record<string, unknown>) => void;
}): void {
  try {
    const registryPath = process.env.PLEIADES_TOOLS_REGISTRY;
    if (!registryPath) return; // turno sem ferramentas — nada a fazer
    let registry: ShimRegistry;
    try {
      registry = JSON.parse(readFileSync(registryPath, 'utf8')) as ShimRegistry;
    } catch (err) {
      log(`registro ilegível (${registryPath}): ${(err as Error).message}`);
      return;
    }
    if (!registry || registry.version !== 1 || !Array.isArray(registry.tools)) {
      log(`registro em formato inesperado (${registryPath}) — ignorando`);
      return;
    }

    for (const entry of registry.tools) {
      try {
        if (entry.execution.kind !== 'subprocess') continue; // 'http' é reservado
        pi.registerTool({
          name: entry.name,
          label: entry.title,
          description: entry.description,
          parameters: entry.parameters,
          execute: (
            _toolCallId: string,
            params: Record<string, unknown>,
            signal: AbortSignal | undefined,
            onUpdate: OnUpdate,
          ) => executeGated(entry, params, registry.workspace_root, signal, onUpdate),
        });
      } catch (err) {
        log(`falha ao registrar "${entry.name}": ${(err as Error).message}`);
      }
    }
  } catch (err) {
    log(`falha inesperada na inicialização: ${(err as Error).message}`);
  }
}

/** Intervalo de poll e teto de espera por uma decisão de gate (F7 Fase 3). */
const APPROVAL_POLL_MS = 250;
const APPROVAL_TIMEOUT_MS = 300_000;

/**
 * Gates de execução (F7 Fase 3): `workspace_write` pede aprovação a cada chamada;
 * `network: true` pede uma vez por sessão (o harness cacheia e auto-aprova as
 * seguintes). O handshake é por arquivos no dir de PLEIADES_TOOL_APPROVALS_DIR:
 * o shim grava `<id>.request.json` e aguarda `<id>.decision.json`. Sem canal de
 * aprovação ou sem resposta → nega e NADA é executado (fail closed).
 */
async function executeGated(
  entry: ShimRegistryEntry,
  params: Record<string, unknown>,
  workspaceRoot: string,
  signal: AbortSignal | undefined,
  onUpdate: OnUpdate,
): Promise<ToolResult> {
  const gates: Array<'write' | 'network'> = [];
  if (entry.permissions?.network) gates.push('network');
  if (entry.permissions?.filesystem === 'workspace_write') gates.push('write');

  if (gates.length > 0) {
    const approvalsDir = process.env.PLEIADES_TOOL_APPROVALS_DIR;
    if (!approvalsDir) {
      throw new Error(
        `Ferramenta "${entry.name}" exige aprovação (${gates.join(', ')}), mas este turno não tem canal de aprovação — execução negada.`,
      );
    }
    for (const kind of gates) {
      onUpdate?.({
        content: [{ type: 'text', text: `Aguardando aprovação do usuário (${kind === 'write' ? 'escrita no workspace' : 'acesso à rede'})...` }],
        details: {},
      });
      await requestApproval(approvalsDir, entry, kind, params, signal);
    }
  }
  return executeSubprocess(entry, params, workspaceRoot, signal, onUpdate);
}

async function requestApproval(
  approvalsDir: string,
  entry: ShimRegistryEntry,
  kind: 'write' | 'network',
  params: Record<string, unknown>,
  signal: AbortSignal | undefined,
): Promise<void> {
  const requestId = `perm_${randomUUID()}`;
  const affectedPaths = entry.execution.path_arguments
    .map((name) => params[name])
    .filter((v): v is string => typeof v === 'string' && v.length > 0);
  const requestFile = join(approvalsDir, `${requestId}.request.json`);
  const decisionFile = join(approvalsDir, `${requestId}.decision.json`);
  writeFileSync(
    requestFile,
    JSON.stringify({
      version: 1,
      request_id: requestId,
      tool_package_id: entry.tool_package_id,
      tool_name: entry.name,
      tool_title: entry.title,
      kind,
      affected_paths: affectedPaths,
      created_at: new Date().toISOString(),
    }),
    'utf8',
  );

  const startedAt = Date.now();
  try {
    for (;;) {
      if (signal?.aborted) throw new Error(`Ferramenta "${entry.name}" cancelada durante a aprovação.`);
      if (Date.now() - startedAt > APPROVAL_TIMEOUT_MS) {
        throw new Error(`Aprovação de ${kind === 'write' ? 'escrita' : 'rede'} para "${entry.name}" não respondida a tempo — execução negada.`);
      }
      if (existsSync(decisionFile)) {
        let decision: { decision?: string };
        try {
          decision = JSON.parse(readFileSync(decisionFile, 'utf8')) as { decision?: string };
        } catch {
          // Escrita do harness pode estar em andamento; tenta de novo no próximo tick.
          decision = {};
        }
        if (decision.decision === 'approved') return;
        if (decision.decision === 'denied') {
          throw new Error(`Usuário negou a permissão de ${kind === 'write' ? 'escrita' : 'rede'} para "${entry.name}" — nada foi executado.`);
        }
      }
      await new Promise((r) => setTimeout(r, APPROVAL_POLL_MS));
    }
  } finally {
    try {
      rmSync(requestFile, { force: true });
      rmSync(decisionFile, { force: true });
    } catch {
      /* best-effort */
    }
  }
}

function executeSubprocess(
  entry: ShimRegistryEntry,
  params: Record<string, unknown>,
  workspaceRoot: string,
  signal: AbortSignal | undefined,
  onUpdate: OnUpdate,
): Promise<ToolResult> {
  // Bloqueio fora-do-workspace: argumentos declarados como caminho precisam resolver
  // para dentro do workspace (mesma regra das menções @ — feature-f7 §4).
  for (const argName of entry.execution.path_arguments) {
    const value = params[argName];
    if (typeof value !== 'string' || !value) continue;
    const cleaned = value.startsWith('@') ? value.slice(1) : value;
    const resolved = resolve(workspaceRoot, cleaned);
    const rel = relative(resolve(workspaceRoot), resolved);
    if (rel.startsWith('..') || isAbsolute(rel)) {
      return Promise.reject(new Error(`Caminho fora do workspace bloqueado: ${value}`));
    }
    if (cleaned !== value) params[argName] = cleaned;
  }

  const embeddedNode = entry.execution.runtime === 'embedded_node';
  const [declaredProgram, ...rest] = entry.execution.command;
  if (!declaredProgram) return Promise.reject(new Error('Manifesto sem comando executável.'));
  const program = embeddedNode ? process.execPath : declaredProgram;
  const tokens = embeddedNode ? entry.execution.command : rest;
  // Tokens que existem na pasta da ferramenta viram caminho absoluto. No runtime Node
  // embutido, `command[0]` já é o script; no runtime tradicional ele é o programa.
  const argv = tokens.map((token) => {
    const inToolDir = join(entry.tool_dir, token);
    return existsSync(inToolDir) ? inToolDir : token;
  });

  // Só aceita nomes de env comuns e impede que um registro adulterado troque o runtime,
  // PATH/HOME ou o canal de controle PLEIADES_*.
  const managedEnv: Record<string, string> = {};
  for (const [key, value] of Object.entries(entry.environment ?? {})) {
    if (!/^[A-Z][A-Z0-9_]*$/.test(key) || key === 'PATH' || key === 'HOME' || key.startsWith('PLEIADES_')) continue;
    if (typeof value === 'string') managedEnv[key] = value;
  }

  const timeoutMs = Math.max(1, entry.execution.timeout_seconds) * 1000;

  return new Promise<ToolResult>((resolvePromise, reject) => {
    const child = spawn(program, argv, {
      cwd: workspaceRoot,
      // Ambiente mínimo e explícito: segredos do app não vazam para a ferramenta (RF-014).
      // Encaminha ELECTRON_RUN_AS_NODE (ferramentas do sistema rodam Node embutido) e as
      // variáveis PLEIADES_* (ex.: PLEIADES_ANALYSIS_DB, PLEIADES_DUCKDB_MODULE do F4).
      env: {
        PATH: process.env.PATH ?? '',
        HOME: process.env.HOME ?? '',
        LANG: process.env.LANG ?? '',
        TMPDIR: process.env.TMPDIR ?? '',
        ...((embeddedNode || process.env.ELECTRON_RUN_AS_NODE) ? { ELECTRON_RUN_AS_NODE: '1' } : {}),
        ...managedEnv,
        ...forwardPleiadesEnv(entry.name),
      },
      stdio: ['pipe', 'pipe', 'pipe'],
    });

    let stdout = '';
    let stderr = '';
    let settled = false;
    const finish = (fn: () => void): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      fn();
    };

    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      finish(() => reject(new Error(`Ferramenta "${entry.name}" excedeu o tempo limite de ${entry.execution.timeout_seconds}s.`)));
    }, timeoutMs);

    signal?.addEventListener('abort', () => {
      child.kill('SIGKILL');
      finish(() => reject(new Error(`Ferramenta "${entry.name}" cancelada.`)));
    });

    child.stdout.on('data', (chunk: Buffer) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk: Buffer) => {
      stderr += chunk.toString();
      onUpdate?.({ content: [{ type: 'text', text: stderr.slice(-2000) }], details: {} });
    });
    child.on('error', (err: Error) => {
      finish(() => reject(new Error(`Não foi possível executar "${program}": ${err.message}`)));
    });
    child.on('close', (code: number | null) => {
      finish(() => {
        if (code !== 0) {
          reject(new Error(`Ferramenta "${entry.name}" falhou (exit ${code ?? 'desconhecido'}): ${stderr.slice(-1000) || 'sem stderr'}`));
          return;
        }
        const text = stdout.trim();
        if (entry.execution.output === 'json') {
          let parsed: unknown;
          try {
            parsed = JSON.parse(text);
          } catch {
            reject(new Error(`Ferramenta "${entry.name}" declara saída JSON mas produziu: ${text.slice(0, 300)}`));
            return;
          }
          // Convenção de artefato (F4): { model_text, artifact } → só model_text vai ao modelo;
          // o artefato completo viaja em details.pleiades_artifact para a UI (não infla o contexto).
          if (parsed && typeof parsed === 'object' && 'model_text' in (parsed as Record<string, unknown>)) {
            const env = parsed as { model_text?: unknown; artifact?: unknown };
            resolvePromise({
              content: [{ type: 'text', text: String(env.model_text ?? '') }],
              details: env.artifact ? { pleiades_artifact: env.artifact } : {},
            });
            return;
          }
        }
        resolvePromise({ content: [{ type: 'text', text }], details: {} });
      });
    });

    try {
      child.stdin.write(
        JSON.stringify({ arguments: params, workspace_root: workspaceRoot, config: entry.config ?? {} }),
      );
      child.stdin.end();
    } catch (err) {
      child.kill('SIGKILL');
      finish(() => reject(new Error(`Falha ao enviar argumentos: ${(err as Error).message}`)));
    }
  });
}
