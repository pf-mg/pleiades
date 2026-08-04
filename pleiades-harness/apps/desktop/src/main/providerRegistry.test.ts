/**
 * F16 Fase 3 — a promessa central do §7: um provedor doente não contamina os demais.
 *
 * O cenário que mais importa é o que a intranet produz de verdade: um servidor que aceita a
 * conexão e nunca responde, ou um IP que não responde ao connect. Sem contenção, ele
 * atrasaria (ou travaria) o inventário inteiro, e a lista de modelos do usuário ficaria
 * refém do servidor mais lento da rede.
 *
 * O cofre de segredos é substituído por um duplo: aqui se testa a lógica do registro, e o
 * cofre real depende do `safeStorage` do Electron, indisponível fora do app.
 */
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import type { AddressInfo } from 'node:net';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const secrets = new Map<string, string>();
vi.mock('./providerSecrets', () => ({
  getProviderSecret: (id: string) => secrets.get(id) ?? null,
  setProviderSecret: (id: string, key: string | null) => {
    if (key) secrets.set(id, key);
    else secrets.delete(id);
  },
  providerSecretConfigured: (id: string) => secrets.has(id),
  deleteProviderSecret: (id: string) => void secrets.delete(id),
  encryptionAvailable: () => true,
}));

const { ProviderRegistry } = await import('./providerRegistry');
const { saveProviders } = await import('@pleiades/project-store/settings');
const { CertificatePinMismatchError } = await import('@pleiades/core/openai-compat');
type Config = Parameters<InstanceType<typeof ProviderRegistry>['save']>[0];

/** Servidor saudável, com dois modelos. */
let healthy: http.Server;
let healthyUrl: string;
/** Servidor que aceita a conexão e nunca responde — a falha típica de intranet. */
let blackhole: http.Server;
let blackholeUrl: string;

beforeAll(async () => {
  healthy = http.createServer((req, res) => {
    if (req.url === '/v1/models') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ data: [{ id: 'llama-3.1-8b' }, { id: 'qwen2.5:14b' }] }));
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise<void>((r) => healthy.listen(0, '127.0.0.1', r));
  healthyUrl = `http://127.0.0.1:${(healthy.address() as AddressInfo).port}`;

  blackhole = http.createServer(() => {
    /* aceita e nunca responde, de propósito */
  });
  await new Promise<void>((r) => blackhole.listen(0, '127.0.0.1', r));
  blackholeUrl = `http://127.0.0.1:${(blackhole.address() as AddressInfo).port}`;
});

afterAll(async () => {
  await new Promise<void>((r) => healthy.close(() => r()));
  await new Promise<void>((r) => blackhole.closeAllConnections?.() ?? r());
  await new Promise<void>((r) => blackhole.close(() => r()));
});

let tmp: string;
const previousDataDir = process.env.PLEIADES_DATA_DIR;

beforeEach(() => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-f16-reg-'));
  process.env.PLEIADES_DATA_DIR = tmp;
  secrets.clear();
});

afterEach(() => {
  if (previousDataDir === undefined) delete process.env.PLEIADES_DATA_DIR;
  else process.env.PLEIADES_DATA_DIR = previousDataDir;
  fs.rmSync(tmp, { recursive: true, force: true });
});

function config(over: Partial<Config> = {}): Config {
  return {
    id: 'p',
    label: 'Provedor',
    baseUrl: healthyUrl,
    trustZone: 'machine',
    enabled: true,
    runtime: 'vllm',
    tlsCertPem: null,
    tlsFingerprint: null,
    suspendedReason: null,
    declaredAt: '2026-08-04T10:00:00.000Z',
    declaredZoneHistory: [{ zone: 'machine', at: '2026-08-04T10:00:00.000Z' }],
    ...over,
  } as Config;
}

/** Registro já povoado, sem passar pela migração. */
function registryWith(configs: Config[]): InstanceType<typeof ProviderRegistry> {
  saveProviders(configs as never);
  const reg = new ProviderRegistry(() => {});
  reg.init();
  return reg;
}

