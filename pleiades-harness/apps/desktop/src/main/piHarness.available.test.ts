/**
 * Regressão do probe de disponibilidade do Pi.
 *
 * Bug de campo (2026-08-05): no boot, o probe `--version` estourou o timeout de 4s por
 * causa do cold start do Electron-as-Node. O `false` foi memoizado sem TTL e a rota
 * agêntica ficou bloqueada pela sessão inteira do app — horas depois, com o runtime
 * saudável, o usuário ainda via "o Pi não está disponível".
 */
import { EventEmitter } from 'node:events';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * O probe loga via `writePiDebug`, que escreve em `homedir()/.pleiades`. Sem redirecionar o
 * home, a suíte suja (e rotaciona) o log real do usuário — aconteceu uma vez.
 */
const home = vi.hoisted(() => ({ path: '' }));
vi.mock('node:os', async (importOriginal) => {
  const actual = await importOriginal<typeof import('node:os')>();
  return { ...actual, homedir: () => home.path };
});

/** Falha no formato que `execFile` produz ao matar o processo por timeout. */
function timeoutError(cmd: string): Error {
  return Object.assign(new Error(`Command failed: ${cmd}\n`), {
    killed: true,
    signal: 'SIGTERM',
    code: null,
    stdout: '',
    stderr: '',
  });
}

/** Falha determinística (binário ausente): não deve gerar retentativa. */
function enoentError(): Error {
  return Object.assign(new Error('spawn ENOENT'), {
    killed: false,
    signal: null,
    code: 'ENOENT',
    stdout: '',
    stderr: '',
  });
}

/**
 * `execFile` é callback-based e o piHarness o consome via `promisify`. Reproduzimos o
 * contrato do `util.promisify.custom` que o Node instala em `execFile` — sem isso, o
 * `promisify` do módulo sob teste não enxerga o mock.
 */
const execFileMock = vi.fn();
vi.mock('node:child_process', () => {
  const execFile = (...args: unknown[]) => execFileMock(...args);
  // `promisify(execFile)` usa este símbolo e ignora a assinatura de callback.
  Object.defineProperty(execFile, Symbol.for('nodejs.util.promisify.custom'), {
    value: (...args: unknown[]) => execFileMock(...args),
  });
  return { execFile, spawn: vi.fn(() => new EventEmitter()) };
});

vi.mock('electron', () => ({ app: { getAppPath: () => '/tmp/pleiades-test-app' } }));

// eslint-disable-next-line @typescript-eslint/no-explicit-any
let PiHarness: any;

beforeEach(async () => {
  home.path = mkdtempSync(join(tmpdir(), 'pleiades-home-'));
  vi.useFakeTimers();
  execFileMock.mockReset();
  ({ PiHarness } = await import('./piHarness'));
});

afterEach(() => {
  vi.useRealTimers();
  rmSync(home.path, { recursive: true, force: true });
});

describe('PiHarness.available — cache e retentativa do probe', () => {
  it('memoiza sucesso: um único probe serve as chamadas seguintes', async () => {
    execFileMock.mockResolvedValue({ stdout: '0.83.0\n', stderr: '' });
    const pi = new PiHarness(() => {});

    expect(await pi.available()).toBe(true);
    expect(await pi.available()).toBe(true);
    expect(execFileMock).toHaveBeenCalledTimes(1);
  });

  it('re-tenta uma vez quando o primeiro probe é timeout (cold start)', async () => {
    execFileMock
      .mockRejectedValueOnce(timeoutError('electron cli.js --version'))
      .mockResolvedValueOnce({ stdout: '0.83.0\n', stderr: '' });
    const pi = new PiHarness(() => {});

    expect(await pi.available()).toBe(true);
    expect(execFileMock).toHaveBeenCalledTimes(2);
  });

  it('não re-tenta falha determinística — degradação honesta e rápida', async () => {
    execFileMock.mockRejectedValue(enoentError());
    const pi = new PiHarness(() => {});

    expect(await pi.available()).toBe(false);
    expect(execFileMock).toHaveBeenCalledTimes(1);
  });

  it('NÃO memoiza indisponibilidade para sempre: re-testa depois do TTL', async () => {
    execFileMock.mockRejectedValue(timeoutError('electron cli.js --version'));
    const pi = new PiHarness(() => {});

    expect(await pi.available()).toBe(false);
    const afterFirstProbe = execFileMock.mock.calls.length; // 2 (tentativa + retentativa)

    // Dentro do TTL o negativo vale: nenhum spawn novo.
    expect(await pi.available()).toBe(false);
    expect(execFileMock).toHaveBeenCalledTimes(afterFirstProbe);

    // Passado o TTL, o runtime volta a ser testado — e se sarou, a sessão se recupera
    // sozinha, sem reiniciar o app (era exatamente isto que faltava).
    vi.setSystemTime(Date.now() + 31_000);
    execFileMock.mockResolvedValue({ stdout: '0.83.0\n', stderr: '' });
    expect(await pi.available()).toBe(true);
    expect(execFileMock.mock.calls.length).toBeGreaterThan(afterFirstProbe);
  });

  it('chamadas concorrentes compartilham um único probe', async () => {
    execFileMock.mockResolvedValue({ stdout: '0.83.0\n', stderr: '' });
    const pi = new PiHarness(() => {});

    const results = await Promise.all([pi.available(), pi.available(), pi.canRunAgentic()]);

    expect(results).toEqual([true, true, true]);
    expect(execFileMock).toHaveBeenCalledTimes(1);
  });

  it('o probe usa timeout com folga para o cold start do Electron-as-Node', async () => {
    execFileMock.mockResolvedValue({ stdout: '0.83.0\n', stderr: '' });
    const pi = new PiHarness(() => {});
    await pi.available();

    const [, , opts] = execFileMock.mock.calls[0] as [string, string[], { timeout: number }];
    expect(opts.timeout).toBeGreaterThanOrEqual(10_000);
  });
});
