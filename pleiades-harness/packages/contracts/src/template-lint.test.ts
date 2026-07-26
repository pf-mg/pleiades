import { describe, expect, it } from 'vitest';
import {
  applyDeepLinkValues,
  buildTemplateDeepLink,
  lintPromptTemplate,
  parseTemplateDeepLink,
  type PromptField,
} from './index';

describe('lintPromptTemplate', () => {
  it('pega o caso real: {{TEXTO}} em maiúsculas com campo "texto" declarado', () => {
    const findings = lintPromptTemplate({
      body: 'Extraia entidades.\n\n=== TEXTO\n{{TEXTO}}',
      fields: [{ name: 'texto', label: 'Texto', type: 'workspace_file', required: true }],
    });
    const naoReconhecido = findings.find((f) => f.code === 'placeholder_nao_reconhecido');
    expect(naoReconhecido?.severity).toBe('error');
    expect(naoReconhecido?.message).toContain('troque para {{texto}}');
    // E o campo declarado aparece como órfão, porque o corpo nunca o usa.
    expect(findings.some((f) => f.code === 'campo_sem_placeholder' && f.target === 'texto')).toBe(true);
  });

  it('não acusa nada num template correto', () => {
    expect(
      lintPromptTemplate({
        body: 'Resuma {{texto}} em {{limite}} parágrafos.',
        fields: [
          { name: 'texto', label: 'Texto', type: 'multiline', required: true },
          { name: 'limite', label: 'Limite', type: 'select', required: true, options: ['2', '3'] },
        ],
      }),
    ).toEqual([]);
  });

  it('avisa seleção sem opções', () => {
    const f = lintPromptTemplate({
      body: '{{urgencia}}',
      fields: [{ name: 'urgencia', label: 'Urgência', type: 'select', required: true }],
    });
    expect(f.find((x) => x.code === 'select_sem_opcoes')?.severity).toBe('error');
  });

  it('trata placeholder sem declaração como informativo, não erro', () => {
    const f = lintPromptTemplate({ body: 'Olá {{nome}}', fields: [] });
    expect(f).toHaveLength(1);
    expect(f[0]?.code).toBe('placeholder_sem_campo');
    expect(f[0]?.severity).toBe('info');
  });

  it('não repete achado para o mesmo placeholder citado várias vezes', () => {
    const f = lintPromptTemplate({ body: '{{ABC}} e de novo {{ABC}}', fields: [] });
    expect(f.filter((x) => x.code === 'placeholder_nao_reconhecido')).toHaveLength(1);
  });
});

describe('buildTemplateDeepLink', () => {
  it('faz ida e volta com o parser', () => {
    const valores = { assunto: 'Furto qualificado', urgencia: 'alta' };
    const url = buildTemplateDeepLink('tpl_abc', valores);
    expect(parseTemplateDeepLink(url)).toEqual({ template_id: 'tpl_abc', params: valores });
  });

  it('omite valor vazio e chave fora do slug', () => {
    const url = buildTemplateDeepLink('tpl_abc', { ok: 'x', vazio: '', 'Nao-Ok': 'y' });
    expect(url).toBe('pleiades://template/tpl_abc?ok=x');
  });

  it('sem valores, gera link limpo sem "?"', () => {
    expect(buildTemplateDeepLink('tpl_abc')).toBe('pleiades://template/tpl_abc');
  });

  it('preserva acento e espaço na ida e volta', () => {
    const url = buildTemplateDeepLink('tpl_x', { categorias: 'Ofício, Laudo, Requisição' });
    expect(parseTemplateDeepLink(url)?.params.categorias).toBe('Ofício, Laudo, Requisição');
  });

  it('o link gerado sobrevive ao filtro de campos', () => {
    const fields: PromptField[] = [
      { name: 'assunto', label: 'Assunto', type: 'text', required: true },
      { name: 'anexo', label: 'Anexo', type: 'workspace_file', required: false },
    ];
    // Mesmo que alguém monte o link com o campo de arquivo, o filtro o descarta.
    const url = buildTemplateDeepLink('tpl_x', { assunto: 'Furto', anexo: 'a.pdf' });
    const link = parseTemplateDeepLink(url)!;
    const { values, ignored } = applyDeepLinkValues(fields, link.params);
    expect(values).toEqual({ assunto: 'Furto' });
    expect(ignored).toEqual(['anexo']);
  });
});
