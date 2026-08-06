/**
 * F6 — paralelismo de rotinas. O teste que mais importa aqui é o PRIMEIRO: com o padrão
 * (1 simultâneo) o pool tem de se comportar exatamente como o laço serial que ele
 * substituiu, na mesma ordem. Um lote de rotina grava arquivos no workspace do usuário e
 * commita no Git dele; mudar o ritmo por acidente numa rotina que ninguém reconfigurou
 * seria uma regressão silenciosa em cima de dados reais.
 */
import { describe, expect, it, vi } from 'vitest';
import { isBatchRunBlocked, runWithConcurrency } from './batchPool';

/** Promessa controlada externamente — deixa o teste decidir quando cada item termina. */
function deferred(): { promise: Promise<void>; resolve: () => void } {
  let resolve!: () => void;
  const promise = new Promise<void>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

describe('runWithConcurrency', () => {
  it('com limite 1 executa na ordem original, um de cada vez (comportamento histórico)', async () => {
    const items = ['a', 'b', 'c', 'd'];
    const order: string[] = [];
    let inFlight = 0;
    let maxInFlight = 0;

    await runWithConcurrency(items, 1, async (item) => {
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      order.push(item);
      await Promise.resolve();
      inFlight -= 1;
    });

    expect(order).toEqual(items);
    expect(maxInFlight).toBe(1);
  });

  it('respeita o teto de itens em voo e mesmo assim processa todos', async () => {
    const items = Array.from({ length: 8 }, (_, i) => i);
    const gates = items.map(() => deferred());
    const started: number[] = [];
    let inFlight = 0;
    let maxInFlight = 0;

    const done = runWithConcurrency(items, 4, async (item) => {
      started.push(item);
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      await gates[item]!.promise;
      inFlight -= 1;
    });

    // Os 4 workers arrancam juntos e param no gate: o 5º item não pode ter começado.
    await Promise.resolve();
    expect(started).toEqual([0, 1, 2, 3]);

    for (const gate of gates) gate.resolve();
    await done;

    expect(started.sort((a, b) => a - b)).toEqual(items);
    expect(maxInFlight).toBe(4);
    expect(inFlight).toBe(0);
  });

  it('dois workers nunca pegam o mesmo item', async () => {
    const items = Array.from({ length: 50 }, (_, i) => i);
    const seen: number[] = [];
    await runWithConcurrency(items, 8, async (item) => {
      // `await` no meio é justamente a janela em que uma fila mal escrita duplicaria.
      await Promise.resolve();
      seen.push(item);
    });
    expect(seen).toHaveLength(50);
    expect(new Set(seen).size).toBe(50);
  });

  it('para de pegar itens novos assim que shouldStop vira verdadeiro', async () => {
    const items = Array.from({ length: 10 }, (_, i) => i);
    const processed: number[] = [];
    let stop = false;

    await runWithConcurrency(
      items,
      2,
      async (item) => {
        processed.push(item);
        if (processed.length === 4) stop = true;
        await Promise.resolve();
      },
      { shouldStop: () => stop },
    );

    // Os 2 workers podem terminar o item que já estava em voo, mas nada além disso.
    expect(processed.length).toBeGreaterThanOrEqual(4);
    expect(processed.length).toBeLessThanOrEqual(6);
    expect(processed.length).toBeLessThan(items.length);
  });

  it('não executa nada quando a parada já foi pedida antes do primeiro item', async () => {
    const run = vi.fn(async () => {});
    await runWithConcurrency([1, 2, 3], 4, run, { shouldStop: () => true });
    expect(run).not.toHaveBeenCalled();
  });

  it('lista vazia termina sem executar nada', async () => {
    const run = vi.fn(async () => {});
    await runWithConcurrency([], 4, run);
    expect(run).not.toHaveBeenCalled();
  });

  it('mais workers que itens não quebra nem duplica', async () => {
    const processed: number[] = [];
    await runWithConcurrency([1, 2], 8, async (i) => {
      await Promise.resolve();
      processed.push(i);
    });
    expect(processed.sort()).toEqual([1, 2]);
  });

  it('limite inválido degrada para serial em vez de travar o lote', async () => {
    const processed: number[] = [];
    await runWithConcurrency([1, 2, 3], 0, async (i) => {
      processed.push(i);
    });
    expect(processed).toEqual([1, 2, 3]);
  });
});

describe('isBatchRunBlocked', () => {
  it('um gate entre vários itens vivos NÃO para o lote (a diferença central do paralelismo)', () => {
    expect(isBatchRunBlocked({ active: 4, gated: 1 })).toBe(false);
    expect(isBatchRunBlocked({ active: 4, gated: 3 })).toBe(false);
  });

  it('todos os itens vivos travados num gate = lote sem item executável', () => {
    expect(isBatchRunBlocked({ active: 4, gated: 4 })).toBe(true);
  });

  it('caso serial preservado: o único item vivo gatado para o lote', () => {
    // É o comportamento da Fase 1, que o paralelismo não pode ter perdido pelo caminho.
    expect(isBatchRunBlocked({ active: 1, gated: 1 })).toBe(true);
  });

  it('lote sem ninguém vivo está entre itens (ou terminando), não bloqueado', () => {
    expect(isBatchRunBlocked({ active: 0, gated: 0 })).toBe(false);
  });
});
