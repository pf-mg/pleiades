import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
  MAX_MODEL_OUTPUT_CHARS,
  MAX_RECIPE_STEPS,
  execute,
  runRecipe,
} from '../bundle/tools/cyberchef-offline/run.mjs';

describe('cyberchef_offline headless recipe adapter', () => {
  it('decodifica Base64 no formato de receita exportado pelo CyberChef', () => {
    const result = runRecipe({
      input: 'aHR0cHM6Ly9leGFtcGxlLmNvbS9sb2dpbj91c2VyPWFkbWlu',
      recipe: [{ op: 'From Base64', args: ['A-Za-z0-9+/=', true, false] }],
    });
    expect(result.output).toBe('https://example.com/login?user=admin');
    expect(result.output_encoding).toBe('utf8');
    expect(result.network_used).toBe(false);
  });

  it('tolera a receita textual e o alias produzidos pelo Pi no teste real', () => {
    const input = 'aHR0cHM6Ly9leGFtcGxlLmNvbS9sb2dpbj91c2VyPWFkbWlu';
    const result = runRecipe({
      input,
      input_encoding: 'utf8',
      recipe: JSON.stringify([{ op: 'Base64 From', args: [input] }]),
      output_encoding: 'utf8',
    });
    expect(result.output).toBe('https://example.com/login?user=admin');
    expect(result.recipe).toEqual([{ op: 'From Base64', args: [] }]);
  });

  it('declara no schema que recipe aceita array ou JSON textual', () => {
    const manifest = JSON.parse(readFileSync(
      new URL('../bundle/tools/cyberchef-offline/tool.json', import.meta.url),
      'utf8',
    ));
    expect(manifest.parameters.properties.recipe.anyOf.map((schema) => schema.type))
      .toEqual(['array', 'string']);
  });

  it('entrega a saída ao Pi sem criar um pseudoartefato de dados', () => {
    const previousEntry = process.env.CYBERCHEF_ENTRY;
    process.env.CYBERCHEF_ENTRY = new URL(
      '../bundle/tools/cyberchef-offline/run.mjs',
      import.meta.url,
    ).pathname;
    try {
      const envelope = execute({
        arguments: {
          input: 'RFNDN3tyM3N1bHRfY3liZXJjaGVmfQ==',
          recipe: [{ op: 'From Base64' }],
        },
      });
      const modelResult = JSON.parse(envelope.model_text);
      expect(modelResult.output).toBe('DSC7{r3sult_cyberchef}');
      expect(modelResult.output_truncated).toBe(false);
      expect(modelResult.network_used).toBe(false);
      expect(envelope).not.toHaveProperty('artifact');
    } finally {
      if (previousEntry === undefined) delete process.env.CYBERCHEF_ENTRY;
      else process.env.CYBERCHEF_ENTRY = previousEntry;
    }
  });

  it('limita a saída enviada ao contexto do modelo', () => {
    const previousEntry = process.env.CYBERCHEF_ENTRY;
    process.env.CYBERCHEF_ENTRY = new URL(
      '../bundle/tools/cyberchef-offline/run.mjs',
      import.meta.url,
    ).pathname;
    try {
      const envelope = execute({
        arguments: {
          input: 'x'.repeat(MAX_MODEL_OUTPUT_CHARS + 1),
          recipe: [{ op: 'ROT13' }],
        },
      });
      const modelResult = JSON.parse(envelope.model_text);
      expect(modelResult.output).toHaveLength(MAX_MODEL_OUTPUT_CHARS);
      expect(modelResult.output_truncated).toBe(true);
    } finally {
      if (previousEntry === undefined) delete process.env.CYBERCHEF_ENTRY;
      else process.env.CYBERCHEF_ENTRY = previousEntry;
    }
  });

  it('encadeia URL Decode e Defang URL com defaults compatíveis', () => {
    const result = runRecipe({
      input: 'https%3A%2F%2Fexample.com%2Fa%3Fb%3D1',
      recipe: [
        { op: 'URL Decode', args: [true] },
        { op: 'Defang URL', args: [true, true, true, 'Everything'] },
      ],
    });
    expect(result.output).toBe('hxxps[://]example[.]com/a?b=1');
  });

  it('preserva bytes em cadeias hex e permite saída binária explícita', () => {
    const result = runRecipe({
      input: '00 ff 41',
      input_encoding: 'hex',
      recipe: [{ op: 'To Base64' }],
      output_encoding: 'utf8',
    });
    expect(result.output).toBe('AP9B');
  });

  it('executa as transformações comuns restantes com nomes oficiais', () => {
    const encoded = runRecipe({ input: 'a b', recipe: [{ op: 'URL Encode', args: [false] }] });
    expect(encoded.output).toBe('a%20b');

    const hex = runRecipe({
      input: 'Olá',
      recipe: [{ op: 'To Hex', args: ['Colon', 0] }, { op: 'From Hex', args: ['Colon'] }],
    });
    expect(hex.output).toBe('Olá');

    const rotated = runRecipe({ input: 'Abc-123', recipe: [{ op: 'ROT13', args: [true, true, true, 13] }] });
    expect(rotated.output).toBe('Nop-456');

    const fanged = runRecipe({ input: 'hxxps[://]example[.]com', recipe: [{ op: 'Fang URL' }] });
    expect(fanged.output).toBe('https://example.com');

    const ip = runRecipe({ input: 'Consulte 192.0.2.1.', recipe: [{ op: 'Defang IP Addresses' }] });
    expect(ip.output).toBe('Consulte 192[.]0[.]2[.]1.');

    const md5 = runRecipe({ input: 'abc', recipe: [{ op: 'MD5' }] });
    expect(md5.output).toBe(createHash('md5').update('abc').digest('hex'));
  });

  it('calcula SHA2 determinístico com o backend criptográfico local', () => {
    const result = runRecipe({ input: 'abc', recipe: [{ op: 'SHA2', args: ['256', 64] }] });
    expect(result.output).toBe(createHash('sha256').update('abc').digest('hex'));
  });

  it('rejeita operações fora do subconjunto em vez de simular suporte', () => {
    expect(() => runRecipe({ input: 'x', recipe: [{ op: 'AES Decrypt', args: [] }] }))
      .toThrow('Operação não suportada na API v1');
  });

  it('impõe o teto de etapas', () => {
    expect(() => runRecipe({
      input: 'x',
      recipe: Array.from({ length: MAX_RECIPE_STEPS + 1 }, () => ({ op: 'ROT13' })),
    })).toThrow(`entre 1 e ${MAX_RECIPE_STEPS}`);
  });
});