describe('§7 — falha isolada no inventário', () => {
  it('um provedor pendurado não impede os modelos do saudável', async () => {
    const reg = registryWith([
      config({ id: 'ok', label: 'Saudável', baseUrl: healthyUrl }),
      config({ id: 'travado', label: 'Pendurado', baseUrl: blackholeUrl }),
    ]);
    const models = await reg.listModels();
    expect(models.map((m) => m.model_id)).toEqual(['ok::llama-3.1-8b', 'ok::qwen2.5:14b']);
  }, 20_000);

  it('o provedor pendurado não atrasa o inventário além do prazo do cliente', async () => {
    const reg = registryWith([
      config({ id: 'ok', baseUrl: healthyUrl }),
      config({ id: 'travado', baseUrl: blackholeUrl }),
    ]);
    const t0 = Date.now();
    await reg.listModels();
    // Orçamento interno de 6 s por provedor. Sem contenção isto levaria o timeout do SO
    // (~75 s); com prazo por REQUISIÇÃO em vez de por provedor, levaria 12 s (duas tentativas).
    expect(Date.now() - t0).toBeLessThan(8_000);
  }, 20_000);

  it('provedor inalcançável não contribui modelo nenhum', async () => {
    const reg = registryWith([config({ id: 'morto', baseUrl: 'http://127.0.0.1:9' })]);
    expect(await reg.listModels()).toEqual([]);
  });
});

describe('§7 — só contribui quem está saudável', () => {
  it('provedor desabilitado não aparece no inventário', async () => {
    const reg = registryWith([config({ id: 'ok', baseUrl: healthyUrl, enabled: false })]);
    expect(await reg.listModels()).toEqual([]);
  });

  it('provedor suspenso não aparece, mesmo estando no ar', async () => {
    const reg = registryWith([
      config({ id: 'ok', baseUrl: healthyUrl, suspendedReason: 'certificado trocado' }),
    ]);
    expect(await reg.listModels()).toEqual([]);
  });

  it('mas ambos continuam visíveis no status, com o motivo', async () => {
    const reg = registryWith([
      config({ id: 'off', label: 'Desligado', baseUrl: healthyUrl, enabled: false }),
      config({ id: 'susp', label: 'Suspenso', baseUrl: healthyUrl, suspendedReason: 'cert trocado' }),
    ]);
    const statuses = await reg.statuses();
    expect(statuses.map((s) => [s.provider_id, s.state])).toEqual([
      ['off', 'unconfigured'],
      ['susp', 'blocked'],
    ]);
    expect(statuses[1]?.detail).toBe('cert trocado');
    expect(statuses.every((s) => s.model_count === 0)).toBe(true);
  });

  it('config com zona incoerente vira degradado em vez de derrubar o registro', async () => {
    // `machine` fora do loopback: o cliente recusa, e o registro precisa sobreviver.
    const reg = registryWith([
      config({ id: 'ruim', baseUrl: 'http://192.0.2.10:8000', trustZone: 'machine' }),
    ]);
    expect(await reg.listModels()).toEqual([]);
    const [status] = await reg.statuses();
    expect(status?.state).toBe('degraded');
    expect(status?.zone_valid).toBe(false);
  });
});

