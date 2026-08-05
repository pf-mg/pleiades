/**
 * O gate por flag do dump de stdout. Arquivo separado porque os flags são lidos uma vez, na
 * carga do módulo (ler `process.env` a cada delta de token custaria caro no caminho quente),
 * então cada cenário precisa de `resetModules` com o env já montado.
 */
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const home = vi.hoisted(() => ({ path: '' }));

vi.mock('node:os', async (importOriginal) => {
  const actual = await importOriginal<typeof import('node:os')>();
  return { ...actual, homedir: () => home.path };
});
vi.mock('electron', () => ({ app: { getAppPath: () => '/tmp/pleiades-test-app' } }));

const SEGREDO = 'nome do investigado na perícia';
const LINHA = JSON.stringify({
  type: 'message_update',
  assistantMessageEvent: { type: 'text_delta', contentIndex: 1, delta: SEGREDO },
});

/** Carrega o módulo com os flags desejados e devolve o conteúdo do log resultante. */
async function logComFlags(env: Record<string, string | undefined>): Promise<string> {
  for (const [k, v] of Object.entries(env)) {
    if (v === undefined) delete process.env[k];
    else process.env[k] = v;
  }
  vi.resetModules();
  const { writePiStreamDebug } = await import('./piHarness');
  writePiStreamDebug('stdout line', 1, LINHA);
  const path = join(home.path, '.pleiades', 'pi-harness.log');
  return existsSync(path) ? readFileSync(path, 'utf8') : '';
}

beforeEach(() => {
  home.path = mkdtempSync(join(tmpdir(), 'pleiades-home-'));
});

afterEach(() => {
  rmSync(home.path, { recursive: true, force: true });
  delete process.env.PLEIADES_PI_DEBUG;
  delete process.env.PLEIADES_PI_DEBUG_PAYLOAD;
});

describe('writePiStreamDebug — dump do stdout atrás de flag', () => {
  it('sem flag não escreve nada (o default que corta 96% do log)', async () => {
    const log = await logComFlags({
      PLEIADES_PI_DEBUG: undefined,
      PLEIADES_PI_DEBUG_PAYLOAD: undefined,
    });

    expect(log).toBe('');
  });

  it('com PLEIADES_PI_DEBUG=1 registra a forma, sem o conteúdo', async () => {
    const log = await logComFlags({ PLEIADES_PI_DEBUG: '1', PLEIADES_PI_DEBUG_PAYLOAD: undefined });

    expect(log).toContain('stdout line 1:');
    expect(log).toContain('event=text_delta');
    expect(log).not.toContain(SEGREDO);
  });

  it('o payload cru exige opt-in próprio e deliberado', async () => {
    const log = await logComFlags({ PLEIADES_PI_DEBUG: '1', PLEIADES_PI_DEBUG_PAYLOAD: '1' });

    expect(log).toContain(SEGREDO);
  });

  it('PLEIADES_PI_DEBUG_PAYLOAD sozinho implica o dump ligado', async () => {
    const log = await logComFlags({ PLEIADES_PI_DEBUG: undefined, PLEIADES_PI_DEBUG_PAYLOAD: '1' });

    expect(log).toContain('stdout line 1:');
    expect(log).toContain(SEGREDO);
  });
});
