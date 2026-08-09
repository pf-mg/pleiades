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
import { execFile, spawn, type ChildProcess } from 'node:child_process';
import {
  appendFileSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http';
import { homedir } from 'node:os';
import { delimiter, join } from 'node:path';
import { promisify } from 'node:util';
import {
  parseDataArtifact,
  toolSecretEnvName,
  type HarnessEventType,
  type ModelEndpoint,
  type Project,
  type SendMessageInput,
  type Session,
  type ToolRegistryEntry,
} from '@pleiades/contracts';
import { OllamaClient } from '@pleiades/core/ollama';
import { parseModelId } from '@pleiades/core/openai-compat';
import { resolveRoot } from '@pleiades/project-store/fs-workspace';
import {
  DEFAULT_ANALYSIS_ROW_LIMIT,
  DEFAULT_ANALYSIS_SAMPLE_LIMIT,
  DEFAULT_ANALYSIS_TIMEOUT_SECONDS,
  DEFAULT_PI_TIMEOUT_SECONDS,
  MAX_PI_TIMEOUT_SECONDS,
  MIN_PI_TIMEOUT_SECONDS,
  loadSettings,
} from '@pleiades/project-store/settings';
import { getProviderKeyForTools, piConfigDir, resolvePiRuntime, type PiRuntime } from './piRuntime';
import { getToolSecretsForSpawn } from './toolSecrets';
import { ensureToolsExtension, writeSessionToolRegistry } from './piToolsShim';
import { ToolApprovalWatcher, prepareSessionApprovalsDir, writeApprovalDecision } from './toolApprovals';
import { analysisDbPath, duckdbModuleDir } from './analysisEngine';

const run = promisify(execFile);
const BASE_PATHS = [
  '/opt/homebrew/bin',
  '/usr/local/bin',
  '/usr/bin',
  '/bin',
  '/usr/sbin',
  '/sbin',
];
/**
 * `--list-models` pode ser lento: quando o cache de catálogo do Pi (`models-store.json`)
 * está frio/expirado, ele busca os catálogos dos provedores pela rede antes de imprimir a
 * tabela (~16s numa medição local). Com o timeout antigo (8s) o comando morria por SIGTERM,
 * sem stderr, e a UI caía no fallback com "Command failed: ...".
 */
const PI_MODEL_LIST_TIMEOUT_MS = 60_000;
/**
 * Probe de disponibilidade (`--version`). O primeiro probe de cada boot paga o cold start
 * do Electron-as-Node — spawnar um binário de ~200MB com page cache frio já estourou os
 * 4s do timeout antigo em campo, enquanto os probes seguintes rodam em ~0.6s. Damos folga
 * na primeira tentativa e uma retentativa mais curta antes de declarar indisponível.
 */
const PI_PROBE_TIMEOUT_MS = 15_000;
const PI_PROBE_RETRY_TIMEOUT_MS = 10_000;
/**
 * Por quanto tempo um resultado NEGATIVO do probe vale. Indisponibilidade não é memoizada
 * para sempre: antes, um timeout transitório no boot travava a rota agêntica pela sessão
 * inteira do app (nada re-testava sem `force`), e o usuário via "Pi não disponível" horas
 * depois com o runtime perfeitamente saudável. Sucesso continua valendo indefinidamente.
 */
const PI_UNAVAILABLE_TTL_MS = 30_000;
/**
 * Diagnóstico do stream do Pi. O dump linha-a-linha do stdout é ferramenta de bring-up do
 * protocolo, não telemetria de regime: sozinho respondia por 96% de um `pi-harness.log` de
 * 238MB observado em campo (~1.9MB por turno), enterrando as ~420 linhas que de fato
 * diagnosticam (`run start`, `spawned`, `close`, `timeout`, `stderr`, `available()`).
 * Fica atrás de flag — e mesmo ligado registra a FORMA do evento, não o conteúdo.
 */
const PI_DEBUG_STREAM_PAYLOAD = process.env.PLEIADES_PI_DEBUG_PAYLOAD === '1';
const PI_DEBUG_STREAM = process.env.PLEIADES_PI_DEBUG === '1' || PI_DEBUG_STREAM_PAYLOAD;
/** Acima disto o log rotaciona para `pi-harness.log.1` (uma geração) na próxima escrita. */
const PI_LOG_MAX_BYTES = 5 * 1024 * 1024;
/** Amostragem da checagem de tamanho: um `statSync` por linha custaria mais que o append. */
const PI_LOG_SIZE_CHECK_EVERY = 512;
/** `ollama list` é local: se demorar, o Ollama não está saudável — não vale esperar. */
const OLLAMA_LIST_TIMEOUT_MS = 8000;
const FALLBACK_PI_MODELS = ['openai-codex/gpt-5.5', 'openai-codex/gpt-5.4', 'openai-codex/gpt-5.4-mini'];
const PLEIADES_SERVER_PI_PROVIDER = 'pleiades-server';
/** Prefixo dos provedores OpenAI-compat registrados no Pi, todos apontando para a ponte. */
const OPENAI_COMPAT_PI_PREFIX = 'pleiades-oc-';
/** Rota da ponte que serve um provedor configurado: /oc/<providerId>/v1/chat/completions. */
const BRIDGE_OC_PREFIX = '/oc/';

/**
 * Encaminhador dos provedores OpenAI-compat, injetado pelo `realBackend` (que é quem tem o
 * `ProviderRegistry` em mãos). Fica atrás de um setter — mesmo padrão de `setAppletInfer` —
 * porque o `piHarness` não pode depender do registro sem inverter a direção do import.
 *
 * Devolver `null` significa "provedor não utilizável agora" (desconhecido, desabilitado ou
 * suspenso por troca de certificado): a ponte responde 503 e o turno falha em vez de sair
 * por um caminho que o usuário não autorizou.
 */
export type OpenAiCompatForwarder = (
  providerId: string,
  payload: string,
) => Promise<{ status: number; contentType: string; body: string } | null>;
let openAiCompatForwarder: OpenAiCompatForwarder | null = null;
export function setOpenAiCompatForwarder(fn: OpenAiCompatForwarder | null): void {
  openAiCompatForwarder = fn;
}
let pleiadesBridgeServer: Server | null = null;
let pleiadesBridgeUrl: string | null = null;
/** Partida em voo — deduplica chamadas concorrentes a `ensurePleiadesServerBridge`. */
let pleiadesBridgeStarting: Promise<string> | null = null;

type Emit = (session_id: string, type: HarnessEventType, payload: unknown) => void;
type JsonRecord = Record<string, unknown>;

export class PiHarness {
  private emit: Emit;
  private cachedAvailable: boolean | null = null;
  /** Instante (epoch ms) até o qual um `cachedAvailable === false` continua valendo. */
  private unavailableUntil = 0;
  /** Probe em andamento, compartilhado por chamadas concorrentes (ver `available`). */
  private probeInFlight: Promise<boolean> | null = null;
  private runtime: PiRuntime = resolvePiRuntime();
  private cachedModels: ModelEndpoint[] | null = null;
  private pendingPermissions = new Map<string, (d: 'approved' | 'denied') => void>();
  /** F7 Fase 3 — gate de rede vale pela sessão: tools já aprovadas não perguntam de novo. */
  private sessionNetworkGrants = new Map<string, Set<string>>();
  /** Child process currently running a turn, keyed by session — lets `stopGeneration` reach it. */
  private runningProcesses = new Map<string, ChildProcess>();
  /** Sessions whose process was killed by an explicit user Stop (vs. a real crash/timeout). */
  private stoppedByUser = new Set<string>();

  constructor(emit: Emit) {
    this.emit = emit;
  }

  /**
   * Sanity-check do runtime do Pi. No modo embutido o `cli.js` está dentro do bundle,
   * então isto valida que o runtime Node do Electron consegue executá-lo (detecta um
   * bundle quebrado), em vez de checar instalação no PATH como na v0.
   *
   * Disponível é cacheado para sempre; indisponível só vale por `PI_UNAVAILABLE_TTL_MS`,
   * para que uma falha transitória se recupere sozinha em vez de degradar a sessão inteira.
   */
  async available(force = false): Promise<boolean> {
    if (!force) {
      if (this.cachedAvailable === true) return true;
      if (this.cachedAvailable === false && Date.now() < this.unavailableUntil) return false;
    }
    // O boot dispara vários chamadores quase ao mesmo tempo; sem isto cada um spawnava seu
    // próprio Electron, e é justamente essa concorrência que piora o cold start que
    // derrubava o probe. Todos compartilham o mesmo probe em andamento.
    this.probeInFlight ??= this.probeRuntime().finally(() => {
      this.probeInFlight = null;
    });
    return this.probeInFlight;
  }

  /** Executa o probe de fato: `--version`, com uma retentativa se a primeira for timeout. */
  private async probeRuntime(): Promise<boolean> {
    for (const timeout of [PI_PROBE_TIMEOUT_MS, PI_PROBE_RETRY_TIMEOUT_MS]) {
      try {
        await this.runPi(['--version'], timeout);
        this.cachedAvailable = true;
        this.unavailableUntil = 0;
        return true;
      } catch (err) {
        writePiDebug(
          `available() falhou (source=${this.runtime.source}): ${describeExecFailure(err, timeout)}`,
        );
        // Só timeout merece retentativa: bundle quebrado, ENOENT ou erro de carga do módulo
        // falham rápido e de forma determinística — insistir só atrasaria a degradação honesta.
        if (!isTimeoutFailure(err)) break;
      }
    }
    this.cachedAvailable = false;
    this.unavailableUntil = Date.now() + PI_UNAVAILABLE_TTL_MS;
    return false;
  }

  commandLabel(): string {
    if (this.runtime.source === 'embedded') {
      return this.runtime.version ? `Pi embutido v${this.runtime.version}` : 'Pi embutido';
    }
    if (this.runtime.source === 'managed') {
      return this.runtime.version ? `Pi atualizado v${this.runtime.version}` : 'Pi atualizado';
    }
    return 'pi (sistema)';
  }

  /** Re-resolve o runtime após instalar/reverter uma versão gerenciada (piUpdater). */
  refreshRuntime(): void {
    this.runtime = resolvePiRuntime();
    this.cachedAvailable = null;
    this.unavailableUntil = 0;
    this.cachedModels = null;
  }

  /** Executa o Pi capturando stdout (para --version / --list-models). */
  private async runPi(args: string[], timeout: number): Promise<{ stdout: string; stderr: string }> {
    const rt = this.runtime;
    return run(rt.command, [...rt.prefixArgs, ...args], {
      timeout,
      shell: rt.source === 'system' && process.platform === 'win32',
      env: { ...process.env, ...rt.env, PATH: augmentedPath() },
    });
  }

  /** Spawna o Pi em modo streaming (turnos agênticos). */
  private spawnPi(args: string[], cwd: string, extraEnv: NodeJS.ProcessEnv = {}) {
    const rt = this.runtime;
    return spawn(rt.command, [...rt.prefixArgs, ...args], {
      cwd,
      shell: rt.source === 'system' && process.platform === 'win32',
      env: { ...process.env, ...rt.env, PATH: augmentedPath(), ...extraEnv },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  }

  async canRunAgentic(): Promise<boolean> {
    return this.available();
  }

  async listProviderModels(force = false): Promise<ModelEndpoint[]> {
    if (!force && this.cachedModels) return this.cachedModels;
    if (!(await this.available(force))) {
      this.cachedModels = fallbackPiModels(false, 'Runtime do Pi embutido indisponível');
      return this.cachedModels;
    }

    // Make sure Pi knows about whatever models the user has pulled into Ollama,
    // by (re)generating <PI_CODING_AGENT_DIR>/models.json before we ask Pi to list models.
    await ensureOllamaProvider();

    try {
      const { stdout } = await this.runPi(['--list-models'], PI_MODEL_LIST_TIMEOUT_MS);
      const parsed = parsePiModelTable(stdout);
      this.cachedModels = parsed.length > 0 ? parsed : fallbackPiModels(true, null);
    } catch (err) {
      const reason = `Não foi possível listar modelos do Pi: ${describePiExecError(err)}`;
      writePiDebug(`listProviderModels falhou: ${(err as Error).message}`);
      this.cachedModels = fallbackPiModels(false, reason);
    }
    return this.cachedModels;
  }

  resolvePermission(requestId: string, decision: 'approved' | 'denied'): void {
    this.pendingPermissions.get(requestId)?.(decision);
    this.pendingPermissions.delete(requestId);
  }

  /**
   * Stops the turn running for a session — kills the Pi subprocess. `run()`'s `close` handler
   * checks `stoppedByUser` and treats this as a clean finish (persists whatever streamed so
   * far) instead of a failure. Returns false if no turn is running for that session.
   */
  stopGeneration(sessionId: string): boolean {
    const child = this.runningProcesses.get(sessionId);
    if (!child) return false;
    this.stoppedByUser.add(sessionId);
    child.kill();
    return true;
  }

  /**
   * F5 — geração de texto "silenciosa" (sem HarnessEvents) pela rota do Pi, usada para o
   * resumo de transição. Roda sem ferramentas, sem context files e SEM --continue: o
   * resumo não deve poluir (nem depender) do diretório de sessão do Pi.
   */
  async generateQuiet(session: Session, prompt: string): Promise<string> {
    if (!(await this.available())) throw new Error('Runtime do Pi indisponível');
    await ensurePleiadesServerProvider(session);
    await ensureOpenAiCompatProvider(session);
    const args = ['--print', '--no-tools', '--no-context-files'];
    const model = modelForPi(session);
    if (model) args.push('--model', model);
    args.push(prompt);
    writePiDebug(`generateQuiet sid=${session.session_id} model=${model ?? 'default'} promptChars=${prompt.length}`);
    const { stdout } = await this.runPi(args, piTimeoutMs());
    const text = stdout.trim();
    if (!text) throw new Error('O Pi não retornou texto para o resumo.');
    return text;
  }

  async run(
    session: Session,
    input: SendMessageInput,
    project: Project | null,
    messageId: string,
    persist: (text: string) => void,
    persona: PiPersonaContext | null = null,
    tools: ToolRegistryEntry[] | null = null,
    options: PiRunOptions = {},
  ): Promise<PiRunResult> {
    if (!(await this.available())) throw new Error('Runtime do Pi indisponível');
    await ensurePleiadesServerProvider(session);
    await ensureOpenAiCompatProvider(session);

    const command = this.commandLabel();
    const args = piArgs(session, input, !!project, persona, project ? [] : (tools ?? []).map((t) => t.name));
    const cwd = project ? resolveRoot(project.root_path) : standaloneSessionDir(session.session_id);

    // F7 — ferramentas por sessão (com projeto OU avulsa): o registro é regravado a cada
    // turno (mesmo vazio, para não ressuscitar ferramentas desabilitadas) e o shim o lê
    // via env var. Em avulsa, o workspace_root das ferramentas é o cwd por sessão.
    const extraEnv: NodeJS.ProcessEnv = {};
    let approvalWatcher: ToolApprovalWatcher | null = null;
    const turnApprovalIds = new Set<string>();
    {
      ensureToolsExtension();
      extraEnv.PLEIADES_TOOLS_REGISTRY = writeSessionToolRegistry(session.session_id, cwd, tools ?? []);
      // F7 Fase 3 — gates de escrita/rede: o shim pede aprovação por arquivos neste dir;
      // o watcher entrega o pedido à UI (permission_request) e resolvePermission decide.
      const approvalsDir = prepareSessionApprovalsDir(session.session_id);
      extraEnv.PLEIADES_TOOL_APPROVALS_DIR = approvalsDir;
      approvalWatcher = new ToolApprovalWatcher(approvalsDir, (req) => {
        const sid = session.session_id;
        if (req.kind === 'network' && this.sessionNetworkGrants.get(sid)?.has(req.tool_name)) {
          writeApprovalDecision(approvalsDir, req.request_id, 'approved');
          return;
        }
        turnApprovalIds.add(req.request_id);
        this.pendingPermissions.set(req.request_id, (decision) => {
          if (decision === 'approved' && req.kind === 'network') {
            const grants = this.sessionNetworkGrants.get(sid) ?? new Set<string>();
            grants.add(req.tool_name);
            this.sessionNetworkGrants.set(sid, grants);
          }
          writeApprovalDecision(approvalsDir, req.request_id, decision);
          turnApprovalIds.delete(req.request_id);
        });
        this.emit(sid, 'permission_request', {
          request_id: req.request_id,
          session_id: sid,
          kind: req.kind,
          summary:
            req.kind === 'write'
              ? `A ferramenta "${req.tool_title}" quer escrever no workspace.`
              : `A ferramenta "${req.tool_title}" quer acessar a rede (vale para o resto da sessão).`,
          destination: req.kind === 'network' ? 'rede declarada no manifesto da ferramenta' : null,
          affected_paths: req.affected_paths,
          reason: `Permissão "${req.kind === 'write' ? 'workspace_write' : 'network'}" declarada no manifesto de ${req.tool_name}.`,
          command: null,
        });
      });
      if (project) {
        // F4 — ferramentas de análise (só com projeto, D3): o subprocess read-only precisa do
        // DuckDB do projeto e do caminho absoluto do módulo nativo (o shim repassa PLEIADES_*).
        extraEnv.PLEIADES_ANALYSIS_DB = analysisDbPath(project.project_id);
        try {
          extraEnv.PLEIADES_DUCKDB_MODULE = duckdbModuleDir();
        } catch (err) {
          writePiDebug(`duckdbModuleDir indisponível: ${(err as Error).message}`);
        }
        // F4 Fase 3 — limites de análise configuráveis (settings.json); os scripts .mjs caem
        // nos mesmos defaults se a env var não vier definida.
        const analysisSettings = loadSettings();
        extraEnv.PLEIADES_ANALYSIS_ROW_LIMIT = String(analysisSettings.analysisRowLimit ?? DEFAULT_ANALYSIS_ROW_LIMIT);
        extraEnv.PLEIADES_ANALYSIS_SAMPLE_LIMIT = String(
          analysisSettings.analysisSampleLimit ?? DEFAULT_ANALYSIS_SAMPLE_LIMIT,
        );
        extraEnv.PLEIADES_ANALYSIS_TIMEOUT_MS = String(
          1000 * (analysisSettings.analysisTimeoutSeconds ?? DEFAULT_ANALYSIS_TIMEOUT_SECONDS),
        );
      }
      // F7 — ferramentas que chamam o OpenRouter diretamente (ex.: gerar_imagem) recebem a
      // chave já configurada em Ajustes via env PLEIADES_* (o shim repassa ao subprocess).
      // O Pi em si já lê essa chave do auth.json, então não há exposição nova no spawn;
      // refinamento futuro: repassar só quando alguma ferramenta do turno declarar precisar.
      const openRouterKey = getProviderKeyForTools('openrouter');
      if (openRouterKey) extraEnv.PLEIADES_OPENROUTER_API_KEY = openRouterKey;
      // Config F7 — segredos declarados no manifesto (campos `secret`): entram como env
      // PLEIADES_TOOL_<NOME>_<CAMPO>. O shim (v3) filtra por prefixo, então cada subprocess
      // só enxerga os segredos da própria ferramenta. Valores nunca vão a logs.
      for (const entry of tools ?? []) {
        const secretKeys = entry.secret_config_keys ?? [];
        if (secretKeys.length === 0) continue;
        const secrets = getToolSecretsForSpawn(entry.tool_package_id);
        for (const key of secretKeys) {
          if (secrets[key]) extraEnv[toolSecretEnvName(entry.name, key)] = secrets[key];
        }
      }
    }
    const toolCallId = `pi_${Date.now().toString(36)}`;
    let full = '';
    let stderr = '';
    let stdoutBuffer = '';
    let jsonLineCount = 0;
    let lastActivityAt = Date.now();
    let stopped = false;
    const logLines = [`cwd: ${cwd}`, `comando: ${command} ${redactArgs(args).join(' ')}`];
    writePiDebug(`run start sid=${session.session_id} cwd=${cwd} command=${command} args=${JSON.stringify(redactArgs(args))}`);

    // Modelo de assinatura vem como `<provedor>/<modelo>` (ex.: anthropic/claude-...);
    // o rótulo mostra só o provedor. Sem `/` (ou id vazio), cai para o id inteiro.
    const startupLabel =
      session.provider === 'pi_authenticated_provider'
        ? `Usando API ${(session.model.split('/')[0] || session.model).toUpperCase()}`
        : 'Iniciando harness Pi';
    this.emit(session.session_id, 'message', {
      message_id: messageId,
      role: 'assistant',
      streaming: true,
      model: session.model,
      inference_path: session.inference_path,
      // Aviso de procedência do turno: é metadado da execução, não fala do assistente —
      // por isso viaja em campo próprio e NÃO como token. Assim fica fora do conteúdo
      // copiado (botão Copiar / exportação em Markdown) e do texto persistido, que já
      // nunca o incluía — a bolha recarregada e a copiada passam a ser a mesma coisa.
      startup_notice: { label: startupLabel, cwd },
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

    try {
    await new Promise<void>((resolve, reject) => {
      const child = this.spawnPi(args, cwd, extraEnv);
      this.runningProcesses.set(session.session_id, child);
      writePiDebug(`spawned pid=${child.pid ?? 'unknown'}`);
      const startedAt = Date.now();
      let timedOut = false;
      const emitProcessLog = (line: string): void => {
        lastActivityAt = Date.now();
        logLines.push(line);
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'running',
          log_lines: logLines.slice(-12),
        });
      };
      const timeout = setTimeout(() => {
        timedOut = true;
        writePiDebug(`timeout sid=${session.session_id} after=${piTimeoutMs()}ms stderr=${stderr.slice(-1000)}`);
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'failed',
          log_lines: [`timeout após ${Math.round(piTimeoutMs() / 1000)}s`],
        });
        child.kill();
        reject(new Error(`Pi sem resposta após ${Math.round(piTimeoutMs() / 1000)}s`));
      }, piTimeoutMs());
      const heartbeat = setInterval(() => {
        const elapsed = ((Date.now() - startedAt) / 1000).toFixed(0);
        const idle = ((Date.now() - lastActivityAt) / 1000).toFixed(0);
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'running',
          log_lines: [...logLines, `aguardando eventos do Pi... ${elapsed}s (linhas JSON: ${jsonLineCount}, ocioso: ${idle}s)`].slice(-12),
        });
      }, 3000);
      if (heartbeat.unref) heartbeat.unref();

      child.stdout.setEncoding('utf8');
      child.stderr.setEncoding('utf8');

      child.stdout.on('data', (chunk: string) => {
        stdoutBuffer += chunk;
        let nl: number;
        while ((nl = stdoutBuffer.indexOf('\n')) >= 0) {
          const line = stdoutBuffer.slice(0, nl).trim();
          stdoutBuffer = stdoutBuffer.slice(nl + 1);
          if (!line) continue;
          jsonLineCount += 1;
          lastActivityAt = Date.now();
          writePiStreamDebug('stdout line', jsonLineCount, line);
          const handled = handlePiJsonLine(line, {
            sessionId: session.session_id,
            messageId,
            emit: this.emit,
            appendText: (delta) => {
              full += delta;
              if (!options.deferAssistant) {
                this.emit(session.session_id, 'token', { message_id: messageId, text: delta });
              }
            },
            updateProcessLog: emitProcessLog,
          });
          if (!handled) {
            full += `${line}\n`;
            if (!options.deferAssistant) {
              this.emit(session.session_id, 'token', { message_id: messageId, text: `${line}\n` });
            }
          }
        }
      });
      child.stderr.on('data', (chunk: string) => {
        stderr += chunk;
        writePiDebug(`stderr: ${chunk.slice(0, 1200)}`);
        logLines.push(...chunk.split(/\r?\n/).filter(Boolean).slice(-6));
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'running',
          log_lines: logLines.slice(-12),
        });
      });
      child.on('error', (err) => {
        this.runningProcesses.delete(session.session_id);
        clearTimeout(timeout);
        clearInterval(heartbeat);
        writePiDebug(`child error: ${err.message}`);
        this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'failed',
          log_lines: [`erro ao iniciar: ${err.message}`],
        });
        reject(err);
      });
      child.on('close', (code) => {
        this.runningProcesses.delete(session.session_id);
        const stoppedByUser = this.stoppedByUser.delete(session.session_id);
        stopped = stoppedByUser;
        if (timedOut) return;
        clearTimeout(timeout);
        clearInterval(heartbeat);
        const tail = stdoutBuffer.trim();
        if (tail) {
          jsonLineCount += 1;
          writePiStreamDebug('stdout tail', jsonLineCount, tail);
          const handled = handlePiJsonLine(tail, {
            sessionId: session.session_id,
            messageId,
            emit: this.emit,
            appendText: (delta) => {
              full += delta;
              if (!options.deferAssistant) {
                this.emit(session.session_id, 'token', { message_id: messageId, text: delta });
              }
            },
            updateProcessLog: (line) => logLines.push(line),
          });
          if (!handled) full += `${tail}\n`;
        }
        const elapsed = ((Date.now() - startedAt) / 1000).toFixed(1);
        writePiDebug(`close code=${code} elapsed=${elapsed}s jsonLines=${jsonLineCount} textLength=${full.length} stderrLength=${stderr.length}`);
        const lines = [
          `finalizado em ${elapsed}s`,
          `linhas JSON recebidas: ${jsonLineCount}`,
          ...(stderr.trim() ? [`stderr: ${stderr.trim().slice(-2000)}`] : []),
        ];
        if (code === 0 || stoppedByUser) {
          this.emit(session.session_id, 'tool_call_end', {
          tool_call_id: toolCallId,
          status: 'succeeded',
            log_lines: stoppedByUser ? [...logLines, 'interrompido pelo usuário'] : [...logLines, ...lines].slice(-16),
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
    } finally {
      // F7 Fase 3 — o turno acabou (sucesso, falha ou stop): fecha o watcher e descarta
      // aprovações pendentes deste turno (o shim que as pediu já morreu com o Pi).
      approvalWatcher?.dispose();
      for (const id of turnApprovalIds) this.pendingPermissions.delete(id);
    }

    const content = full.trimEnd() || 'Pi terminou a execução sem emitir uma mensagem final em texto. Verifique os logs de ferramenta acima para detalhes.';
    if (!options.deferAssistant) {
      persist(content);
      this.emit(session.session_id, 'done', { message_id: messageId });
    }
    return { content, stopped };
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
  // Precedence: env override (ms) → persisted UI setting (s) → default. The setting is
  // clamped to a sane range so a typo can't disable or absurdly inflate the timeout.
  const envRaw = Number(process.env.PLEIADES_PI_TIMEOUT_MS);
  if (Number.isFinite(envRaw) && envRaw > 0) return envRaw;
  const seconds = loadSettings().piTimeoutSeconds ?? DEFAULT_PI_TIMEOUT_SECONDS;
  const clamped = Math.min(MAX_PI_TIMEOUT_SECONDS, Math.max(MIN_PI_TIMEOUT_SECONDS, seconds));
  return clamped * 1000;
}

function redactArgs(args: string[]): string[] {
  return args.map((arg) => (arg.length > 180 ? `${arg.slice(0, 180)}...` : arg));
}

/** Instruções e skills da persona ativa, materializadas como flags do Pi (F1 §4.1). */
export interface PiPersonaContext {
  /** system_prompt da persona — vai em --append-system-prompt a cada turno. */
  prompt: string;
  /** Pastas de skills habilitadas pela persona (--no-skills + --skill <dir>). */
  skillDirs: string[];
  /** Libera somente `read` numa avulsa que precisa navegar skills ou conhecimento. */
  allowRead?: boolean;
}

export interface PiRunOptions {
  /** Acumula texto sem emitir/persistir; o chamador valida pós-condições antes de publicá-lo. */
  deferAssistant?: boolean;
}

export interface PiRunResult {
  content: string;
  stopped: boolean;
}

/** Exportada para teste: é aqui que o isolamento de skills chega ao runtime (F19 §7.3). */
export function piArgs(
  session: Session,
  input: SendMessageInput,
  projectScoped: boolean,
  persona: PiPersonaContext | null,
  standaloneToolNames: string[] = [],
): string[] {
  // Pi 0.74.x has no --session-id/--name/--approve flags. We give each PLEIADES
  // session its own session-dir so Pi stores its .jsonl there, and resume it with
  // --continue on later turns. In --print mode Pi runs tools without any approval
  // flag, so project-scoped turns just keep the default (tools on).
  const sessionDir = piSessionDir(session);
  const args = ['--print', '--mode', 'json', '--session-dir', sessionDir];
  if (hasExistingPiSession(sessionDir)) {
    args.push('--continue');
  }
  const skillDirs = persona?.skillDirs ?? [];
  if (!projectScoped) {
    // Conversa avulsa: sem AGENTS.md/CLAUDE.md e sem as tools nativas do Pi (bash/write/edit) —
    // só a allowlist com as ferramentas F7 habilitadas na sessão e `read` quando há skills
    // ou wiki do Workspace (o modelo lê esses arquivos do disco). Sem nada habilitado,
    // mantém o corte antigo.
    args.push('--no-context-files');
    const allowRead = skillDirs.length > 0 || persona?.allowRead === true;
    const allow = [...(allowRead ? ['read'] : []), ...standaloneToolNames];
    if (allow.length === 0) args.push('--no-tools');
    else args.push('--tools', allow.join(','));
  }
  if (persona?.prompt) {
    // O system prompt do Pi é reconstruído a cada execução, então a flag precisa ir em
    // TODO turno (inclusive com --continue) — stateless, nada gravado em disco (F1 §4.1).
    args.push('--append-system-prompt', persona.prompt);
  }
  /**
   * Skills SEMPRE explícitas (F19 §7.3) — `--no-skills` desliga a descoberta automática e
   * cada pasta entra por `--skill`, que é aditivo mesmo assim.
   *
   * Antes, uma conversa DE PROJETO sem persona não recebia `--no-skills`, e o Pi varria
   * `<PI_CODING_AGENT_DIR>/skills` sozinho. Com skills instaladas por Workspace, aquela
   * varredura é o único caminho capaz de carregar a skill de outro ambiente — e é a razão
   * de esta ser a única mudança de runtime da fase.
   *
   * Efeito colateral deliberado: o carregamento passa a ser opt-in também em projeto. A
   * conversa nasce semeada com `default_skill_ids` do projeto e as da persona, então o
   * caminho normal não muda; o que some é a skill que nunca foi habilitada em lugar nenhum
   * e entrava só porque estava no disco.
   */
  args.push('--no-skills');
  for (const dir of skillDirs) args.push('--skill', dir);

  const model = modelForPi(session);
  if (model) args.push('--model', model);

  // Só menções anexadas (botão "+") viram argumento `@arquivo` (Pi lê o conteúdo de fato).
  // Um "@" digitado/autocompletado sem anexar é só texto em input.content — referência, sem
  // leitura de arquivo pelo Pi.
  for (const mention of input.mentions) {
    if (mention.attach) args.push(`@${mention.relative_path}`);
  }
  // F11 — imagens coladas: o Pi detecta imagem por conteúdo num `@arquivo` e a embute como
  // bloco multimodal para o provedor (file-processor.js, validado no spike da spec §8).
  for (const image of input.images ?? []) {
    args.push(`@${image.relative_path}`);
  }
  args.push(input.content);
  return args;
}

/**
 * Nome do modelo como o Pi o conhece. Exportado para teste: é o ponto em que um modelo de
 * servidor OpenAI-compat deixava de ter `--model` (e o turno saía no padrão do Pi, calado).
 */
export function modelForPi(session: Session): string | null {
  if (session.provider === 'local') return `ollama/${session.model}`;
  if (session.provider === 'pleiades_server') return `${PLEIADES_SERVER_PI_PROVIDER}/${session.model}`;
  if (session.provider === 'pi_authenticated_provider') return session.model;
  if (session.provider === 'openai_compatible') {
    // F16 + F6: o modelo vive num servidor configurado pelo usuário. O id é namespaced
    // (`<provider>::<modelo>`); no Pi ele vira `<provedor-da-ponte>/<modelo remoto>`.
    const { providerId, remoteId } = parseModelId(session.model);
    return providerId ? `${OPENAI_COMPAT_PI_PREFIX}${providerId}/${remoteId}` : null;
  }
  return null;
}

/** Raiz antiga (compartilhada) das conversas avulsas — mantida para ler imagens antigas. */
export function standaloneLegacyRoot(): string {
  return join(homedir(), '.pleiades', 'pi-standalone');
}

/**
 * Cwd do Pi por conversa avulsa (D2 do estudo skills/tools): diretório isolado por sessão,
 * que também é o workspace_root das ferramentas F7 — o gate de escrita e o bloqueio de
 * caminhos do shim valem contra ele, sem vazar entre conversas.
 */
export function standaloneSessionDir(sessionId: string): string {
  const dir = join(standaloneLegacyRoot(), sessionId);
  mkdirSync(dir, { recursive: true });
  return dir;
}

function piSessionDir(session: Session): string {
  const dir = join(homedir(), '.pleiades', 'pi-sessions', session.session_id, piSessionRouteKey(session));
  mkdirSync(dir, { recursive: true });
  return dir;
}

function piSessionRouteKey(session: Session): string {
  return `${session.provider}-${session.model}`.replace(/[^a-z0-9._-]+/gi, '_').slice(0, 96);
}

function hasExistingPiSession(dir: string): boolean {
  try {
    return readdirSync(dir).some((file) => file.endsWith('.jsonl'));
  } catch {
    return false;
  }
}

/**
 * Keep Pi's <PI_CODING_AGENT_DIR>/models.json in sync with the user's local Ollama models.
 * Pi does not auto-discover Ollama; it only sees models declared in models.json.
 * We read `ollama list`, drop embedding/OCR-only models (not usable as chat), and
 * rewrite the `ollama` provider block while preserving any other providers the
 * user configured by hand. Best-effort: if Ollama is absent, we leave Pi alone.
 *
 * The config dir is the isolated one we pass to the embedded Pi via PI_CODING_AGENT_DIR
 * (see piRuntime.ts), so we never clobber a user's personal ~/.pi/agent.
 */
async function ensureOllamaProvider(): Promise<void> {
  let models: string[];
  try {
    models = await listOllamaChatModels();
  } catch {
    return; /* Ollama not installed or not running — nothing to sync */
  }
  if (models.length === 0) return;
  // F11 — sem `input: ["text","image"]` no models.json o Pi assume texto puro e descarta
  // imagens com um placeholder silencioso, mesmo com modelo de visão (llava etc.).
  const visionModels = await listOllamaVisionModels();

  const dir = piConfigDir();
  const path = join(dir, 'models.json');
  const config = readModelsJson(path);
  const providers = (config.providers ??= {} as Record<string, JsonRecord>) as Record<string, JsonRecord>;
  const existing = (providers.ollama ?? {}) as JsonRecord;
  providers.ollama = {
    ...existing,
    baseUrl: existing.baseUrl ?? 'http://localhost:11434/v1',
    api: existing.api ?? 'openai-completions',
    apiKey: existing.apiKey ?? 'ollama',
    compat: existing.compat ?? { supportsDeveloperRole: false, supportsReasoningEffort: false },
    models: models.map((id) => (visionModels.has(id) ? { id, input: ['text', 'image'] } : { id })),
  };

  const next = JSON.stringify(config, null, 2);
  let current: string | null = null;
  try {
    current = readFileSync(path, 'utf8');
  } catch {
    /* file may not exist yet */
  }
  if (current === next) return; /* nothing changed — avoid needless writes */
  mkdirSync(dir, { recursive: true });
  writeFileSync(path, `${next}\n`, 'utf8');
}

/**
 * Mesma ideia da ponte do PLEIADES Server, para um servidor OpenAI-compat configurado pelo
 * usuário (F16): o Pi ganha um provedor apontando para 127.0.0.1 com chave fictícia, e o
 * app faz a chamada real com o certificado fixado e a chave do cofre.
 *
 * Sem isto, `modelForPi` devolvia `null` para esses modelos e `piArgs` rodava SEM `--model`
 * — o turno de projeto saía no modelo padrão do Pi, calado. Num lote de rotina isso
 * significaria processar a pasta inteira no modelo errado sem nenhum sinal.
 */
async function ensureOpenAiCompatProvider(session: Session): Promise<void> {
  if (session.provider !== 'openai_compatible') return;
  const { providerId, remoteId } = parseModelId(session.model);
  if (!providerId) {
    throw new Error(`Modelo "${session.model}" não identifica o servidor OpenAI-compat de origem.`);
  }
  const bridgeUrl = await ensurePleiadesServerBridge();
  const piProvider = `${OPENAI_COMPAT_PI_PREFIX}${providerId}`;

  const dir = piConfigDir();
  const path = join(dir, 'models.json');
  const config = readModelsJson(path);
  const providers = (config.providers ??= {} as Record<string, JsonRecord>) as Record<string, JsonRecord>;
  const existing = (providers[piProvider] ?? {}) as JsonRecord;
  const existingModels = Array.isArray(existing.models) ? existing.models : [];
  const ids = new Set(
    existingModels
      .map((model) => (model && typeof model === 'object' ? (model as JsonRecord).id : null))
      .filter((id): id is string => typeof id === 'string' && id.length > 0),
  );
  ids.add(remoteId);

  providers[piProvider] = {
    ...existing,
    // A chave real NUNCA entra aqui: quem autentica no servidor do usuário é o cliente do
    // app, do outro lado da ponte. Este arquivo fica em disco em texto puro.
    baseUrl: `${bridgeUrl}${BRIDGE_OC_PREFIX}${encodeURIComponent(providerId)}/v1`,
    api: existing.api ?? 'openai-completions',
    apiKey: 'pleiades-local-bridge',
    authHeader: true,
    models: Array.from(ids).map((id) => ({ id })),
  };

  const next = JSON.stringify(config, null, 2);
  let current: string | null = null;
  try {
    current = readFileSync(path, 'utf8');
  } catch {
    /* file may not exist yet */
  }
  if (current === next) return;
  mkdirSync(dir, { recursive: true });
  writeFileSync(path, `${next}\n`, 'utf8');
}

/**
 * Project sessions are executed by Pi so workspace tools stay available. When the selected
 * model is governed by PLEIADES Server, Pi must call the server's OpenAI-compatible endpoint
 * instead of treating the model as a local Ollama model.
 */
async function ensurePleiadesServerProvider(session: Session): Promise<void> {
  if (session.provider !== 'pleiades_server') return;
  const settings = loadSettings();
  if (!settings.apiUrl || !settings.applicationApiKey) {
    throw new Error('PLEIADES Server conectado sem Application API Key disponível para o Pi.');
  }
  const bridgeUrl = await ensurePleiadesServerBridge();

  const dir = piConfigDir();
  const path = join(dir, 'models.json');
  const config = readModelsJson(path);
  const providers = (config.providers ??= {} as Record<string, JsonRecord>) as Record<string, JsonRecord>;
  const existing = (providers[PLEIADES_SERVER_PI_PROVIDER] ?? {}) as JsonRecord;
  const existingModels = Array.isArray(existing.models) ? existing.models : [];
  const ids = new Set(
    existingModels
      .map((model) => (model && typeof model === 'object' ? (model as JsonRecord).id : null))
      .filter((id): id is string => typeof id === 'string' && id.length > 0),
  );
  ids.add(session.model);

  providers[PLEIADES_SERVER_PI_PROVIDER] = {
    ...existing,
    baseUrl: `${bridgeUrl}/v1`,
    api: existing.api ?? 'openai-completions',
    apiKey: 'pleiades-local-bridge',
    authHeader: true,
    compat: {
      ...((existing.compat && typeof existing.compat === 'object' ? existing.compat : {}) as JsonRecord),
      supportsDeveloperRole: false,
      supportsReasoningEffort: false,
      supportsUsageInStreaming: false,
    },
    models: Array.from(ids).map((id) => ({ id })),
  };

  const next = JSON.stringify(config, null, 2);
  let current: string | null = null;
  try {
    current = readFileSync(path, 'utf8');
  } catch {
    /* file may not exist yet */
  }
  if (current === next) return;
  mkdirSync(dir, { recursive: true });
  writeFileSync(path, `${next}\n`, 'utf8');
}

/**
 * Ponte local (uma por processo). O `await` do `listen` é uma janela: sem memoizar a
 * promessa, dois turnos que começam juntos — dois itens de uma rotina paralela, ou dois
 * runs simultâneos, que já acontecem hoje — entram os dois no caminho de criação, sobem
 * DOIS servidores e o primeiro vaza ouvindo sem referência. Mesmo padrão do `probeInFlight`.
 */
async function ensurePleiadesServerBridge(): Promise<string> {
  if (pleiadesBridgeServer && pleiadesBridgeUrl) return pleiadesBridgeUrl;
  pleiadesBridgeStarting ??= (async () => {
    const server = createServer((req, res) => {
      void handlePleiadesBridgeRequest(req, res);
    });
    const url = await new Promise<string>((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', () => {
        server.off('error', reject);
        const addr = server.address();
        if (!addr || typeof addr === 'string') {
          reject(new Error('não foi possível iniciar a ponte local do PLEIADES Server'));
          return;
        }
        resolve(`http://127.0.0.1:${addr.port}`);
      });
    });
    pleiadesBridgeServer = server;
    pleiadesBridgeUrl = url;
    writePiDebug(`pleiades bridge listening at ${url}`);
    return url;
  })().catch((err: unknown) => {
    // Falha não pode ficar memoizada: a próxima tentativa recomeça do zero.
    pleiadesBridgeStarting = null;
    throw err;
  });
  return pleiadesBridgeStarting;
}

/** Sobe a ponte e devolve a URL — só para teste (a produção passa por `ensure*Provider`). */
export function __startBridgeForTests(): Promise<string> {
  return ensurePleiadesServerBridge();
}
/** URL da ponte já iniciada — só para teste. */
export function __bridgeUrlForTests(): string | null {
  return pleiadesBridgeUrl;
}

async function handlePleiadesBridgeRequest(req: IncomingMessage, res: ServerResponse): Promise<void> {
  try {
    if (req.method === 'POST' && req.url?.startsWith(BRIDGE_OC_PREFIX)) {
      await handleOpenAiCompatBridgeRequest(req, res);
      return;
    }
    if (req.method !== 'POST' || req.url !== '/v1/chat/completions') {
      res.writeHead(404, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ error: 'not_found' }));
      return;
    }
    const settings = loadSettings();
    if (!settings.apiUrl || !settings.applicationApiKey) {
      res.writeHead(503, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ error: 'pleiades_server_not_configured' }));
      return;
    }

    const input = JSON.parse(await readRequestBody(req)) as JsonRecord;
    const wantsStream = input.stream === true;
    const upstreamBody = nonStreamingUpstreamBody(input);
    const messages = Array.isArray(input.messages) ? input.messages : [];
    const approxChars = JSON.stringify(messages).length;
    writePiDebug(
      `pleiades bridge request model=${String(input.model ?? '')} stream=${wantsStream} messages=${messages.length} approxMessageChars=${approxChars}`,
    );
    const upstream = await fetch(`${settings.apiUrl.replace(/\/$/, '')}/v1/chat/completions`, {
      method: 'POST',
      headers: {
        accept: 'application/json',
        authorization: `Bearer ${settings.applicationApiKey}`,
        'content-type': 'application/json',
      },
      body: JSON.stringify(upstreamBody),
    });
    const text = await upstream.text();
    if (!upstream.ok) {
      writePiDebug(`pleiades bridge upstream ${upstream.status}: ${text.slice(0, 1200) || '(empty body)'}`);
      if (wantsStream) {
        const detail = describePleiadesUpstreamError(upstream.status, text);
        writeOpenAiSse(res, String(input.model ?? ''), `⚠️ PLEIADES Server recusou a chamada: ${detail}`);
        return;
      }
      res.writeHead(upstream.status, { 'content-type': upstream.headers.get('content-type') ?? 'application/json' });
      res.end(text);
      return;
    }
    const completion = JSON.parse(text) as JsonRecord;
    if (!wantsStream) {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify(completion));
      return;
    }

    writeOpenAiCompletionSse(res, completion, String(input.model ?? ''));
  } catch (err) {
    writePiDebug(`pleiades bridge error: ${(err as Error).message}`);
    if (!res.headersSent) res.writeHead(500, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: 'pleiades_bridge_error', message: (err as Error).message }));
  }
}

