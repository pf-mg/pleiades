import { createHash, createHmac } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
  MAX_MODEL_OUTPUT_CHARS,
  MAX_RECIPE_STEPS,
  catalogOperations,
  execute,
  runOfficialRecipe,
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

  it('declara catálogo e argumentos nomeados no schema', () => {
    const manifest = JSON.parse(readFileSync(
      new URL('../bundle/tools/cyberchef-offline/tool.json', import.meta.url),
      'utf8',
    ));
    expect(manifest.parameters.properties.action.enum).toEqual(['bake', 'catalog']);
    const recipeArray = manifest.parameters.properties.recipe.anyOf[0];
    expect(recipeArray.items.properties.args.anyOf.map((schema) => schema.type))
      .toEqual(['array', 'object']);
  });

  it('liga a ferramenta ao runtime Node oficial verificado do Pack v2', () => {
    const manifest = JSON.parse(readFileSync(
      new URL('../bundle/tools/cyberchef-offline/tool.json', import.meta.url),
      'utf8',
    ));
    const pack = JSON.parse(readFileSync(new URL('../bundle/pack.json', import.meta.url), 'utf8'));
    expect(manifest.requirements.managed_dependencies).toContainEqual({
      id: 'cyberchef-node',
      executable: 'node_entry',
      env: 'CYBERCHEF_NODE_ENTRY',
    });
    expect(pack.dependencies).toContainEqual(expect.objectContaining({
      id: 'cyberchef-node',
      version: '11.3.0-pleiades.1',
      required: true,
      artifacts: {
        any: expect.objectContaining({
          sha256: 'a454e492cb0c8eb9b4591e3ee0f47c5492999389fae00ce32547db84e3aaba98',
          size_bytes: 73619739,
        }),
      },
    }));
  });

  it('entrega a saída ao Pi sem criar um pseudoartefato de dados', async () => {
    const previousEntry = process.env.CYBERCHEF_ENTRY;
    process.env.CYBERCHEF_ENTRY = new URL(
      '../bundle/tools/cyberchef-offline/run.mjs',
      import.meta.url,
    ).pathname;
    try {
      const envelope = await execute({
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

  it('limita a saída enviada ao contexto do modelo', async () => {
    const previousEntry = process.env.CYBERCHEF_ENTRY;
    process.env.CYBERCHEF_ENTRY = new URL(
      '../bundle/tools/cyberchef-offline/run.mjs',
      import.meta.url,
    ).pathname;
    try {
      const envelope = await execute({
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

  it('usa o runtime oficial, canonicaliza a receita e preserva bytes', async () => {
    const fromBase64 = Object.assign(() => {}, { opName: 'FromBase64', args: { alphabet: {} } });
    const engine = {
      operations: [fromBase64],
      bake: async (_input, recipe) => {
        expect(recipe).toEqual([{ op: 'FromBase64', args: { alphabet: 'standard' } }]);
        return { presentAs: () => Uint8Array.from(Buffer.from('resultado oficial', 'utf8')) };
      },
      help: () => [{ description: 'Decodes <code>Base64</code> data.' }],
    };
    const result = await runOfficialRecipe({
      input: 'cmVzdWx0YWRvIG9maWNpYWw=',
      recipe: [{ op: 'From Base64', args: { alphabet: 'standard' } }],
    }, engine);
    expect(result.engine).toBe('gchq-cyberchef-node');
    expect(result.output).toBe('resultado oficial');
    expect(result.network_used).toBe(false);
  });

  it('expõe catálogo somente com operações oficiais permitidas', async () => {
    const allowed = Object.assign(() => {}, { opName: 'AESDecrypt', args: { key: { type: 'string' } } });
    const network = Object.assign(() => {}, { opName: 'HTTPRequest', args: {} });
    const unknown = Object.assign(() => {}, { opName: 'GenerateUUID', args: {} });
    const result = await catalogOperations({ query: 'aes', limit: 10 }, {
      operations: [allowed, network, unknown],
      bake: async () => null,
      help: (operation) => [{ description: `${operation.opName} <b>offline</b>` }],
    });
    expect(result.official_runtime).toBe(true);
    expect(result.returned_operations).toEqual([
      expect.objectContaining({ name: 'AESDecrypt', description: 'AESDecrypt offline' }),
    ]);
  });

  it('permite consultar o catálogo pelo mesmo envelope usado pelo Pi', async () => {
    const previousEntry = process.env.CYBERCHEF_ENTRY;
    process.env.CYBERCHEF_ENTRY = new URL(
      '../bundle/tools/cyberchef-offline/run.mjs',
      import.meta.url,
    ).pathname;
    try {
      const envelope = await execute({ arguments: { action: 'catalog', query: 'gzip', limit: 10 } });
      const modelResult = JSON.parse(envelope.model_text);
      expect(modelResult.official_runtime).toBe(false);
      expect(modelResult.total_allowed_operations).toBe(37);
      expect(modelResult.returned_operations.map((operation) => operation.name))
        .toEqual(['Gzip']);
    } finally {
      if (previousEntry === undefined) delete process.env.CYBERCHEF_ENTRY;
      else process.env.CYBERCHEF_ENTRY = previousEntry;
    }
  });

  it('bloqueia operações de rede antes de chamar qualquer engine', async () => {
    await expect(runOfficialRecipe({
      input: 'example.com',
      recipe: [{ op: 'DNS over HTTPS' }],
    }, { operations: [], bake: async () => null })).rejects.toThrow('política offline');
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

  it('amplia o fallback portátil com Base32 e bases numéricas', () => {
    const base32 = runRecipe({ input: 'foo', recipe: [{ op: 'To Base32' }, { op: 'From Base32' }] });
    expect(base32.output).toBe('foo');

    const binary = runRecipe({
      input: 'Hi',
      recipe: [{ op: 'To Binary', args: ['Space', 8] }, { op: 'From Binary', args: ['Space', 8] }],
    });
    expect(binary.output).toBe('Hi');

    const decimal = runRecipe({
      input: '65 66 67',
      recipe: [{ op: 'From Decimal', args: ['Space'] }],
    });
    expect(decimal.output).toBe('ABC');
  });

  it('oferece compressão, XOR e HMAC sem dependências externas', () => {
    const compressed = runRecipe({
      input: 'cyberchef portátil',
      recipe: [{ op: 'Gzip' }, { op: 'To Base64' }],
    });
    const restored = runRecipe({
      input: compressed.output,
      recipe: [{ op: 'From Base64' }, { op: 'Gunzip' }],
    });
    expect(restored.output).toBe('cyberchef portátil');

    const xor = runRecipe({
      input: 'ABC',
      recipe: [{ op: 'XOR', args: [{ string: '01', option: 'Hex' }, 'Standard', false] }],
      output_encoding: 'hex',
    });
    expect(xor.output).toBe('404342');

    const mac = runRecipe({
      input: 'mensagem',
      recipe: [{ op: 'HMAC', args: [{ string: 'segredo', option: 'UTF8' }, 'SHA256'] }],
    });
    expect(mac.output).toBe(createHmac('sha256', 'segredo').update('mensagem').digest('hex'));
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
      .toThrow('Operação não suportada pelo fallback v2');
  });

  it('impõe o teto de etapas', () => {
    expect(() => runRecipe({
      input: 'x',
      recipe: Array.from({ length: MAX_RECIPE_STEPS + 1 }, () => ({ op: 'ROT13' })),
    })).toThrow(`entre 1 e ${MAX_RECIPE_STEPS}`);
  });
});
