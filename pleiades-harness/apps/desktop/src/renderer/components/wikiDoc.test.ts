import { describe, expect, it } from 'vitest';
import {
  buildWikiPage,
  bundleSourceLabels,
  expandWikiLinks,
  resolveDocHref,
  stripFrontmatter,
} from './wikiDoc';

describe('resolveDocHref', () => {
  it('resolve link relativo à pasta da página atual', () => {
    expect(resolveDocHref('docs/wiki/normas/index.md', 'lei-x.md')).toBe('docs/wiki/normas/lei-x.md');
    expect(resolveDocHref('docs/wiki/index.md', './normas/lei-x.md')).toBe('docs/wiki/normas/lei-x.md');
  });

  it('sobe níveis com ..', () => {
    expect(resolveDocHref('docs/wiki/normas/lei-x.md', '../index.md')).toBe('docs/wiki/index.md');
    expect(resolveDocHref('a/b/c/d.md', '../../x.md')).toBe('a/x.md');
  });

  it('trata caminho iniciado por / como raiz do projeto', () => {
    expect(resolveDocHref('docs/wiki/normas/lei-x.md', '/inicio.md')).toBe('inicio.md');
  });

  it('completa a extensão .md de links de wiki sem extensão', () => {
    expect(resolveDocHref('inicio.md', 'Nota sobre X')).toBe('Nota sobre X.md');
    expect(resolveDocHref('inicio.md', 'anexos/planilha.xlsx')).toBe('anexos/planilha.xlsx');
  });

  it('ignora âncora e a descarta do alvo', () => {
    expect(resolveDocHref('wiki/a.md', '#secao')).toBeNull();
    expect(resolveDocHref('wiki/a.md', 'b.md#secao')).toBe('wiki/b.md');
  });

  it('decodifica percent-encoding de nomes com espaço', () => {
    expect(resolveDocHref('wiki/a.md', 'Lei%20do%20Ar.md')).toBe('wiki/Lei do Ar.md');
  });

  // O `..` em excesso é absorvido aqui; a contenção que vale é a do processo principal
  // (`resolveWorkspaceTarget`), que recusa qualquer alvo fora da raiz do projeto.
  it('não escapa da raiz com .. em excesso', () => {
    expect(resolveDocHref('a.md', '../../../etc/passwd')).toBe('etc/passwd.md');
  });
});

describe('expandWikiLinks', () => {
  it('converte wikilink simples', () => {
    expect(expandWikiLinks('veja [[Nota]] aqui')).toBe('veja [Nota](Nota.md) aqui');
  });

  it('usa o rótulo depois da barra vertical', () => {
    expect(expandWikiLinks('[[normas/Lei X|a lei]]')).toBe('[a lei](normas/Lei%20X.md)');
  });

  it('descarta a âncora do alvo', () => {
    expect(expandWikiLinks('[[Nota#Seção]]')).toBe('[Nota](Nota.md)');
  });

  it('preserva a extensão quando o alvo já tem uma', () => {
    expect(expandWikiLinks('[[anexo.pdf]]')).toBe('[anexo.pdf](anexo.pdf)');
  });

  it('não mexe em wikilinks dentro de bloco de código', () => {
    const md = 'antes\n\n```\n[[isto e codigo]]\n```\n\n[[Nota]]';
    expect(expandWikiLinks(md)).toBe('antes\n\n```\n[[isto e codigo]]\n```\n\n[Nota](Nota.md)');
  });
});

describe('bundleSourceLabels', () => {
  it('mostra só o nome do arquivo quando não há colisão', () => {
    expect(
      bundleSourceLabels([
        'Casa/Organização/Cômodos/Quarto do Henrique.md',
        'docs/wiki/normas/lei-x.md',
      ]),
    ).toEqual(['Quarto do Henrique.md', 'lei-x.md']);
  });

  it('acrescenta a pasta só nos rótulos que colidem', () => {
    expect(
      bundleSourceLabels(['wiki/normas/index.md', 'wiki/glossario/index.md', 'wiki/log.md']),
    ).toEqual(['normas/index.md', 'glossario/index.md', 'log.md']);
  });

  it('sobe mais níveis enquanto a colisão persistir', () => {
    expect(
      bundleSourceLabels(['a/comum/index.md', 'b/comum/index.md']),
    ).toEqual(['a/comum/index.md', 'b/comum/index.md']);
  });

  it('não quebra com caminho de um segmento só nem com lista vazia', () => {
    expect(bundleSourceLabels(['inicio.md'])).toEqual(['inicio.md']);
    expect(bundleSourceLabels([])).toEqual([]);
  });

  it('tolera caminhos idênticos repetidos sem entrar em laço', () => {
    expect(bundleSourceLabels(['wiki/a.md', 'wiki/a.md'])).toEqual(['wiki/a.md', 'wiki/a.md']);
  });
});

describe('stripFrontmatter', () => {
  it('separa frontmatter do corpo', () => {
    const { body, fields } = stripFrontmatter('---\ntitle: Lei do Ar\ntags: [ar, norma]\n---\n# Lei do Ar\n');
    expect(body).toBe('# Lei do Ar\n');
    expect(fields.get('title')).toBe('Lei do Ar');
  });

  it('deixa o texto intacto quando não há frontmatter', () => {
    expect(stripFrontmatter('# Só o título\n').body).toBe('# Só o título\n');
  });

  it('não confunde uma régua horizontal no meio do texto com frontmatter', () => {
    const text = '# Título\n\n---\n\nresto';
    expect(stripFrontmatter(text).body).toBe(text);
  });
});

describe('buildWikiPage', () => {
  it('prioriza o título do frontmatter', () => {
    const page = buildWikiPage('wiki/lei.md', '---\ntitle: Lei do Ar\ntags: ar, norma\n---\n# Outro\n', false);
    expect(page.title).toBe('Lei do Ar');
    expect(page.tags).toEqual(['ar', 'norma']);
    expect(page.body).toBe('# Outro\n');
  });

  it('cai para o primeiro heading e depois para o nome do arquivo', () => {
    expect(buildWikiPage('wiki/lei.md', '# Lei do Ar\n\ntexto', false).title).toBe('Lei do Ar');
    expect(buildWikiPage('wiki/lei.md', 'sem heading', false).title).toBe('lei.md');
  });

  it('remove o # das tags no estilo Obsidian', () => {
    expect(buildWikiPage('a.md', '---\ntags: #ar, #agua\n---\ntexto', false).tags).toEqual(['ar', 'agua']);
  });
});
