/**
 * F16 Fase 2 — registro de provedores: migração do LM Studio e trilha de declarações.
 *
 * O ponto sensível aqui é o §6.4: a zona declarada é uma ATESTAÇÃO auditável. Se trocar a
 * zona reescrevesse o passado, seria possível reclassificar a posteriori o sigilo sob o qual
 * um conteúdo já foi enviado — que é exatamente o que a trilha existe para impedir.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  LMSTUDIO_MIGRATED_PROVIDER_ID,
  migrateLmStudioProvider,
  newProviderId,
  removeProvider,
  saveProviders,
  upsertProvider,
  type HarnessSettings,
  type OpenAiProviderConfig,
} from './settings.js';

const T0 = '2026-08-04T10:00:00.000Z';
const T1 = '2026-08-05T11:30:00.000Z';

function provider(over: Partial<OpenAiProviderConfig> = {}): OpenAiProviderConfig {
  return {
    id: 'lab',
    label: 'Servidor Lab',
    baseUrl: 'http://192.0.2.10:8000',
    trustZone: 'institutional',
    enabled: true,
    runtime: 'vllm',
    declaredAt: T0,
    declaredZoneHistory: [{ zone: 'institutional', at: T0 }],
    ...over,
  };
}

describe('migração do LM Studio singleton (§5.2)', () => {
  it('cria a entrada de loopback com zona machine e devolve o token legado', () => {
    const settings: HarnessSettings = {
      lmStudioUrl: 'http://127.0.0.1:1234',
      lmStudioApiKey: 'token-antigo',
    };
    const { providers, legacyApiKey, migrated } = migrateLmStudioProvider(settings, T0);
    expect(migrated).toBe(true);
    expect(legacyApiKey).toBe('token-antigo');
    expect(providers).toHaveLength(1);
    expect(providers[0]).toMatchObject({
      id: LMSTUDIO_MIGRATED_PROVIDER_ID,
      baseUrl: 'http://127.0.0.1:1234',
      trustZone: 'machine',
      enabled: true,
      runtime: 'lm_studio',
    });
  });

  it('registra a declaração inicial na trilha', () => {
    const { providers } = migrateLmStudioProvider({ lmStudioUrl: 'http://127.0.0.1:1234' }, T0);
    expect(providers[0]?.declaredZoneHistory).toEqual([{ zone: 'machine', at: T0 }]);
    expect(providers[0]?.declaredAt).toBe(T0);
  });

  it('é idempotente — não roda de novo depois de migrado', () => {
    const already: HarnessSettings = { openAiProviders: [], lmStudioUrl: 'http://127.0.0.1:1234' };
    const { providers, migrated, legacyApiKey } = migrateLmStudioProvider(already, T1);
    expect(migrated).toBe(false);
    expect(providers).toEqual([]);
    expect(legacyApiKey).toBeNull();
  });

  it('não inventa token quando não havia', () => {
    const { legacyApiKey } = migrateLmStudioProvider({ lmStudioUrl: 'http://127.0.0.1:1234' }, T0);
    expect(legacyApiKey).toBeNull();
  });
});

describe('trilha de declarações de zona (§6.4)', () => {
  it('acrescenta à trilha quando a zona muda, sem apagar a anterior', () => {
    const before = [provider()];
    const after = upsertProvider(before, provider({ trustZone: 'external' }), T1);
    expect(after[0]?.declaredZoneHistory).toEqual([
      { zone: 'institutional', at: T0 },
      { zone: 'external', at: T1 },
    ]);
    expect(after[0]?.declaredAt).toBe(T1);
  });

  it('registra também o rebaixamento external → institutional', () => {
    const before = [
      provider({ trustZone: 'external', declaredZoneHistory: [{ zone: 'external', at: T0 }] }),
    ];
    const after = upsertProvider(before, provider({ trustZone: 'institutional' }), T1);
    expect(after[0]?.declaredZoneHistory).toEqual([
      { zone: 'external', at: T0 },
      { zone: 'institutional', at: T1 },
    ]);
  });

  it('não polui a trilha quando só muda o rótulo', () => {
    const before = [provider()];
    const after = upsertProvider(before, provider({ label: 'Outro nome' }), T1);
    expect(after[0]?.declaredZoneHistory).toHaveLength(1);
    expect(after[0]?.declaredAt).toBe(T0);
    expect(after[0]?.label).toBe('Outro nome');
  });

  it('a trilha nunca encolhe, por mais trocas que haja', () => {
    let list = [provider()];
    list = upsertProvider(list, provider({ trustZone: 'external' }), T1);
    list = upsertProvider(list, provider({ trustZone: 'machine' }), T1);
    list = upsertProvider(list, provider({ trustZone: 'institutional' }), T1);
    expect(list[0]?.declaredZoneHistory).toHaveLength(4);
    expect(list[0]?.declaredZoneHistory.map((h) => h.zone)).toEqual([
      'institutional',
      'external',
      'machine',
      'institutional',
    ]);
  });

  it('insere provedor novo sem tocar nos existentes', () => {
    const before = [provider()];
    const after = upsertProvider(before, provider({ id: 'vps', label: 'VPS' }), T1);
    expect(after).toHaveLength(2);
    expect(after[0]).toEqual(before[0]);
  });

  it('remove por id', () => {
    const list = [provider(), provider({ id: 'vps' })];
    expect(removeProvider(list, 'lab').map((p) => p.id)).toEqual(['vps']);
  });
});

describe('geração de id', () => {
  it('produz slug legível a partir do rótulo', () => {
    expect(newProviderId('Servidor Lab')).toMatch(/^servidor-lab-[a-z0-9]{6}$/);
  });

  it('normaliza acentos e pontuação', () => {
    expect(newProviderId('Inferência — Núcleo')).toMatch(/^inferencia-nucleo-[a-z0-9]{6}$/);
  });

  it('não colide para o mesmo rótulo', () => {
    expect(newProviderId('Lab')).not.toBe(newProviderId('Lab'));
  });

  it('sobrevive a rótulo sem nenhum caractere utilizável', () => {
    expect(newProviderId('!!!')).toMatch(/^provedor-[a-z0-9]{6}$/);
  });
});

describe('persistência (§6.6 — o arquivo não guarda segredo)', () => {
  let tmp: string;
  const previous = process.env.PLEIADES_DATA_DIR;

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-f16-'));
    process.env.PLEIADES_DATA_DIR = tmp;
  });

  afterEach(() => {
    if (previous === undefined) delete process.env.PLEIADES_DATA_DIR;
    else process.env.PLEIADES_DATA_DIR = previous;
    fs.rmSync(tmp, { recursive: true, force: true });
  });

  it('grava a lista e apaga os campos singleton do LM Studio', () => {
    const file = path.join(tmp, 'settings.json');
    fs.writeFileSync(
      file,
      JSON.stringify({ lmStudioUrl: 'http://127.0.0.1:1234', lmStudioApiKey: 'antigo' }),
    );
    saveProviders([provider({ trustZone: 'machine', baseUrl: 'http://127.0.0.1:1234' })]);
    const onDisk = JSON.parse(fs.readFileSync(file, 'utf8')) as HarnessSettings;
    expect(onDisk.openAiProviders).toHaveLength(1);
    expect(onDisk.lmStudioUrl).toBeUndefined();
    expect(onDisk.lmStudioApiKey).toBeUndefined();
  });

  it('nenhum token aparece no arquivo, em nenhuma forma (critério de aceite 5)', () => {
    saveProviders([provider()]);
    const raw = fs.readFileSync(path.join(tmp, 'settings.json'), 'utf8');
    expect(raw).not.toMatch(/apiKey/i);
    expect(raw).not.toMatch(/token/i);
    expect(raw).not.toMatch(/secret/i);
  });
});
