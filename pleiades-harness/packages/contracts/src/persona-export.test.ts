import { describe, expect, it } from 'vitest';
import { buildAnalistaDadosPersona, parsePersonasExport, serializePersonas } from './index';

describe('export/import de personas (F9 fase 1)', () => {
  const persona = buildAnalistaDadosPersona(new Date().toISOString());

  it('roundtrip: serializa e parseia de volta as mesmas personas', () => {
    const json = serializePersonas([persona]);
    const parsed = parsePersonasExport(json);
    expect(parsed).toHaveLength(1);
    expect(parsed[0]).toEqual(persona);
  });

  it('rejeita JSON inválido com mensagem acionável', () => {
    expect(() => parsePersonasExport('{nope')).toThrow('não é um JSON válido');
  });

  it('rejeita formato errado (ex.: export de templates)', () => {
    const wrong = JSON.stringify({ format: 'pleiades-prompt-templates', version: 1, templates: [] });
    expect(() => parsePersonasExport(wrong)).toThrow('pleiades-personas');
  });
});
