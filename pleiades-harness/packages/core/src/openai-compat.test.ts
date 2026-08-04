/**
 * F16 Fase 2 — cliente OpenAI-compat.
 *
 * Cobre as duas coisas que precisam ser inegociáveis: a checagem que sustenta a zona
 * `machine` (a única verificada, e portanto a que protege `local_strict`) e o namespace de
 * `model_id`, cuja ausência roteava um modelo para o servidor errado — possivelmente um de
 * zona mais permissiva (§5.4).
 *
 * O caminho HTTP é exercitado contra um servidor real em loopback, não contra mock, para que
 * o parsing de SSE e o cabeçalho de autorização sejam de fato verificados.
 */
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import {
  OpenAiCompatClient,
  isLoopbackUrl,
  namespacedModelId,
  parseModelId,
  pathForProvider,
  validateZoneDeclaration,
} from './openai-compat.js';

describe('zona machine — a checagem que protege local_strict', () => {
  it('reconhece as formas de loopback', () => {
    expect(isLoopbackUrl('http://127.0.0.1:1234')).toBe(true);
    expect(isLoopbackUrl('http://localhost:8000')).toBe(true);
    expect(isLoopbackUrl('http://[::1]:1234')).toBe(true);
    expect(isLoopbackUrl('https://LOCALHOST:443')).toBe(true);
  });

  it('não confunde IP privado com loopback', () => {
    // O ponto do §2.1: rede privada NÃO é a mesma máquina.
    expect(isLoopbackUrl('http://192.0.2.10:8000')).toBe(false);
    expect(isLoopbackUrl('http://192.168.1.10:1234')).toBe(false);
    expect(isLoopbackUrl('http://172.16.0.5:8000')).toBe(false);
  });

  it('não se deixa enganar por host que apenas contém "localhost"', () => {
    expect(isLoopbackUrl('http://localhost.evil.com:80')).toBe(false);
    expect(isLoopbackUrl('http://notlocalhost:80')).toBe(false);
  });

  it('recusa a declaração machine fora do loopback', () => {
    expect(validateZoneDeclaration('http://192.0.2.10:8000', 'machine')).toMatch(/loopback/i);
    expect(validateZoneDeclaration('https://vps.exemplo.com', 'machine')).toMatch(/loopback/i);
  });

  it('aceita machine em loopback', () => {
    expect(validateZoneDeclaration('http://127.0.0.1:1234', 'machine')).toBeNull();
  });

  it('nunca contesta institutional/external — custódia não é inferível da rede (§2.1)', () => {
    // Uma VPS sob controle do usuário tem IP público e é declarada institutional; um PC na
    // rede segmentada tem IP privado e é declarado institutional. Ambos são válidos.
    expect(validateZoneDeclaration('https://vps.exemplo.com', 'institutional')).toBeNull();
    expect(validateZoneDeclaration('http://192.0.2.10:8000', 'institutional')).toBeNull();
    expect(validateZoneDeclaration('http://127.0.0.1:1234', 'external')).toBeNull();
  });

  it('o construtor recusa cliente com zona inválida (defesa em profundidade)', () => {
    expect(
      () =>
        new OpenAiCompatClient({
          id: 'p1',
          label: 'Servidor remoto',
          baseUrl: 'http://192.0.2.10:8000',
          trustZone: 'machine',
        }),
    ).toThrow(/loopback/i);
  });
});

describe('rota de mecanismo (§5.3)', () => {
  it('mantém loopback em local_only e manda remoto para openai_compat', () => {
    expect(pathForProvider('http://127.0.0.1:1234')).toBe('local_only');
    expect(pathForProvider('http://192.0.2.10:8000')).toBe('openai_compat');
  });
});

describe('namespace de model_id (§5.4)', () => {
  it('faz round-trip', () => {
    const id = namespacedModelId('lab-a1b2c3', 'llama-3.1-8b');
    expect(id).toBe('lab-a1b2c3::llama-3.1-8b');
    expect(parseModelId(id)).toEqual({ providerId: 'lab-a1b2c3', remoteId: 'llama-3.1-8b' });
  });

  it('distingue o mesmo modelo em dois servidores', () => {
    const a = namespacedModelId('lab', 'llama-3.1-8b');
    const b = namespacedModelId('vps', 'llama-3.1-8b');
    expect(a).not.toBe(b);
    expect(parseModelId(a).providerId).toBe('lab');
    expect(parseModelId(b).providerId).toBe('vps');
  });

  it('trata id pré-F16 (sem separador) como sem provedor', () => {
    expect(parseModelId('qwen2.5:14b')).toEqual({ providerId: null, remoteId: 'qwen2.5:14b' });
  });

  it('preserva dois-pontos simples do nome do modelo', () => {
    // `qwen2.5:14b` usa `:` — o separador é `::`, então não pode haver ambiguidade.
    const id = namespacedModelId('lab', 'qwen2.5:14b');
    expect(parseModelId(id)).toEqual({ providerId: 'lab', remoteId: 'qwen2.5:14b' });
  });
});