describe('resolução de modelo para cliente (§5.4)', () => {
  it('acha o cliente do provedor dono do id namespaced', () => {
    const reg = registryWith([config({ id: 'lab', baseUrl: healthyUrl })]);
    expect(reg.clientForModel('lab::llama-3.1-8b')?.id).toBe('lab');
    expect(reg.remoteModelId('lab::llama-3.1-8b')).toBe('llama-3.1-8b');
  });

  it('não reivindica id sem namespace (é do Ollama)', () => {
    const reg = registryWith([config({ id: 'lab', baseUrl: healthyUrl })]);
    expect(reg.clientForModel('qwen2.5:14b')).toBeNull();
  });

  it('não entrega cliente de provedor suspenso — nem para chat já em curso', () => {
    const reg = registryWith([
      config({ id: 'lab', baseUrl: healthyUrl, suspendedReason: 'cert trocado' }),
    ]);
    expect(reg.clientForModel('lab::llama-3.1-8b')).toBeNull();
  });

  it('dois provedores com o mesmo modelo resolvem cada um para o seu (critério 4)', () => {
    const reg = registryWith([
      config({ id: 'lab', label: 'Lab', baseUrl: healthyUrl }),
      config({ id: 'vps', label: 'VPS', baseUrl: healthyUrl }),
    ]);
    expect(reg.clientForModel('lab::llama-3.1-8b')?.label).toBe('Lab');
    expect(reg.clientForModel('vps::llama-3.1-8b')?.label).toBe('VPS');
  });
});

describe('suspensão e reativação (§6.3)', () => {
  it('suspender persiste o motivo e tira o provedor de circulação', async () => {
    const reg = registryWith([config({ id: 'lab', baseUrl: healthyUrl })]);
    expect(await reg.listModels()).toHaveLength(2);
    reg.suspend('lab', 'certificado do servidor mudou');
    expect(await reg.listModels()).toEqual([]);
    expect(reg.find('lab')?.suspendedReason).toBe('certificado do servidor mudou');
  });

  it('reativar exige passar pelo registro e volta a servir modelos', async () => {
    const reg = registryWith([
      config({ id: 'lab', baseUrl: healthyUrl, suspendedReason: 'cert trocado' }),
    ]);
    reg.resume('lab');
    expect(reg.find('lab')?.suspendedReason).toBeNull();
    expect(await reg.listModels()).toHaveLength(2);
  });
});

describe('migração no init (§5.2)', () => {
  it('cria o provedor do LM Studio e move o token legado para o cofre', () => {
    fs.writeFileSync(
      path.join(tmp, 'settings.json'),
      JSON.stringify({ lmStudioUrl: 'http://127.0.0.1:1234', lmStudioApiKey: 'token-legado' }),
    );
    const reg = new ProviderRegistry(() => {});
    reg.init();
    const list = reg.list();
    expect(list).toHaveLength(1);
    expect(list[0]).toMatchObject({ id: 'lmstudio-migrado', trustZone: 'machine' });
    expect(secrets.get('lmstudio-migrado')).toBe('token-legado');
    // E o campo legado sai do arquivo (critério de aceite 5).
    const raw = fs.readFileSync(path.join(tmp, 'settings.json'), 'utf8');
    expect(raw).not.toContain('token-legado');
  });
});

