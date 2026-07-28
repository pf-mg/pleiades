import { describe, expect, it } from 'vitest';
import { applyDeepLinkValues, DEEP_LINK_LIMITS, parseTemplateDeepLink, type PromptField } from './index';

describe('parseTemplateDeepLink', () => {
  it('lê id e parâmetros da rota de template', () => {
    const link = parseTemplateDeepLink('pleiades://template/tpl_abc123?area=pericia&assunto=Laudo%20de%20autoria');
    expect(link).toEqual({
      template_id: 'tpl_abc123',
      params: { area: 'pericia', assunto: 'Laudo de autoria' },
    });
  });

  it('recusa outro esquema, outra rota e id fora do slug', () => {
    expect(parseTemplateDeepLink('https://evil.com/template/tpl_x')).toBeNull();
    expect(parseTemplateDeepLink('pleiades://persona/psn_x')).toBeNull();
    expect(parseTemplateDeepLink('pleiades://template/')).toBeNull();
    // Traversal: a URL normaliza para /etc/passwd, e a barra reprova no slug.
    expect(parseTemplateDeepLink('pleiades://template/../../etc/passwd')).toBeNull();
  });

  it('aceita a rota sem diferenciar caixa no host', () => {
    expect(parseTemplateDeepLink('pleiades://TEMPLATE/tpl_x')?.template_id).toBe('tpl_x');
  });

  it('descarta chave fora do slug e mantém a primeira ocorrência de repetida', () => {
    const link = parseTemplateDeepLink('pleiades://template/tpl_x?ok=1&Nao-Ok=2&ok=3');
    expect(link?.params).toEqual({ ok: '1' });
  });

  it('limita a quantidade de parâmetros', () => {
    const many = Array.from({ length: DEEP_LINK_LIMITS.maxParams + 10 }, (_, i) => `c${i}=v`).join('&');
    const link = parseTemplateDeepLink(`pleiades://template/tpl_x?${many}`);
    expect(Object.keys(link?.params ?? {}).length).toBe(DEEP_LINK_LIMITS.maxParams);
  });

  it('não explode com lixo', () => {
    expect(parseTemplateDeepLink('')).toBeNull();
    expect(parseTemplateDeepLink('nao é uma url')).toBeNull();
  });
});

describe('applyDeepLinkValues', () => {
  const fields: PromptField[] = [
    { name: 'assunto', label: 'Assunto', type: 'text', required: true },
    { name: 'corpo', label: 'Corpo', type: 'multiline', required: false },
    { name: 'prazo', label: 'Prazo', type: 'date', required: false },
    { name: 'urgencia', label: 'Urgência', type: 'select', required: false, options: ['baixa', 'alta'] },
    { name: 'anexo', label: 'Anexo', type: 'workspace_file', required: false },
    { name: 'documento', label: 'Documento', type: 'file', required: false },
  ];

  it('aceita valores válidos e reporta parâmetro desconhecido', () => {
    const out = applyDeepLinkValues(fields, { assunto: 'Furto', desconhecido: 'x' });
    expect(out.values).toEqual({ assunto: 'Furto' });
    expect(out.ignored).toEqual(['desconhecido']);
  });

  it('NUNCA preenche campo de arquivo vindo de URL — nos dois tipos', () => {
    const out = applyDeepLinkValues(fields, {
      anexo: '../../../etc/passwd',
      documento: '/Users/alguem/.ssh/id_rsa',
    });
    expect(out.values).toEqual({});
    expect(out.ignored).toEqual(['anexo', 'documento']);
  });

  it('exige que select esteja entre as opções declaradas', () => {
    expect(applyDeepLinkValues(fields, { urgencia: 'alta' }).values).toEqual({ urgencia: 'alta' });
    expect(applyDeepLinkValues(fields, { urgencia: 'altíssima' }).ignored).toEqual(['urgencia']);
  });

  it('exige data ISO', () => {
    expect(applyDeepLinkValues(fields, { prazo: '2026-07-30' }).values).toEqual({ prazo: '2026-07-30' });
    expect(applyDeepLinkValues(fields, { prazo: '30/07/2026' }).ignored).toEqual(['prazo']);
  });

  it('recusa quebra de linha em campo de uma linha, mas aceita em multilinha', () => {
    expect(applyDeepLinkValues(fields, { assunto: 'a\nb' }).ignored).toEqual(['assunto']);
    expect(applyDeepLinkValues(fields, { corpo: 'a\nb' }).values).toEqual({ corpo: 'a\nb' });
  });

  it('recusa valor acima do limite e com byte nulo', () => {
    expect(applyDeepLinkValues(fields, { assunto: 'x'.repeat(DEEP_LINK_LIMITS.maxValueChars + 1) }).ignored).toEqual(['assunto']);
    expect(applyDeepLinkValues(fields, { assunto: 'a\0b' }).ignored).toEqual(['assunto']);
  });
});
