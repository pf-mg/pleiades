/**
 * F6 — mover uma rotina para outro projeto.
 *
 * A troca é permitida (antes era travada na UI), mas nunca carrega permissão do projeto
 * antigo: a rota de inferência é re-derivada da política do destino e a config que dependia
 * do projeto antigo volta ao padrão (§5.1/§5.2 da spec). Os testes rodam contra o backend do
 * preview, que compartilha esta regra com o backend real.
 *
 * Projetos semeados usados aqui: `proj_acervo` (pleiades_server_allowed, git
 * auto_on_approval) e `proj_marola` (local_only, git manual).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BatchInput } from '@pleiades/contracts';
import { createBackend } from './backend';

const ACERVO = 'proj_acervo';
const MAROLA = 'proj_marola';
const PERSONA_ID = 'psn_dci';

const input: BatchInput = { kind: 'files', relative_paths: ['documentos/doc-0.pdf', 'documentos/doc-1.pdf'] };

async function routineInAcervo(backend: ReturnType<typeof createBackend>) {
  return backend.saveRoutine({
    name: 'Classificar pareceres',
    project_id: ACERVO,
    action: { kind: 'persona_task', persona_id: PERSONA_ID, task_prompt: 'classifique $item.file' },
    model: 'PLEIADES-Forense-70B',
    git_granularity: 'per_file',
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(Math, 'random').mockReturnValue(0);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('mover rotina de projeto', () => {
  it('re-deriva a rota da política do destino e volta modelo e commit ao padrão', async () => {
    const backend = createBackend();
    const created = await routineInAcervo(backend);
    expect(created.inference_route).toBe('pleiades_server_allowed');

    // O patch insiste na rota e no modelo antigos — o backend não é obrigado a acreditar.
    const moved = await backend.saveRoutine({ ...created, project_id: MAROLA });

    expect(moved.routine_id).toBe(created.routine_id);
    expect(moved.project_id).toBe(MAROLA);
    expect(moved.inference_route).toBe('local_only');
    expect(moved.model).toBeNull();
    expect(moved.git_granularity).toBe('end_of_run');
  });

  it('editar sem trocar de projeto preserva a rota travada na criação', async () => {
    const backend = createBackend();
    const created = await routineInAcervo(backend);

    const renamed = await backend.saveRoutine({ ...created, name: 'Classificar pareceres (v2)' });

    expect(renamed.inference_route).toBe('pleiades_server_allowed');
    expect(renamed.model).toBe('PLEIADES-Forense-70B');
    expect(renamed.git_granularity).toBe('per_file');
  });

  it('registra a troca na auditoria, nomeando origem e destino', async () => {
    const backend = createBackend();
    const created = await routineInAcervo(backend);
    await backend.saveRoutine({ ...created, project_id: MAROLA });

    const events = await backend.listAuditEvents();
    const entry = events.find((e) => e.kind === 'routine.save' && e.summary.includes('movida'));
    expect(entry?.summary).toContain('Acervo Regulatório');
    expect(entry?.summary).toContain('Operação Marola');
    expect(entry?.summary).toContain('local_only');
  });

  it('recusa a troca enquanto houver execução viva da rotina', async () => {
    const backend = createBackend();
    const created = await routineInAcervo(backend);
    const run = await backend.startBatchRun(created.routine_id, input, {
      skip_processed: false,
      schedule: { kind: 'at', start_at: new Date(Date.now() + 3_600_000).toISOString(), run_on_next_launch: 'skip' },
    });
    expect(run.status).toBe('scheduled');

    await expect(backend.saveRoutine({ ...created, project_id: MAROLA })).rejects.toThrow(/não concluída/);
    expect((await backend.listRoutines())[0]?.project_id).toBe(ACERVO);
  });

  it('libera a troca quando a execução deixa de estar viva', async () => {
    const backend = createBackend();
    const created = await routineInAcervo(backend);
    const run = await backend.startBatchRun(created.routine_id, input, {
      skip_processed: false,
      schedule: { kind: 'at', start_at: new Date(Date.now() + 3_600_000).toISOString(), run_on_next_launch: 'skip' },
    });
    await backend.stopBatchRun(run.run_id);
    expect((await backend.getBatchRun(run.run_id))?.status).toBe('cancelled');

    const moved = await backend.saveRoutine({ ...created, project_id: MAROLA });
    expect(moved.project_id).toBe(MAROLA);
    // O run cancelado continua atribuído ao projeto em que foi autorizado.
    expect((await backend.getBatchRun(run.run_id))?.project_id).toBe(ACERVO);
  });
});
