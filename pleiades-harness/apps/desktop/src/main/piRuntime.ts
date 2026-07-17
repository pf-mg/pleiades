/**
 * piRuntime — resolução determinística do Pi embutido (embedded-pi-spec.md §3, §4).
 *
 * O Pi (`@earendil-works/pi-coding-agent`) é um CLI Node/ESM cujo binário é apenas
 * `dist/cli.js`. Como o Electron já carrega um runtime Node completo, executamos esse
 * arquivo via `ELECTRON_RUN_AS_NODE=1` — sem nenhum `pi` instalado no PATH do usuário e
 * sem exigir Node do sistema. Isto substitui a antiga varredura de PATH (nvm/Homebrew).
 *
 * Em desenvolvimento o `cli.js` vem do node_modules do monorepo; em produção empacotada
 * vem de `process.resourcesPath/pi/dist/cli.js` (electron-builder extraResources — §5).
 * Mantemos um fallback para o `pi` de sistema apenas como rede de segurança (legado).
 */
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { app } from 'electron';

export interface PiRuntime {
  /** Executável a invocar. No modo embutido, o próprio Electron rodando como Node. */
  command: string;
  /** Args fixos prefixados aos args do Pi (ex.: o caminho do cli.js). */
  prefixArgs: string[];
  /** Variáveis de ambiente a injetar ao spawnar o Pi. */
  env: NodeJS.ProcessEnv;
  /** Origem resolvida — usada na UI de status e nos logs. */
  source: 'embedded' | 'managed' | 'system';
  /** Versão do Pi embutido (lida do package.json), quando conhecida. */
  version: string | null;
}

/**
 * Diretório de config isolado do Pi (`PI_CODING_AGENT_DIR`, default do Pi: ~/.pi/agent).
 * Isolamos em ~/.pleiades/pi-home/agent para não sobrescrever a config pessoal do usuário
 * e para tornar a versão/estado do Pi totalmente determinísticos (spec §4).
 */
export function piConfigDir(): string {
  return join(homedir(), '.pleiades', 'pi-home', 'agent');
}

/**
 * Caminho do `auth.json` do Pi isolado, onde guardamos as credenciais de provedores
 * (ex.: OpenRouter) no formato que o Pi entende: `{ "<provider>": { "type": "api_key", "key": "..." } }`.
 */
function piAuthPath(): string {
  return join(piConfigDir(), 'auth.json');
}

type PiAuthCredential = { type: 'api_key'; key: string } | { type: string; [k: string]: unknown };
type PiAuthFile = Record<string, PiAuthCredential>;

function readPiAuth(): PiAuthFile {
  try {
    const parsed = JSON.parse(readFileSync(piAuthPath(), 'utf8')) as unknown;
    if (parsed && typeof parsed === 'object') return parsed as PiAuthFile;
  } catch {
    /* ausente ou malformado — começa vazio */
  }
  return {};
}

/** Indica se há uma chave de API configurada para `providerId` no auth.json isolado (sem expor o valor). */
export function isProviderKeyConfigured(providerId: string): boolean {
  const cred = readPiAuth()[providerId] as { type?: string; key?: unknown } | undefined;
  return !!cred && cred.type === 'api_key' && typeof cred.key === 'string' && cred.key.length > 0;
}

/** Mapa providerId → configurado? para a lista de provedores informada. */
export function configuredProviderKeys(providerIds: readonly string[]): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const id of providerIds) out[id] = isProviderKeyConfigured(id);
  return out;
}

/**
 * Grava (ou remove, quando `key` é nulo/vazio) a chave de API de `providerId` no auth.json
 * isolado, no formato que o Pi entende. Preserva outras credenciais já presentes e mantém o
 * arquivo com permissão 600. Não retorna nem registra o valor — apenas escreve no disco.
 */
export function setProviderKey(providerId: string, key: string | null): void {
  const id = providerId.trim();
  if (!id) throw new Error('providerId vazio');
  const data = readPiAuth();
  const trimmed = key?.trim();
  if (trimmed) {
    data[id] = { type: 'api_key', key: trimmed };
  } else {
    delete data[id];
  }
  mkdirSync(piConfigDir(), { recursive: true });
  writeFileSync(piAuthPath(), `${JSON.stringify(data, null, 2)}\n`, { mode: 0o600 });
  try {
    chmodSync(piAuthPath(), 0o600);
  } catch {
    /* best-effort em sistemas sem suporte a chmod */
  }
}

/**
 * Lê a chave de `providerId` do auth.json isolado, para o harness REPASSAR a subprocessos
 * de ferramentas (env PLEIADES_*). Exceção deliberada à regra "write-only": o valor nunca
 * cruza o IPC para o renderer nem aparece em logs — só entra no env do spawn do Pi.
 */
export function getProviderKeyForTools(providerId: string): string | null {
  const cred = readPiAuth()[providerId] as { type?: string; key?: unknown } | undefined;
  return cred && cred.type === 'api_key' && typeof cred.key === 'string' && cred.key.length > 0 ? cred.key : null;
}

/** Compat: a chave do OpenRouter é só mais um provedor. */
export function isOpenRouterKeyConfigured(): boolean {
  return isProviderKeyConfigured('openrouter');
}
export function setOpenRouterKey(key: string | null): void {
  setProviderKey('openrouter', key);
}

