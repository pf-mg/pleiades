/**
 * F6 — paralelismo de rotinas, ponta a ponta no runner do preview.
 *
 * `realBackend` (Electron/DuckDB/Pi) não é instanciável sob vitest hoje, mas o runner mock
 * daqui roda a MESMA orquestração — fila, pool, estados por item, parada — com respostas
 * simuladas. É o que dá para exercitar de verdade a cadeia rotina → run → pool, incluindo
 * a garantia que mais importa: rotina sem o campo continua serial.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BatchInput, BatchRunItem } from '@pleiades/contracts';
import { createBackend } from './backend';

const PROJECT_ID = 'proj_marola';
const PERSONA_ID = 'psn_dci';
/** O mock leva 1200 + random*800 ms por item; fixar o random torna o tempo determinístico. */
const ITEM_MS = 1200;

const inputOf = (n: number): BatchInput => ({
  kind: 'files',
  relative_paths: Array.from({ length: n }, (_, i) => `documentos/doc-${i}.pdf`),
});

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(Math, 'random').mockReturnValue(0);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

/**
 * Avança o relógio em passos, observando os itens a cada passo: devolve o pico de itens
 * simultaneamente em execução e a lista final.
 */
async function drain(
  backend: ReturnType<typeof createBackend>,
  runId: string,
  steps = 60,
): Promise<{ peakRunning: number; items: BatchRunItem[] }> {
  let peakRunning = 0;
  for (let i = 0; i < steps; i++) {
    await vi.advanceTimersByTimeAsync(ITEM_MS / 4);
    const items = await backend.listBatchRunItems(runId);
    peakRunning = Math.max(peakRunning, items.filter((it) => it.status === 'running').length);
    if (items.every((it) => it.status !== 'pending' && it.status !== 'running')) break;
  }
  return { peakRunning, items: await backend.listBatchRunItems(runId) };
}

async function makeRoutine(
  backend: ReturnType<typeof createBackend>,
  maxConcurrency?: number,
): Promise<string> {
  const routine = await backend.saveRoutine({
    name: 'Classificar documentos',
    project_id: PROJECT_ID,
    action: { kind: 'persona_task', persona_id: PERSONA_ID, task_prompt: 'classifique $item.file' },
    ...(maxConcurrency === undefined ? {} : { max_concurrency: maxConcurrency }),
  });
  return routine.routine_id;
}

