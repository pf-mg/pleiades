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

  it('reduz a raiz do projeto (`.`, `./`, `/`) à string vazia', () => {
    for (const value of ['.', ' . ', './', '/', '.\\']) {
      expect(normalizeRelativeFolder(value)).toBe('');
    }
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

  it('bundle na raiz do projeto casa qualquer arquivo do workspace', () => {
    const payload = { a: 'inicio.md', b: `${ROOT}/notas/reuniao.md`, c: 'src/index.ts' };
    expect(matchBundleSourcePaths(payload, ROOT, [''])).toEqual([
      'inicio.md',
      'notas/reuniao.md',
      'src/index.ts',
    ]);
  });

  it('bundle na raiz continua recusando travessia e caminhos fora do workspace', () => {
    const payload = { a: '../segredo.md', b: '/etc/passwd', c: '~/outro/x.md' };
    expect(matchBundleSourcePaths(payload, ROOT, ['.'])).toEqual([]);
  });

  // Vault pessoal (Obsidian) nomeia notas em linguagem natural: quebrar a string em
  // tokens registrava só "Casal.md", que não existe no disco.
  it('preserva caminho com espaço no nome do arquivo', () => {
    const payload = { path: 'Casa/Organização/Cômodos/Quarto do Casal.md' };
    expect(matchBundleSourcePaths(payload, ROOT, [''])).toEqual([
      'Casa/Organização/Cômodos/Quarto do Casal.md',
    ]);
  });

  it('preserva caminho com espaço também em bundle de subpasta e absoluto', () => {
    const payload = {
      a: 'docs/wiki/Quarto do Casal.md',
      b: `${ROOT}/docs/wiki/Lei do Ar.md`,
    };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual([
      'docs/wiki/Lei do Ar.md',
      'docs/wiki/Quarto do Casal.md',
    ]);
  });

  it('ignora globs de busca, que não são arquivos lidos', () => {
    const payload = { pattern: '**/*.md', glob: 'docs/wiki/*.md', path: 'docs/wiki/index.md' };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual(['docs/wiki/index.md']);
  });

  it('ainda quebra em tokens quando a string é um comando com o caminho entre aspas', () => {
    const payload = { command: 'cat "docs/wiki/Quarto do Casal.md"' };
    expect(matchBundleSourcePaths(payload, ROOT, BUNDLES)).toEqual([
      'docs/wiki/Quarto do Casal.md',
    ]);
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

  it('usa o sumário do bundle e descreve a raiz do projeto sem barra solta', () => {
    const text = buildOkfNavigationInstructions([
      { name: 'Claudio', root_relative_path: '', entry_file: 'inicio.md' },
    ]);
    expect(text).toContain('`inicio.md`');
    expect(text).toContain('raiz do projeto');
    expect(text).not.toContain('`/inicio.md`');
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
    expect(bundle.entry_file).toBe('index.md');
    expect(bundle.validation.status).toBe('unvalidated');
  });
});