describe('§6.4 — a declaração de zona é atestação auditável', () => {
  /** Registro que captura a trilha em vez de escrevê-la. */
  function auditing(configs: Config[]): {
    reg: InstanceType<typeof ProviderRegistry>;
    trail: { kind: string; message: string; level: string }[];
  } {
    saveProviders(configs as never);
    const trail: { kind: string; message: string; level: string }[] = [];
    const reg = new ProviderRegistry((kind, message, level) => trail.push({ kind, message, level }));
    reg.init();
    return { reg, trail };
  }

  it('registra a criação com a custódia declarada', () => {
    const { reg, trail } = auditing([]);
    reg.save(config({ id: 'lab', label: 'Lab', trustZone: 'institutional' }), null);
    expect(trail.at(-1)).toMatchObject({ kind: 'provider.create', level: 'notice' });
    expect(trail.at(-1)?.message).toContain('custódia declarada: institutional');
  });

  it('marca AMPLIAÇÃO de custódia como warning — é o movimento que expõe conteúdo', () => {
    const { reg, trail } = auditing([config({ id: 'lab', trustZone: 'institutional' })]);
    reg.save(config({ id: 'lab', trustZone: 'external' }), null);
    expect(trail.at(-1)).toMatchObject({ kind: 'provider.declare', level: 'warning' });
    expect(trail.at(-1)?.message).toContain('AMPLIADA');
  });

  it('rebaixar custódia é registrado, mas sem alarme', () => {
    const { reg, trail } = auditing([config({ id: 'lab', trustZone: 'external', declaredZoneHistory: [{ zone: 'external', at: '2026-08-01T00:00:00.000Z' }] })]);
    reg.save(config({ id: 'lab', trustZone: 'institutional' }), null);
    expect(trail.at(-1)).toMatchObject({ kind: 'provider.declare', level: 'notice' });
    expect(trail.at(-1)?.message).toContain('external → institutional');
    expect(trail.at(-1)?.message).not.toContain('AMPLIADA');
  });

  it('editar sem mexer na zona não vira evento de declaração', () => {
    const { reg, trail } = auditing([config({ id: 'lab', label: 'Antigo' })]);
    reg.save(config({ id: 'lab', label: 'Novo nome' }), null);
    expect(trail.at(-1)?.kind).toBe('provider.update');
  });

  it('fixar certificado gera evento próprio com o fingerprint', () => {
    const { reg, trail } = auditing([config({ id: 'lab' })]);
    reg.save(config({ id: 'lab', tlsFingerprint: 'AA:BB:CC', tlsCertPem: 'pem' }), null);
    const pin = trail.find((e) => e.kind === 'provider.pin');
    expect(pin?.message).toContain('AA:BB:CC');
  });

  it('suspensão e reativação entram na trilha com severidade distinta', () => {
    const { reg, trail } = auditing([config({ id: 'lab', label: 'Lab' })]);
    reg.suspend('lab', 'certificado do servidor mudou');
    expect(trail.at(-1)).toMatchObject({ kind: 'provider.suspend', level: 'warning' });
    reg.resume('lab', 'pem', 'DD:EE:FF');
    expect(trail.at(-1)).toMatchObject({ kind: 'provider.resume', level: 'notice' });
    expect(trail.at(-1)?.message).toContain('DD:EE:FF');
  });

  it('a migração do LM Studio também é registrada', () => {
    fs.writeFileSync(
      path.join(tmp, 'settings.json'),
      JSON.stringify({ lmStudioUrl: 'http://127.0.0.1:1234' }),
    );
    const trail: { kind: string }[] = [];
    new ProviderRegistry((kind) => trail.push({ kind })).init();
    expect(trail.map((e) => e.kind)).toContain('provider.migrate');
  });
});

describe('§6.3 — falha de certificado fora do inventário', () => {
  it('erro de pinagem num turno de chat suspende o provedor na hora', async () => {
    const reg = registryWith([config({ id: 'lab', label: 'Lab', baseUrl: healthyUrl })]);
    expect(await reg.listModels()).toHaveLength(2);
    reg.reportModelFailure(
      'lab::llama-3.1-8b',
      new CertificatePinMismatchError('AA:BB', 'CC:DD'),
    );
    expect(reg.find('lab')?.suspendedReason).toContain('não confere');
    expect(await reg.listModels()).toEqual([]);
  });

  it('erro comum de rede NÃO suspende — só troca de certificado suspende', async () => {
    const reg = registryWith([config({ id: 'lab', baseUrl: healthyUrl })]);
    reg.reportModelFailure('lab::llama-3.1-8b', new Error('timeout após 6000ms'));
    expect(reg.find('lab')?.suspendedReason).toBeFalsy();
    expect(await reg.listModels()).toHaveLength(2);
  });

  it('ignora falha de modelo que não é de provedor configurado', () => {
    const reg = registryWith([config({ id: 'lab', baseUrl: healthyUrl })]);
    expect(() =>
      reg.reportModelFailure('qwen2.5:14b', new CertificatePinMismatchError('AA', 'BB')),
    ).not.toThrow();
    expect(reg.find('lab')?.suspendedReason).toBeFalsy();
  });
});