describe('paralelismo de rotinas (runner do preview)', () => {
  it('rotina sem o campo roda serial — um item de cada vez, na ordem', async () => {
    const backend = createBackend();
    const routineId = await makeRoutine(backend);
    const input = inputOf(4);
    const run = await backend.startBatchRun(routineId, input, { skip_processed: false });

    expect(run.max_concurrency).toBe(1);
    const { peakRunning, items } = await drain(backend, run.run_id);
    expect(peakRunning).toBe(1);
    expect(items.map((i) => i.status)).toEqual(['succeeded', 'succeeded', 'succeeded', 'succeeded']);
    expect(items.map((i) => i.input_ref)).toEqual(input.kind === 'files' ? input.relative_paths : []);
  });

  it('rotina com 4 simultâneos processa todos os itens sem passar do teto', async () => {
    const backend = createBackend();
    const routineId = await makeRoutine(backend, 4);
    const run = await backend.startBatchRun(routineId, inputOf(8), { skip_processed: false });

    expect(run.max_concurrency).toBe(4);
    const { peakRunning, items } = await drain(backend, run.run_id);
    expect(peakRunning).toBe(4);
    expect(items).toHaveLength(8);
    expect(items.every((i) => i.status === 'succeeded')).toBe(true);
    // Cada item vira uma conversa auditável — paralelismo não pode perder nenhuma.
    expect(new Set(items.map((i) => i.session_id)).size).toBe(8);
  });

  it('lote paralelo termina mais cedo que o serial (é o ponto da feature)', async () => {
    const backend = createBackend();
    const serialRun = await backend.startBatchRun(await makeRoutine(backend, 1), inputOf(8), {
      skip_processed: false,
    });
    await drain(backend, serialRun.run_id, 200);
    const serial = await backend.getBatchRun(serialRun.run_id);

    const parallelRun = await backend.startBatchRun(await makeRoutine(backend, 4), inputOf(8), {
      skip_processed: false,
    });
    await drain(backend, parallelRun.run_id, 200);
    const parallel = await backend.getBatchRun(parallelRun.run_id);

    const elapsed = (r: typeof serial): number =>
      Date.parse(r!.finished_at!) - Date.parse(r!.started_at!);
    expect(serial?.status).toBe('succeeded');
    expect(parallel?.status).toBe('succeeded');
    expect(elapsed(parallel)).toBeLessThan(elapsed(serial));
  });

  it('o paralelismo do run é congelado no disparo: editar a rotina depois não muda o run', async () => {
    const backend = createBackend();
    const routineId = await makeRoutine(backend, 4);
    const run = await backend.startBatchRun(routineId, inputOf(4), { skip_processed: false });
    expect(run.max_concurrency).toBe(4);

    const routine = (await backend.listRoutines()).find((r) => r.routine_id === routineId)!;
    await backend.saveRoutine({ ...routine, max_concurrency: 1 });

    expect((await backend.getBatchRun(run.run_id))?.max_concurrency).toBe(4);
  });

  it('parar um lote paralelo devolve à fila os itens em execução e deixa o run retomável', async () => {
    const backend = createBackend();
    const routineId = await makeRoutine(backend, 4);
    const run = await backend.startBatchRun(routineId, inputOf(8), { skip_processed: false });

    // Deixa os 4 primeiros itens começarem, mas não terminarem.
    await vi.advanceTimersByTimeAsync(ITEM_MS / 2);
    expect((await backend.listBatchRunItems(run.run_id)).filter((i) => i.status === 'running')).toHaveLength(4);

    await backend.stopBatchRun(run.run_id);
    await vi.advanceTimersByTimeAsync(ITEM_MS * 2);

    const stopped = await backend.getBatchRun(run.run_id);
    const items = await backend.listBatchRunItems(run.run_id);
    expect(stopped?.status).toBe('paused');
    // Nenhum item fica preso em 'running': os interrompidos voltam para a fila.
    expect(items.some((i) => i.status === 'running')).toBe(false);
    expect(items.filter((i) => i.status === 'pending').length).toBeGreaterThan(0);
  });

  it('override do disparo vence o padrão da rotina — e não reescreve a rotina', async () => {
    // É o que a tela de disparo passa a mandar: acelerar UM lote sem reconfigurar a rotina.
    const backend = createBackend();
    const routineId = await makeRoutine(backend, 1);
    const run = await backend.startBatchRun(routineId, inputOf(8), {
      skip_processed: false,
      max_concurrency: 4,
    });

    expect(run.max_concurrency).toBe(4);
    const { peakRunning } = await drain(backend, run.run_id);
    expect(peakRunning).toBe(4);
    // O padrão gravado na rotina segue intocado: o override valeu só para este run.
    expect((await backend.listRoutines()).find((r) => r.routine_id === routineId)?.max_concurrency).toBe(1);
  });

  it('sem override, o disparo usa o padrão da rotina', async () => {
    const backend = createBackend();
    const routineId = await makeRoutine(backend, 2);
    const run = await backend.startBatchRun(routineId, inputOf(4), { skip_processed: false });
    expect(run.max_concurrency).toBe(2);
  });

  it('teto vale para valor fora da faixa que não passou pela UI', async () => {
    const backend = createBackend();
    const routineId = await makeRoutine(backend, 4);
    const run = await backend.startBatchRun(routineId, inputOf(2), {
      skip_processed: false,
      max_concurrency: 999,
    });
    expect(run.max_concurrency).toBe(8);
  });
});
