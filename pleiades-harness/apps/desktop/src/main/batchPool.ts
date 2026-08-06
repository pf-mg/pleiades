/**
 * Pool de execução de itens de rotina (F6 — paralelismo).
 *
 * Vive fora do `realBackend` por uma razão prática: lá, testar isto exigiria instanciar o
 * backend inteiro (Electron, DuckDB, Pi). Aqui a semântica que de fato importa — ordem com
 * paralelismo 1, teto de itens em voo, parada — fica exercitável em milissegundos, que é o
 * que dá para confiar num pool que passou a mexer no ritmo de gravação no workspace.
 */

/**
 * Roda `run` sobre `items` com no máximo `limit` execuções simultâneas.
 *
 * Garantias que o resto do runner assume:
 * 1. **`limit === 1` é o laço serial de sempre**, na mesma ordem de `items` — é o que
 *    mantém o padrão da feature sem mudança de comportamento observável.
 * 2. **Ninguém pega o mesmo item duas vezes.** `cursor++` não tem `await` entre leitura e
 *    incremento, e o Node é single-thread: a região é atômica na prática.
 * 3. **`shouldStop` é consultado antes de cada pegada**, nunca no meio de um item — parar
 *    é decisão sobre o próximo item; interromper o item corrente é com quem chama.
 *
 * Um item que rejeita derruba o pool (via `Promise.all`), então `run` deve tratar os
 * próprios erros — é o que `runBatchItem` faz, marcando o item como `failed`.
 */
export async function runWithConcurrency<T>(
  items: readonly T[],
  limit: number,
  run: (item: T) => Promise<void>,
  hooks: { shouldStop?: () => boolean } = {},
): Promise<void> {
  const workers = Math.max(1, Math.floor(limit));
  let cursor = 0;
  const worker = async (): Promise<void> => {
    for (;;) {
      if (hooks.shouldStop?.()) return;
      const item = items[cursor++];
      if (item === undefined) return;
      await run(item);
    }
  };
  await Promise.all(Array.from({ length: workers }, () => worker()));
}

/**
 * O lote ficou sem item executável?
 *
 * Um worker nunca fica ocioso com fila cheia: ou está processando um item, ou já saiu
 * porque a fila acabou. Logo, "todo item vivo travado num gate" já significa que ninguém
 * vai pegar trabalho novo — mesmo que ainda haja pendentes na fila, eles não têm quem os
 * execute até um humano decidir. Daí o predicado não olhar a fila.
 *
 * Isso mantém intacto o caso serial (1 worker gatado = lote parado, como na Fase 1) e dá
 * ao paralelo a semântica que o `BatchRunStatus` já descrevia: "≥1 item pendente de gate e
 * nenhum item executável restante". `active > 0` exclui a janela entre um item e o
 * próximo, em que ninguém está vivo e o lote apenas respira.
 */
export function isBatchRunBlocked(state: { active: number; gated: number }): boolean {
  return state.active > 0 && state.gated >= state.active;
}