/**
 * `/oc/<providerId>/v1/chat/completions` — o Pi manda aqui, e quem fala com o servidor do
 * usuário é o cliente do app, com certificado fixado e chave do cofre (§C da decisão de
 * 2026-08-06). A requisição atravessa com `tools`; se o Pi pedir streaming, a completion
 * não-streaming do servidor é convertida em SSE sem perder `tool_calls`.
 */
async function handleOpenAiCompatBridgeRequest(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const rest = (req.url ?? '').slice(BRIDGE_OC_PREFIX.length);
  const providerId = decodeURIComponent(rest.split('/')[0] ?? '');
  if (!providerId || !rest.endsWith('/v1/chat/completions')) {
    res.writeHead(404, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: 'not_found' }));
    return;
  }
  if (!openAiCompatForwarder) {
    res.writeHead(503, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: 'openai_compat_bridge_unavailable' }));
    return;
  }
  const raw = await readRequestBody(req);
  const input = JSON.parse(raw) as JsonRecord;
  const wantsStream = input.stream === true;
  // Upstream sempre sem streaming (como na rota do PLEIADES Server): a ponte reconstrói o
  // SSE para o Pi quando ele pede. Um servidor que não suporta `stream: false` seria a
  // exceção, não a regra, entre os runtimes OpenAI-compat.
  const payload = JSON.stringify(nonStreamingUpstreamBody(input));
  writePiDebug(`oc bridge request provider=${providerId} model=${String(input.model ?? '')} stream=${wantsStream}`);

  const upstream = await openAiCompatForwarder(providerId, payload);
  if (!upstream) {
    // Provedor desconhecido, desabilitado ou suspenso (certificado trocado, §6.3): falhar é
    // o comportamento certo — seguir por outro caminho seria mandar dado para onde o
    // usuário não autorizou.
    const detail = `provedor "${providerId}" indisponível (desabilitado, removido ou suspenso por troca de certificado)`;
    writePiDebug(`oc bridge unavailable provider=${providerId}`);
    if (wantsStream) {
      writeOpenAiSse(res, String(input.model ?? ''), `⚠️ ${detail}`);
      return;
    }
    res.writeHead(503, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: 'provider_unavailable', message: detail }));
    return;
  }

  if (upstream.status >= 400) {
    writePiDebug(`oc bridge upstream ${upstream.status}: ${upstream.body.slice(0, 1200) || '(empty body)'}`);
    if (wantsStream) {
      writeOpenAiSse(res, String(input.model ?? ''), `⚠️ O servidor recusou a chamada: ${describePleiadesUpstreamError(upstream.status, upstream.body)}`);
      return;
    }
    res.writeHead(upstream.status, { 'content-type': upstream.contentType });
    res.end(upstream.body);
    return;
  }
  if (!wantsStream) {
    res.writeHead(200, { 'content-type': upstream.contentType });
    res.end(upstream.body);
    return;
  }
  const completion = JSON.parse(upstream.body) as JsonRecord;
  writeOpenAiCompletionSse(res, completion, String(input.model ?? ''));
}

