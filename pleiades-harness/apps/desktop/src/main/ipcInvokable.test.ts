import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * A allowlist `INVOKABLE` do `main/index.ts` é a única porta do renderer para o backend, e é
 * mantida à mão em paralelo ao `renderer/client.ts`. Quando as duas divergem o efeito é
 * traiçoeiro: o `preview:web` chama o mock **direto, sem IPC**, então o método funciona na
 * verificação visual e falha só no Electron, com `method not invokable over IPC` — e, se o
 * método for chamado na carga inicial, o app congela na tela de abertura.
 *
 * Foi exatamente o que aconteceu três vezes: `estimateProjectBundle` (F17),
 * `updateSkillPackage` (F18) e os 11 métodos de Workspace (F19 Fase 1d) chegaram ao app
 * empacotado inalcançáveis. Este teste é a trava: comparar as duas listas custa nada e é a
 * única forma de pegar a divergência sem abrir o Electron.
 *
 * Ler os arquivos como TEXTO é deliberado — `main/index.ts` importa `electron`, que não
 * existe no ambiente de teste, e o `client.ts` é ESM de renderer.
 */

const SRC = join(__dirname, '..');

function read(relativePath: string): string {
  return readFileSync(join(SRC, relativePath), 'utf8');
}

/** Nomes passados ao helper `inv(...)` do cliente IPC — o que o renderer realmente chama. */
function methodsCalledByRenderer(): Set<string> {
  const source = read('renderer/client.ts');
  return new Set([...source.matchAll(/\binv\('([A-Za-z0-9_]+)'/g)].map((m) => m[1]!));
}

/** Nomes declarados na allowlist `INVOKABLE` do processo main. */
function methodsAllowedOverIpc(): Set<string> {
  const source = read('main/index.ts');
  const start = source.indexOf('const INVOKABLE = [');
  expect(start, 'a allowlist INVOKABLE mudou de forma e este teste precisa acompanhar').toBeGreaterThan(-1);
  const body = source.slice(start, source.indexOf('] as const;', start));
  return new Set([...body.matchAll(/'([A-Za-z0-9_]+)'/g)].map((m) => m[1]!));
}

describe('allowlist de IPC', () => {
  it('cobre todo método que o renderer chama', () => {
    const called = methodsCalledByRenderer();
    const allowed = methodsAllowedOverIpc();
    const missing = [...called].filter((m) => !allowed.has(m)).sort();
    expect(
      missing,
      `métodos chamados pelo renderer e ausentes de INVOKABLE (falham só no Electron): ${missing.join(', ')}`,
    ).toEqual([]);
  });

  it('não guarda método que ninguém chama', () => {
    // Superfície morta em uma allowlist é superfície de ataque sem dono: se o renderer não
    // chama mais, o main não precisa continuar aceitando.
    const called = methodsCalledByRenderer();
    const allowed = methodsAllowedOverIpc();
    const stale = [...allowed].filter((m) => !called.has(m)).sort();
    expect(stale, `métodos em INVOKABLE que o renderer não chama: ${stale.join(', ')}`).toEqual([]);
  });

  it('reconhece a superfície esperada (guarda contra regex que para de casar)', () => {
    // Sem isto, um `inv(` que mude de grafia faria os dois testes acima passarem com dois
    // conjuntos vazios — verdes e inúteis.
    expect(methodsCalledByRenderer().size).toBeGreaterThan(80);
    expect(methodsAllowedOverIpc()).toContain('listWorkspaces');
  });
});
