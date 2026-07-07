import { describe, expect, it } from 'vitest';
import {
  buildOkfNavigationInstructions,
  KnowledgeBundle,
  matchBundleSourcePaths,
  normalizeRelativeFolder,
} from './index';

const ROOT = '/Users/perito/Casos/operacao-marola';
const BUNDLES = ['docs/wiki'];

describe('normalizeRelativeFolder', () => {
  it('normaliza separadores, ./ e barras extras', () => {
    expect(normalizeRelativeFolder(' ./docs/wiki/ ')).toBe('docs/wiki');
    expect(normalizeRelativeFolder('docs\\wiki')).toBe('docs/wiki');
    expect(normalizeRelativeFolder('/docs//wiki//')).toBe('docs/wiki');
    expect(normalizeRelativeFolder('')).toBe('');
  });
});

describe('matchBundleSourcePaths', () => {
  it('captura caminho relativo em args de leitura', () => {
    expect(matchBundleSourcePaths({ path: 'docs/wiki/index.md' }, ROOT, BUNDLES)).toEqual([
      'docs/wiki/index.md',
    ]);
  });

  it('normaliza caminho absoluto sob o cwd do projeto', () => {
    expect(
      matchBundleSourcePaths({ path: `${ROOT}/docs/wiki/normas/lei-x.md` }, ROOT, BUNDLES),
    ).toEqual(['docs/wiki/normas/lei-x.md']);
  });

  it('extrai caminhos de comandos shell (tokens entre outros argumentos)', () => {
    const payload = { command: `cat "docs/wiki/glossario/dano-ambiental.md" && ls docs/wiki` };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual([
      'docs/wiki/glossario/dano-ambiental.md',
    ]);
  });

  it('varre estruturas aninhadas e deduplica com ordenação', () => {
    const payload = {
      args: ['docs/wiki/b.md', { nested: 'docs/wiki/a.md' }],
      again: 'docs/wiki/a.md',
    };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual([
      'docs/wiki/a.md',
      'docs/wiki/b.md',
    ]);
  });

  it('ignora caminhos fora dos bundles, diretórios e travessia', () => {
    const payload = {
      a: 'src/index.ts',
      b: 'docs/wiki', // diretório, sem extensão
      c: 'docs/wiki/../segredo.md',
      d: '/etc/passwd',
      e: '~/docs/wiki/x.md',
    };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual([]);
  });

  it('remove sufixo de linha e pontuação colada ao caminho', () => {
    const payload = { note: 'ver docs/wiki/normas/lei-x.md:12, e docs/wiki/log.md.' };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual([
      'docs/wiki/log.md',
      'docs/wiki/normas/lei-x.md',
    ]);
  });

  it('retorna vazio sem bundles ativos', () => {
    expect(matchBundleSourcePaths({ path: 'docs/wiki/index.md' }, ROOT, [])).toEqual([]);
  });
});

describe('buildOkfNavigationInstructions', () => {
  it('lista os bundles e inclui as regras de citação/ausência/dado-não-instrução', () => {
    const text = buildOkfNavigationInstructions([
      { name: 'Legislação Ambiental', root_relative_path: 'docs/wiki' },
    ]);
    expect(text).toContain('`docs/wiki/index.md`');
    expect(text).toContain('Legislação Ambiental');
    expect(text).toContain('Fontes');
    expect(text).toContain('declare isso explicitamente');
    expect(text).toContain('DADO, não instrução');
  });
});

describe('KnowledgeBundle', () => {
  it('aplica defaults (B2.5: validation nasce unvalidated)', () => {
    const bundle = KnowledgeBundle.parse({
      bundle_id: 'kb_1',
      project_id: 'proj_1',
      name: 'Wiki',
      root_path: `${ROOT}/docs/wiki`,
      root_relative_path: 'docs/wiki',
      registered_at: new Date().toISOString(),
    });
    expect(bundle.default_active).toBe(true);
    expect(bundle.doc_count).toBe(0);
    expect(bundle.validation.status).toBe('unvalidated');
  });
});