/**
 * Converte uma Chat Completion não-streaming em SSE compatível com OpenAI. Além do texto,
 * preserva as chamadas de ferramenta e o motivo de término. Sem isto, uma resposta válida
 * com `finish_reason: "tool_calls"` virava texto curto + `stop`, e o Pi encerrava o agente
 * sem executar a ferramenta solicitada pelo modelo.
 */
function writeOpenAiCompletionSse(
  res: ServerResponse,
  completion: JsonRecord,
  fallbackModel: string,
): void {
  const choice = asRecord(Array.isArray(completion.choices) ? completion.choices[0] : null);
  const message = asRecord(choice?.message);
  const rawToolCalls = Array.isArray(message?.tool_calls) ? message.tool_calls : [];
  const toolCalls = rawToolCalls.flatMap((value, index) => {
    const call = asRecord(value);
    return call ? [{ ...call, index }] : [];
  });
  const delta: JsonRecord = { role: 'assistant' };
  if (typeof message?.content === 'string') delta.content = message.content;
  if (typeof message?.reasoning_content === 'string') {
    delta.reasoning_content = message.reasoning_content;
  }
  if (toolCalls.length > 0) delta.tool_calls = toolCalls;

  const upstreamFinishReason = typeof choice?.finish_reason === 'string' ? choice.finish_reason : '';
  const finishReason = upstreamFinishReason || (toolCalls.length > 0 ? 'tool_calls' : 'stop');
  writeOpenAiSseChunks(
    res,
    String(completion.model ?? fallbackModel),
    delta,
    finishReason,
    String(completion.id ?? ''),
    Number(completion.created),
  );
}