/* ── caminho HTTP contra um servidor real em loopback ─────────────────────── */

let server: http.Server;
let baseUrl: string;
const seen: { authorization?: string; url?: string; body?: string } = {};

beforeAll(async () => {
  server = http.createServer((req, res) => {
    seen.authorization = req.headers.authorization;
    seen.url = req.url;
    if (req.url === '/api/v0/models') {
      res.writeHead(404).end('sem REST nativa');
      return;
    }
    if (req.url === '/v1/models') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ data: [{ id: 'llama-3.1-8b' }, { id: 'qwen2.5:14b' }] }));
      return;
    }
    if (req.url === '/v1/chat/completions') {
      let body = '';
      req.on('data', (c) => (body += c));
      req.on('end', () => {
        seen.body = body;
        res.writeHead(200, { 'Content-Type': 'text/event-stream' });
        res.write('data: {"choices":[{"delta":{"content":"Olá"}}]}\n');
        res.write('data: {"choices":[{"delta":{"content":", mundo"}}]}\n');
        res.write('data: [DONE]\n');
        res.end();
      });
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

afterAll(async () => {
  await new Promise<void>((resolve) => server.close(() => resolve()));
});

describe('inventário e chat contra servidor real', () => {
  const client = (): OpenAiCompatClient =>
    new OpenAiCompatClient({
      id: 'lab',
      label: 'Servidor Lab',
      baseUrl,
      trustZone: 'machine',
      apiKey: 'segredo-123',
      runtime: 'vllm',
    });

  it('cai de /api/v0/models para /v1/models e namespaceia os ids', async () => {
    const models = await client().listModels();
    expect(models.map((m) => m.model_id)).toEqual(['lab::llama-3.1-8b', 'lab::qwen2.5:14b']);
  });

  it('marca os endpoints com a custódia declarada e o provedor de origem', async () => {
    const [first] = await client().listModels();
    expect(first?.trust_zone).toBe('machine');
    expect(first?.provider_id).toBe('lab');
    expect(first?.inference_path).toBe('local_only'); // loopback (§5.3)
    expect(first?.provider).toBe('local');
    expect(first?.display_name).toBe('llama-3.1-8b · Servidor Lab');
  });

  it('envia o token como Bearer', async () => {
    await client().listModels();
    expect(seen.authorization).toBe('Bearer segredo-123');
  });

  it('omite o header quando não há token', async () => {
    const anon = new OpenAiCompatClient({ id: 'lab', label: 'L', baseUrl, trustZone: 'machine' });
    await anon.listModels();
    expect(seen.authorization).toBeUndefined();
  });

  it('faz streaming de SSE acumulando os deltas', async () => {
    const chunks: string[] = [];
    const full = await client().chatStream(
      'llama-3.1-8b',
      [{ role: 'user', content: 'oi' }],
      (d) => chunks.push(d),
    );
    expect(chunks).toEqual(['Olá', ', mundo']);
    expect(full).toBe('Olá, mundo');
  });

  it('manda ao servidor o id REMOTO, não o namespaced', async () => {
    await client().chatStream('llama-3.1-8b', [{ role: 'user', content: 'oi' }], () => {});
    expect(JSON.parse(seen.body ?? '{}').model).toBe('llama-3.1-8b');
  });

  it('reporta a posture de segurança de um provedor saudável', async () => {
    const sec = await client().validateSecurity();
    expect(sec.zone_valid).toBe(true);
    expect(sec.is_loopback).toBe(true);
    expect(sec.models_endpoint_valid).toBe(true);
    expect(sec.safe_to_use).toBe(true);
    expect(sec.warnings).toEqual([]);
  });

  it('avisa quando um destino remoto trafega sem TLS (corroboração, §6.5)', async () => {
    const remote = new OpenAiCompatClient({
      id: 'vps',
      label: 'VPS',
      baseUrl: 'http://203.0.113.9:8000',
      trustZone: 'external',
    });
    const sec = await remote.validateSecurity(300);
    expect(sec.warnings).toContain('remote_without_tls');
    expect(sec.safe_to_use).toBe(false); // não respondeu — não contribui modelos (§7)
  });
});
