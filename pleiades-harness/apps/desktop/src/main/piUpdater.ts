/**
 * piUpdater — atualização em runtime do Pi embutido (Configurações → Runtime Pi).
 *
 * O catálogo de modelos do Pi é embutido em cada versão do pacote
 * `@earendil-works/pi-coding-agent`; modelos novos de assinaturas (ex.: ChatGPT)
 * só aparecem em versões novas do pacote. Este módulo instala versões em
 * ~/.pleiades/pi-runtime/versions/<v> via `npm install --prefix` (o pacote não é
 * autocontido — precisa do próprio node_modules), valida com `--version` usando o
 * runtime Node do Electron e atualiza o state.json (current/previous), o que
 * permite reverter à versão anterior — ou ao Pi embutido no bundle — se algo
 * quebrar. Nenhuma credencial é tocada: o PI_CODING_AGENT_DIR isolado é o mesmo.
 */
import { execFile } from 'node:child_process';
import { rmSync } from 'node:fs';
import { join } from 'node:path';
import { promisify } from 'node:util';
import type { PiRuntimeUpdateInfo } from '@pleiades/contracts';
import { augmentedPath } from './piHarness';
import {
  bundledPiVersion,
  invalidatePiRuntime,
  managedPiCliPath,
  piConfigDir,
  piManagedRoot,
  readPiManagedState,
  resolvePiRuntime,
  writePiManagedState,
} from './piRuntime';

const run = promisify(execFile);

const PI_PACKAGE = '@earendil-works/pi-coding-agent';
const REGISTRY_LATEST_URL = `https://registry.npmjs.org/${encodeURIComponent(PI_PACKAGE)}/latest`;
const NPM_INSTALL_TIMEOUT_MS = 5 * 60_000;
const SANITY_TIMEOUT_MS = 15_000;

function currentInfo(latestVersion: string | null, checkError: string | null): PiRuntimeUpdateInfo {
  invalidatePiRuntime();
  const rt = resolvePiRuntime();
  const state = readPiManagedState();
  return {
    activeVersion: rt.version,
    activeSource: rt.source,
    bundledVersion: bundledPiVersion(),
    managedVersion: state.current,
    previousVersion: state.previous,
    latestVersion,
    checkError,
  };
}

/** Consulta a última versão publicada no npm; falha vira `checkError` (nunca exceção). */
export async function checkPiUpdate(): Promise<PiRuntimeUpdateInfo> {
  try {
    const res = await fetch(REGISTRY_LATEST_URL, { signal: AbortSignal.timeout(10_000) });
    if (!res.ok) throw new Error(`registro npm respondeu ${res.status}`);
    const data = (await res.json()) as { version?: unknown };
    const latest = typeof data.version === 'string' ? data.version : null;
    return currentInfo(latest, latest ? null : 'resposta do registro npm sem campo version');
  } catch (err) {
    return currentInfo(null, `Não foi possível consultar o registro npm: ${(err as Error).message}`);
  }
}

/**
 * Instala `version` (ou a última, se omitida) numa pasta gerenciada e a torna ativa.
 * A versão ativa anterior fica registrada como `previous` para rollback.
 */
export async function applyPiUpdate(version?: string | null): Promise<PiRuntimeUpdateInfo> {
  let target = version?.trim() || null;
  let latest: string | null = null;
  if (!target) {
    const check = await checkPiUpdate();
    if (!check.latestVersion) return check;
    latest = check.latestVersion;
    target = check.latestVersion;
  }

  const before = readPiManagedState();
  if (before.current === target) return currentInfo(latest, null);

  const prefix = join(piManagedRoot(), 'versions', target);
  if (!managedPiCliPath(target)) {
    try {
      await run('npm', ['install', '--prefix', prefix, '--no-audit', '--no-fund', `${PI_PACKAGE}@${target}`], {
        timeout: NPM_INSTALL_TIMEOUT_MS,
        env: { ...process.env, PATH: augmentedPath() },
      });
    } catch (err) {
      rmSync(prefix, { recursive: true, force: true });
      throw new Error(`Instalação do Pi ${target} falhou (npm é necessário): ${(err as Error).message}`);
    }
  }

  const cli = managedPiCliPath(target);
  if (!cli) {
    rmSync(prefix, { recursive: true, force: true });
    throw new Error(`Instalação do Pi ${target} incompleta: dist/cli.js não encontrado`);
  }

  // Sanity-check com o mesmo runtime Node (Electron) que o harness usa em produção.
  try {
    await run(process.execPath, [cli, '--version'], {
      timeout: SANITY_TIMEOUT_MS,
      env: { ...process.env, ELECTRON_RUN_AS_NODE: '1', PI_CODING_AGENT_DIR: piConfigDir() },
    });
  } catch (err) {
    rmSync(prefix, { recursive: true, force: true });
    throw new Error(`Pi ${target} instalado mas não executa (--version falhou): ${(err as Error).message}`);
  }

  writePiManagedState({ current: target, previous: before.current });
  return currentInfo(latest, null);
}

/**
 * Reverte para a versão anterior do state; sem `previous`, volta ao Pi embutido
 * no bundle (current = null). A instalação abandonada permanece no disco — voltar
 * a ela depois não exige novo download.
 */
export async function revertPiUpdate(): Promise<PiRuntimeUpdateInfo> {
  const state = readPiManagedState();
  if (!state.current) throw new Error('Nada a reverter: o Pi embutido do app já está ativo');
  writePiManagedState({ current: state.previous, previous: null });
  return currentInfo(null, null);
}