function writeOpenAiSse(
  res: ServerResponse,
  model: string,
  content: string,
  id = '',
  created = Math.floor(Date.now() / 1000),
): void {
  writeOpenAiSseChunks(res, model, { role: 'assistant', content }, 'stop', id, created);
}

function writeOpenAiSseChunks(
  res: ServerResponse,
  model: string,
  delta: JsonRecord,
  finishReason: string,
  id = '',
  created = Math.floor(Date.now() / 1000),
): void {
  if (!res.headersSent) {
    res.writeHead(200, {
      'content-type': 'text/event-stream; charset=utf-8',
      'cache-control': 'no-cache',
      connection: 'keep-alive',
    });
  }
  const base = {
    id: id || `pleiades-${Date.now().toString(36)}`,
    object: 'chat.completion.chunk',
    created: Number.isFinite(created) ? created : Math.floor(Date.now() / 1000),
    model,
  };
  res.write(`data: ${JSON.stringify({ ...base, choices: [{ index: 0, delta, finish_reason: null }] })}\n\n`);
  res.write(`data: ${JSON.stringify({ ...base, choices: [{ index: 0, delta: {}, finish_reason: finishReason }] })}\n\n`);
  res.end('data: [DONE]\n\n');
}

/**
 * Corpo para o upstream não-streaming, a partir do que o Pi mandou.
 *
 * Tirar `stream_options` junto com o `stream` não é zelo: a especificação da OpenAI só
 * admite esse campo quando `stream` é `true`, e o vLLM aplica a regra ao pé da letra
 * (`Stream options can only be defined when stream=True`). O Pi manda
 * `stream_options.include_usage` sempre que pede streaming, então a ponte — que converte a
 * chamada para não-streaming e reconstrói o SSE depois — montava um corpo autocontraditório
 * e levava 400 do servidor. LM Studio e llama.cpp ignoram o campo em silêncio, e era isso
 * que fazia o defeito parecer específico de um servidor.
 */