/* ── Instalação gerenciada do Pi (atualização em runtime) ─────────────────────
 * O catálogo de modelos do Pi é estático por versão do pacote; para ver modelos
 * novos sem reempacotar o app, o piUpdater instala versões em
 * ~/.pleiades/pi-runtime/versions/<v> (via npm --prefix) e um state.json aponta
 * a versão ativa (`current`) e a anterior (`previous`, para rollback). Quando
 * `current` é nulo ou inválido, caímos no Pi embutido do bundle. */

export interface PiManagedState {
  current: string | null;
  previous: string | null;
}

export function piManagedRoot(): string {
  return join(homedir(), '.pleiades', 'pi-runtime');
}

function piManagedStatePath(): string {
  return join(piManagedRoot(), 'state.json');
}

export function readPiManagedState(): PiManagedState {
  try {
    const parsed = JSON.parse(readFileSync(piManagedStatePath(), 'utf8')) as Partial<PiManagedState>;
    return {
      current: typeof parsed.current === 'string' ? parsed.current : null,
      previous: typeof parsed.previous === 'string' ? parsed.previous : null,
    };
  } catch {
    return { current: null, previous: null };
  }
}

export function writePiManagedState(state: PiManagedState): void {
  mkdirSync(piManagedRoot(), { recursive: true });
  writeFileSync(piManagedStatePath(), `${JSON.stringify(state, null, 2)}\n`, 'utf8');
}

/** `dist/cli.js` de uma versão gerenciada, ou null se não instalada/íntegra. */
export function managedPiCliPath(version: string): string | null {
  const p = join(
    piManagedRoot(),
    'versions',
    version,
    'node_modules',
    '@earendil-works',
    'pi-coding-agent',
    'dist',
    'cli.js',
  );
  return existsSync(p) ? p : null;
}

/** Versão do Pi embutido no bundle do app (null se o bundle não trouxer o Pi). */
export function bundledPiVersion(): string | null {
  const cliPath = embeddedPiCliPath();
  return cliPath ? readEmbeddedPiVersion(cliPath) : null;
}

let cached: PiRuntime | null = null;

/** Invalida o runtime resolvido — chamar após instalar/reverter uma versão gerenciada. */
export function invalidatePiRuntime(): void {
  cached = null;
}

export function resolvePiRuntime(): PiRuntime {
  if (cached) return cached;

  // Preferência 1: versão gerenciada instalada pelo usuário via Configurações.
  const managed = readPiManagedState();
  if (managed.current) {
    const managedCli = managedPiCliPath(managed.current);
    if (managedCli) {
      cached = {
        command: process.execPath,
        prefixArgs: [managedCli],
        env: {
          ELECTRON_RUN_AS_NODE: '1',
          PI_CODING_AGENT_DIR: piConfigDir(),
        },
        source: 'managed',
        version: managed.current,
      };
      return cached;
    }
  }

  const cliPath = embeddedPiCliPath();
  if (cliPath) {
    cached = {
      command: process.execPath,
      prefixArgs: [cliPath],
      env: {
        ELECTRON_RUN_AS_NODE: '1',
        PI_CODING_AGENT_DIR: piConfigDir(),
      },
      source: 'embedded',
      version: readEmbeddedPiVersion(cliPath),
    };
    return cached;
  }

  // Fallback legado: usa o `pi` que estiver no PATH do sistema (comportamento v0).
  cached = {
    command: 'pi',
    prefixArgs: [],
    env: { PI_CODING_AGENT_DIR: piConfigDir() },
    source: 'system',
    version: null,
  };
  return cached;
}

/** Localiza o `dist/cli.js` do Pi embutido, cobrindo dev e produção empacotada. */
function embeddedPiCliPath(): string | null {
  const appPath = safeAppPath();
  const candidates = [
    // Produção: copiado via electron-builder extraResources (spec §5).
    process.resourcesPath ? join(process.resourcesPath, 'pi', 'dist', 'cli.js') : null,
    // Produção alternativa: pacote dentro do asar (caso se use asarUnpack).
    appPath ? join(appPath, 'node_modules', '@earendil-works', 'pi-coding-agent', 'dist', 'cli.js') : null,
    // Dev (apps/desktop → ../../node_modules na raiz do workspace do harness).
    appPath ? join(appPath, '..', '..', 'node_modules', '@earendil-works', 'pi-coding-agent', 'dist', 'cli.js') : null,
  ];
  return candidates.find((p): p is string => !!p && existsSync(p)) ?? null;
}

function readEmbeddedPiVersion(cliPath: string): string | null {
  // package.json fica um nível acima de dist/cli.js dentro do pacote do Pi.
  const pkgPath = join(cliPath, '..', '..', 'package.json');
  try {
    const pkg = JSON.parse(readFileSync(pkgPath, 'utf8')) as { version?: string };
    return typeof pkg.version === 'string' ? pkg.version : null;
  } catch {
    return null;
  }
}

function safeAppPath(): string | null {
  // app pode não estar disponível em alguns contextos de teste; degradar com elegância.
  try {
    return app?.getAppPath?.() ?? null;
  } catch {
    return null;
  }
}