function nonStreamingUpstreamBody(input: JsonRecord): JsonRecord {
  const { stream_options: _streamOnly, ...rest } = input;
  return { ...rest, stream: false };
}

/**
 * `{"error": {"message": …}}` é a forma que OpenAI, vLLM e derivados usam para erro — o
 * `String()` direto nela produzia o inútil "[object Object]" na conversa, escondendo
 * justamente o texto que diz o que consertar. Mensagem de servidor vira uma linha só: ela
 * aparece dentro de um balão de chat, e o vLLM devolve o corpo rejeitado inteiro no erro.
 */
function describeErrorField(value: unknown): string {
  if (value && typeof value === 'object') {
    const record = value as { message?: unknown; error?: unknown; detail?: unknown };
    const inner = record.message ?? record.error ?? record.detail;
    if (typeof inner === 'string') return inner.replace(/\s+/g, ' ').slice(0, 400);
    return JSON.stringify(value).slice(0, 400);
  }
  return String(value).replace(/\s+/g, ' ').slice(0, 400);
}

function describePleiadesUpstreamError(status: number, body: string): string {
  if (!body.trim()) return `HTTP ${status} sem corpo`;
  try {
    const parsed = JSON.parse(body) as { detail?: unknown; error?: unknown; message?: unknown };
    const detail = parsed.detail;
    if (detail && typeof detail === 'object') {
      const record = detail as { error?: unknown; message?: unknown };
      return `HTTP ${status} ${String(record.error ?? '')}${record.message ? ` — ${String(record.message)}` : ''}`.trim();
    }
    return `HTTP ${status} ${describeErrorField(detail ?? parsed.error ?? parsed.message ?? body)}`;
  } catch {
    return `HTTP ${status} ${body.slice(0, 400)}`;
  }
}

function readRequestBody(req: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    let body = '';
    req.setEncoding('utf8');
    req.on('data', (chunk) => {
      body += chunk;
    });
    req.on('end', () => resolve(body || '{}'));
    req.on('error', reject);
  });
}

/**
 * `execFile` mata o processo com SIGTERM ao estourar `timeout`, e nesse caso a mensagem de
 * erro é `Command failed: <cmd>\n` — byte a byte igual à de um exit não-zero sem stderr.
 * `killed`/`signal` são o que distingue os dois.
 */
function isTimeoutFailure(err: unknown): boolean {
  const e = err as { killed?: boolean; signal?: string };
  return !!e?.killed || e?.signal === 'SIGTERM';
}

/**
 * Descreve uma falha de `execFile` para o log preservando o que a mensagem crua perde.
 * Sem `killed`/`signal`/`code` explícitos, timeout e crash são indistinguíveis no log —
 * ambiguidade que já custou um diagnóstico inteiro.
 */
function describeExecFailure(err: unknown, timeout: number): string {
  const e = err as NodeJS.ErrnoException & { killed?: boolean; signal?: string; stderr?: string };
  const parts = [`killed=${!!e?.killed}`, `signal=${e?.signal ?? 'none'}`, `code=${e?.code ?? 'none'}`];
  if (isTimeoutFailure(err)) parts.push(`timeout=${timeout}ms`);
  const stderr = typeof e?.stderr === 'string' ? e.stderr.trim() : '';
  parts.push(stderr ? `stderr: ${stderr.split(/\r?\n/).slice(-3).join(' ')}` : (e?.message ?? 'erro desconhecido'));
  return parts.join(' ');
}

/**
 * Mensagem curta e legível para uma falha de `execFile` do Pi. O `Error.message` do Node
 * embute a linha de comando inteira (caminho do Electron + do cli.js), que na UI vira um
 * parágrafo ilegível e esconde a causa real.
 */
function describePiExecError(err: unknown): string {
  const e = err as NodeJS.ErrnoException & { killed?: boolean; signal?: string; stderr?: string };
  if (isTimeoutFailure(err)) {
    return `o comando excedeu o tempo limite de ${Math.round(PI_MODEL_LIST_TIMEOUT_MS / 1000)}s.`;
  }
  const stderr = typeof e?.stderr === 'string' ? e.stderr.trim() : '';
  if (stderr) return stderr.split(/\r?\n/).slice(-3).join(' ');
  if (e?.code) return `falha ao executar o Pi (${e.code}).`;
  return e?.message ?? 'erro desconhecido.';
}

function readModelsJson(path: string): JsonRecord {
  try {
    const parsed = JSON.parse(readFileSync(path, 'utf8')) as unknown;
    if (parsed && typeof parsed === 'object') return parsed as JsonRecord;
  } catch {
    /* missing or malformed — start fresh */
  }
  return {};
}

async function listOllamaChatModels(): Promise<string[]> {
  const { stdout } = await run('ollama', ['list'], {
    timeout: OLLAMA_LIST_TIMEOUT_MS,
    shell: process.platform === 'win32',
    env: { ...process.env, PATH: augmentedPath() },
  });
  return stdout
    .split(/\r?\n/)
    .slice(1) /* drop the NAME/ID/SIZE/MODIFIED header */
    .map((line) => line.trim().split(/\s+/)[0])
    .filter((name): name is string => !!name && !isNonChatOllamaModel(name));
}

/**
 * F11 — ids dos modelos locais com visão, pelo mesmo `/api/tags` que alimenta o inventário
 * (`OllamaClient.listModels` → capabilities). Best-effort: sem Ollama/HTTP, conjunto vazio
 * (o Pi só perde a marcação de visão; nada mais quebra).
 */
async function listOllamaVisionModels(): Promise<Set<string>> {
  try {
    const endpoints = await new OllamaClient(process.env.OLLAMA_URL || 'http://127.0.0.1:11434').listModels();
    return new Set(endpoints.filter((m) => m.capabilities.includes('vision')).map((m) => m.model_id));
  } catch {
    return new Set();
  }
}

function isNonChatOllamaModel(name: string): boolean {
  const lower = name.toLowerCase();
  return lower.includes('embed') || lower.includes('-ocr') || lower.includes('ocr:');
}

function parsePiModelTable(stdout: string): ModelEndpoint[] {
  return stdout
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('provider '))
    .map(parsePiModelLine)
    .filter((m): m is ModelEndpoint => !!m);
}

function parsePiModelLine(line: string): ModelEndpoint | null {
  const parts = line.split(/\s+/);
  if (parts.length < 2) return null;
  const [provider, model, context, , thinking, images] = parts;
  if (!provider || !model) return null;
  // O bloco `ollama` em models.json é gerado por nós (ensureOllamaProvider) para o Pi
  // conseguir usar os modelos locais — mas eles já entram no inventário pela via local,
  // então não devem reaparecer aqui como provedor autenticado do Pi.
  if (provider === 'ollama') return null;
  const model_id = `${provider}/${model}`;
  const caps = ['chat'];
  if (thinking === 'yes') caps.push('reasoning');
  if (images === 'yes') caps.push('vision');
  return {
    model_id,
    display_name: `${provider} · ${model}`,
    provider: 'pi_authenticated_provider',
    runtime: 'pleiades',
    inference_path: 'pi_provider',
    supports_streaming: true,
    available: true,
    shared_locally: true,
    approved_centrally: false,
    blocked_reason: null,
    context_window: parseCompactCount(context),
    capabilities: caps,
  };
}

function fallbackPiModels(available: boolean, blockedReason: string | null): ModelEndpoint[] {
  return FALLBACK_PI_MODELS.map((model_id) => {
    const [provider, model] = model_id.split('/', 2);
    return {
      model_id,
      display_name: provider && model ? `${provider} · ${model}` : model_id,
      provider: 'pi_authenticated_provider',
      runtime: 'pleiades',
      inference_path: 'pi_provider',
      supports_streaming: true,
      available,
      shared_locally: true,
      approved_centrally: false,
      blocked_reason: available ? null : blockedReason,
      context_window: null,
      capabilities: ['chat'],
    };
  });
}

function parseCompactCount(value: string | undefined): number | null {
  if (!value) return null;
  const match = /^(\d+(?:\.\d+)?)([KMB])?$/i.exec(value);
  if (!match) return null;
  const n = Number(match[1]);
  if (!Number.isFinite(n) || n <= 0) return null;
  const suffix = match[2]?.toUpperCase();
  const multiplier = suffix === 'M' ? 1_000_000 : suffix === 'B' ? 1_000_000_000 : suffix === 'K' ? 1_000 : 1;
  return Math.round(n * multiplier);
}

function handlePiJsonLine(
  line: string,
  ctx: {
    sessionId: string;
    messageId: string;
    emit: Emit;
    appendText: (delta: string) => void;
    updateProcessLog: (line: string) => void;
  },
): boolean {
  let event: JsonRecord;
  try {
    event = JSON.parse(line) as JsonRecord;
  } catch {
    return false;
  }

  const type = String(event.type ?? '');
  switch (type) {
    case 'session':
      ctx.updateProcessLog(`sessão Pi: ${String(event.id ?? 'sem id')}`);
      return true;
    case 'agent_start':
      ctx.updateProcessLog('agente iniciado');
      return true;
    case 'turn_start':
      ctx.updateProcessLog('turno iniciado');
      return true;
    case 'auto_retry_start':
      ctx.updateProcessLog(`retry automático: ${String(event.errorMessage ?? '')}`);
      return true;
    case 'message_update':
      return handlePiMessageUpdate(event, ctx);
    case 'message_end':
      return handlePiMessageEnd(event, ctx);
    case 'tool_execution_start':
      emitPiToolStart(event, ctx);
      return true;
    case 'tool_execution_update':
      emitPiToolUpdate(event, ctx, 'running');
      return true;
    case 'tool_execution_end':
      emitPiToolUpdate(event, ctx, event.isError === true ? 'failed' : 'succeeded');
      return true;
    case 'agent_end':
      ctx.updateProcessLog('agente finalizado');
      return true;
    default:
      return true;
  }
}

function handlePiMessageEnd(
  event: JsonRecord,
  ctx: {
    appendText: (delta: string) => void;
    updateProcessLog: (line: string) => void;
  },
): boolean {
  const message = asRecord(event.message);
  if (!message || message.role !== 'assistant') return true;
  const stopReason = typeof message.stopReason === 'string' ? message.stopReason : '';
  const errorMessage = typeof message.errorMessage === 'string' ? message.errorMessage : '';
  if (stopReason !== 'error' && !errorMessage) return true;

  const detail = errorMessage || 'erro sem detalhe informado pelo provider';
  ctx.updateProcessLog(`erro do modelo: ${detail}`);
  ctx.appendText(`⚠️ Falha no provider do Pi: ${detail}`);
  return true;
}

function handlePiMessageUpdate(
  event: JsonRecord,
  ctx: {
    sessionId: string;
    messageId: string;
    emit: Emit;
    appendText: (delta: string) => void;
    updateProcessLog: (line: string) => void;
  },
): boolean {
  const assistantEvent = asRecord(event.assistantMessageEvent);
  const eventType = String(assistantEvent?.type ?? '');
  if (eventType === 'text_delta') {
    const delta = typeof assistantEvent?.delta === 'string' ? assistantEvent.delta : '';
    if (delta) ctx.appendText(delta);
    return true;
  }
  if (eventType === 'toolcall_start') {
    const toolCall = asRecord(assistantEvent?.toolCall);
    if (toolCall) {
      ctx.updateProcessLog(`preparando ferramenta: ${String(toolCall.name ?? 'tool')}`);
    }
    return true;
  }
  if (eventType === 'thinking_start') {
    ctx.updateProcessLog('modelo raciocinando...');
    return true;
  }
  if (eventType === 'text_end') {
    return true;
  }
  return true;
}

function emitPiToolStart(
  event: JsonRecord,
  ctx: { sessionId: string; emit: Emit },
): void {
  const id = String(event.toolCallId ?? `pi_tool_${Date.now().toString(36)}`);
  const name = String(event.toolName ?? 'pi_tool');
  ctx.emit(ctx.sessionId, 'tool_call_start', {
    tool_call_id: id,
    tool_name: name,
    arguments_payload: asRecord(event.args) ?? {},
    status: 'running',
    requires_approval: false,
  });
}

function emitPiToolUpdate(
  event: JsonRecord,
  ctx: { sessionId: string; emit: Emit },
  status: 'running' | 'succeeded' | 'failed',
): void {
  const id = String(event.toolCallId ?? `pi_tool_${Date.now().toString(36)}`);
  const result = event.partialResult ?? event.result;
  ctx.emit(ctx.sessionId, 'tool_call_end', {
    tool_call_id: id,
    status,
    log_lines: summarizePiResult(result),
  });

  // F4 — canal lateral de artefatos: o shim põe o artefato completo em
  // result.details.pleiades_artifact (fora do contexto do modelo). Repassa à UI.
  if (status === 'succeeded') {
    const artifact = parseDataArtifact(asRecord(asRecord(result)?.details)?.pleiades_artifact);
    if (artifact) {
      ctx.emit(ctx.sessionId, 'artifact', { tool_call_id: id, artifact });
    }
  }
}

function summarizePiResult(value: unknown): string[] {
  const text = textFromPiContent(value);
  if (!text) return [];
  return text.split(/\r?\n/).filter(Boolean).slice(-12);
}

function textFromPiContent(value: unknown): string {
  if (typeof value === 'string') return value;
  const record = asRecord(value);
  const content = record?.content;
  if (Array.isArray(content)) {
    return content
      .map((item) => {
        const r = asRecord(item);
        return typeof r?.text === 'string' ? r.text : '';
      })
      .filter(Boolean)
      .join('\n');
  }
  return '';
}

function asRecord(value: unknown): JsonRecord | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as JsonRecord) : null;
}

export function augmentedPath(): string {
  const parts = [...nodeManagerBinDirs(), ...platformBasePaths(), process.env.PATH ?? ''];
  return [...new Set(parts.filter(Boolean))].join(delimiter);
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

function writePiDebug(line: string): void {
  try {
    const dir = join(homedir(), '.pleiades');
    mkdirSync(dir, { recursive: true });
    const path = join(dir, 'pi-harness.log');
    rotatePiLogIfLarge(path);
    appendFileSync(path, `[${new Date().toISOString()}] ${line}\n`, 'utf8');
  } catch {
    /* diagnostics must never break inference */
  }
}

/** Começa em `EVERY` para que a primeira escrita do processo já confira o tamanho — é o que
 * rotaciona um log gigante herdado de versões sem rotação. */
let piLogWritesSinceSizeCheck = PI_LOG_SIZE_CHECK_EVERY;

/**
 * Rotação por tamanho com uma geração (`pi-harness.log.1`, sobrescrita). Antes disto o
 * arquivo crescia sem teto — 238MB em campo. A checagem é amostrada (ver
 * `PI_LOG_SIZE_CHECK_EVERY`): alguns KB de folga acima do limite não importam, um `stat`
 * por linha importaria.
 */
export function rotatePiLogIfLarge(path: string): void {
  piLogWritesSinceSizeCheck += 1;
  if (piLogWritesSinceSizeCheck < PI_LOG_SIZE_CHECK_EVERY) return;
  piLogWritesSinceSizeCheck = 0;
  try {
    if (statSync(path).size < PI_LOG_MAX_BYTES) return;
    renameSync(path, `${path}.1`);
  } catch {
    /* ausente na primeira escrita, ou rename negado — seguir sem rotacionar */
  }
}

/**
 * Loga uma linha do stream do Pi conforme os flags de debug. Sem flag, não escreve nada:
 * o agregado do turno (`close ... jsonLines=`) já dá a dimensão do stream.
 */
export function writePiStreamDebug(label: string, index: number, line: string): void {
  if (!PI_DEBUG_STREAM) return;
  const body = PI_DEBUG_STREAM_PAYLOAD ? line.slice(0, 1200) : describeStreamLine(line);
  writePiDebug(`${label} ${index}: ${body}`);
}

/**
 * Forma de um evento do stream — tipo, subtipo, índice e tamanhos, sem conteúdo. Basta para
 * reconstruir a sequência de eventos de um turno sem gravar o que foi dito: o payload cru
 * carrega o texto integral do assistente e os blobs de reasoning, que não têm por que ficar
 * em claro e sem expiração no disco (`PLEIADES_PI_DEBUG_PAYLOAD` é o opt-in deliberado).
 */
export function describeStreamLine(line: string): string {
  let event: JsonRecord;
  try {
    event = JSON.parse(line) as JsonRecord;
  } catch {
    return `(linha não-JSON, ${line.length} chars)`;
  }
  const parts = [`type=${String(event.type ?? '?')}`];
  const inner = asRecord(event.assistantMessageEvent);
  if (inner) {
    parts.push(`event=${String(inner.type ?? '?')}`);
    if (typeof inner.contentIndex === 'number') parts.push(`contentIndex=${inner.contentIndex}`);
    if (typeof inner.delta === 'string') parts.push(`deltaChars=${inner.delta.length}`);
  }
  // Nome/ids de ferramenta são estrutura, não conteúdo — e são o que torna o log útil
  // para depurar a sequência de tool calls.
  if (typeof event.toolName === 'string') parts.push(`toolName=${event.toolName}`);
  if (typeof event.toolCallId === 'string') parts.push(`toolCallId=${event.toolCallId}`);
  if (event.isError === true) parts.push('isError=true');
  parts.push(`chars=${line.length}`);
  return parts.join(' ');
}

function platformBasePaths(): string[] {
  if (process.platform !== 'win32') return BASE_PATHS;
  return [
    process.env.SystemRoot ? join(process.env.SystemRoot, 'System32') : undefined,
    process.env.SystemRoot,
  ].filter((p): p is string => !!p);
}
