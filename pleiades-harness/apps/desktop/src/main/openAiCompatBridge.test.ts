/**
 * Ponte local dos provedores OpenAI-compat (F16 + F6).
 *
 * O ponto da ponte é de segurança: o Pi fala com 127.0.0.1 usando chave fictícia, e quem
 * chama o servidor do usuário é o cliente do app — com o certificado fixado (F16 §6.3) e a
 * chave do cofre (§9.4). Estes testes travam as três propriedades que fazem isso valer:
 * o corpo atravessa cru (senão `tools` se perderiam), provedor não utilizável FALHA em vez
 * de escorregar para outro caminho, e a chave real nunca aparece no que o Pi recebe.
 */
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';

const home = vi.hoisted(() => ({ path: '' }));
vi.mock('node:os', async (importOriginal) => {
  const actual = await importOriginal<typeof import('node:os')>();
  return { ...actual, homedir: () => home.path };
});
vi.mock('electron', () => ({ app: { getPath: () => home.path, isPackaged: false } }));

import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { modelForPi, setOpenAiCompatForwarder, __bridgeUrlForTests, __startBridgeForTests } from './piHarness';

let bridgeUrl = '';

beforeEach(async () => {
  home.path = mkdtempSync(`${tmpdir()}/pleiades-bridge-`);
  bridgeUrl = await __startBridgeForTests();
});

afterEach(() => {
  setOpenAiCompatForwarder(null);
  rmSync(home.path, { recursive: true, force: true });
});

const post = async (path: string, body: unknown): Promise<{ status: number; text: string }> => {
  const res = await fetch(`${bridgeUrl}${path}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', authorization: 'Bearer pleiades-local-bridge' },
    body: JSON.stringify(body),
  });
  return { status: res.status, text: await res.text() };
};

describe('ponte /oc/<provedor>/v1/chat/completions', () => {
  it('encaminha o corpo CRU, preservando o que o Pi mandou (inclusive tools)', async () => {
    let seenProvider = '';
    let seenPayload = '';
    setOpenAiCompatForwarder(async (providerId, payload) => {
      seenProvider = providerId;
      seenPayload = payload;
      return {
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ id: 'x', model: 'llama', choices: [{ message: { content: 'oi' } }] }),
      };
    });

    const tools = [{ type: 'function', function: { name: 'ler_arquivo' } }];
    const { status, text } = await post('/oc/lab-inferencia/v1/chat/completions', {
      model: 'llama',
      messages: [{ role: 'user', content: 'oi' }],
      tools,
    });

    expect(status).toBe(200);
    expect(seenProvider).toBe('lab-inferencia');
    const forwarded = JSON.parse(seenPayload) as { tools?: unknown; messages?: unknown[]; stream?: boolean };
    // `chatStream` descartaria isto; o passthrough existe justamente para não descartar.
    expect(forwarded.tools).toEqual(tools);
    expect(forwarded.messages).toHaveLength(1);
    expect(forwarded.stream).toBe(false);
    expect(JSON.parse(text)).toMatchObject({ model: 'llama' });
  });

  it('descarta stream_options ao virar a chamada para não-streaming', async () => {
    // O vLLM recusa (400) um corpo com `stream_options` e `stream: false` — combinação que a
    // própria ponte criava, porque o Pi manda `include_usage` junto com o pedido de
    // streaming. LM Studio e llama.cpp ignoram o campo, então o defeito só aparecia em vLLM.
    let seenPayload = '';
    setOpenAiCompatForwarder(async (_id, payload) => {
      seenPayload = payload;
      return { status: 200, contentType: 'application/json', body: JSON.stringify({ choices: [] }) };
    });

    await post('/oc/lab/v1/chat/completions', {
      model: 'qwen36',
      messages: [{ role: 'user', content: 'oi' }],
      stream: true,
      stream_options: { include_usage: true },
      temperature: 0.2,
    });

    const forwarded = JSON.parse(seenPayload) as Record<string, unknown>;
    expect(forwarded).not.toHaveProperty('stream_options');
    expect(forwarded.stream).toBe(false);
    // Só o campo contraditório sai; o resto do que o Pi mandou continua atravessando cru.
    expect(forwarded.temperature).toBe(0.2);
    expect(forwarded.model).toBe('qwen36');
  });

  it('erro do servidor com corpo {error:{message}} chega legível ao Pi, não "[object Object]"', async () => {
    setOpenAiCompatForwarder(async () => ({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ error: { message: 'Stream options can only be defined when `stream=True`.', type: 'BadRequestError' } }),
    }));
    const res = await fetch(`${bridgeUrl}/oc/lab/v1/chat/completions`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ model: 'x', messages: [], stream: true }),
    });
    const text = await res.text();
    expect(text).toMatch(/Stream options can only be defined/);
    expect(text).not.toMatch(/object Object/);
  });

  it('provedor não utilizável responde 503 — não escorrega para outro caminho', async () => {
    // Suspenso por troca de certificado, desabilitado ou removido: o registro devolve null.
    setOpenAiCompatForwarder(async () => null);
    const { status, text } = await post('/oc/sumiu/v1/chat/completions', {
      model: 'x',
      messages: [],
    });
    expect(status).toBe(503);
    expect(text).toMatch(/provider_unavailable/);
  });

  it('erro do servidor volta com o status original, sem virar sucesso vazio', async () => {
    setOpenAiCompatForwarder(async () => ({
      status: 401,
      contentType: 'application/json',
      body: JSON.stringify({ error: 'invalid api key' }),
    }));
    const { status } = await post('/oc/lab/v1/chat/completions', { model: 'x', messages: [] });
    expect(status).toBe(401);
  });

  it('quando o Pi pede streaming, devolve SSE e nunca vaza o corpo de erro cru', async () => {
    setOpenAiCompatForwarder(async () => null);
    const res = await fetch(`${bridgeUrl}/oc/sumiu/v1/chat/completions`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ model: 'x', messages: [], stream: true }),
    });
    const text = await res.text();
    expect(res.headers.get('content-type')).toMatch(/text\/event-stream/);
    expect(text).toMatch(/indisponível/);
    expect(text.trimEnd().endsWith('data: [DONE]')).toBe(true);
  });

  it('preserva tool_calls e finish_reason ao reconstruir streaming para o Pi', async () => {
    let seenPayload = '';
    setOpenAiCompatForwarder(async (_providerId, payload) => {
      seenPayload = payload;
      return {
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 'chatcmpl-tool',
          model: 'qwen',
          choices: [{
            finish_reason: 'tool_calls',
            message: {
              role: 'assistant',
              content: 'Vou ler o arquivo.',
              reasoning_content: 'Preciso usar a ferramenta.',
              tool_calls: [{
                id: 'call-1',
                type: 'function',
                function: { name: 'read', arguments: '{"path":"SKILL.md"}' },
              }],
            },
          }],
        }),
      };
    });

    const res = await fetch(`${bridgeUrl}/oc/lab/v1/chat/completions`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        model: 'qwen',
        messages: [{ role: 'user', content: 'Leia a skill.' }],
        tools: [{ type: 'function', function: { name: 'read' } }],
        stream: true,
      }),
    });
    const text = await res.text();
    const chunks = text
      .split('\n')
      .filter((line) => line.startsWith('data: {'))
      .map((line) => JSON.parse(line.slice('data: '.length)) as {
        choices: Array<{ delta: Record<string, unknown>; finish_reason: string | null }>;
      });

    expect(JSON.parse(seenPayload)).toMatchObject({ stream: false });
    expect(chunks[0]?.choices[0]?.delta).toMatchObject({
      role: 'assistant',
      content: 'Vou ler o arquivo.',
      reasoning_content: 'Preciso usar a ferramenta.',
      tool_calls: [{
        index: 0,
        id: 'call-1',
        type: 'function',
        function: { name: 'read', arguments: '{"path":"SKILL.md"}' },
      }],
    });
    expect(chunks[1]?.choices[0]?.finish_reason).toBe('tool_calls');
    expect(text.trimEnd().endsWith('data: [DONE]')).toBe(true);
  });

  it('caminho malformado é 404 (o prefixo não vira coringa)', async () => {
    setOpenAiCompatForwarder(async () => ({ status: 200, contentType: 'application/json', body: '{}' }));
    expect((await post('/oc//v1/chat/completions', {})).status).toBe(404);
    expect((await post('/oc/lab/v1/outra-coisa', {})).status).toBe(404);
  });

  it('sem forwarder registrado responde 503 em vez de 404 silencioso', async () => {
    setOpenAiCompatForwarder(null);
    const { status } = await post('/oc/lab/v1/chat/completions', { model: 'x', messages: [] });
    expect(status).toBe(503);
  });
});

describe('url da ponte', () => {
  it('é loopback — o Pi nunca fala com a rede por este caminho', () => {
    expect(__bridgeUrlForTests()).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
  });
});

describe('modelForPi', () => {
  const session = (over: Record<string, unknown>): Parameters<typeof modelForPi>[0] =>
    ({ session_id: 's', model: '', provider: 'local', ...over }) as Parameters<typeof modelForPi>[0];

  it('nomeia o modelo de servidor OpenAI-compat pelo provedor da ponte', () => {
    // Antes desta correção devolvia null aqui, e `piArgs` omitia `--model`: a conversa de
    // projeto (e, portanto, o lote inteiro de uma rotina) rodava no modelo padrão do Pi.
    expect(modelForPi(session({ provider: 'openai_compatible', model: 'lab-inferencia::llama-3.3-70b' }))).toBe(
      'pleiades-oc-lab-inferencia/llama-3.3-70b',
    );
  });

  it('modelo de provedor sem namespace não vira palpite — segue null', () => {
    expect(modelForPi(session({ provider: 'openai_compatible', model: 'llama-3.3-70b' }))).toBeNull();
  });

  it('não mexe nas rotas que já funcionavam', () => {
    expect(modelForPi(session({ provider: 'local', model: 'qwen2.5:14b' }))).toBe('ollama/qwen2.5:14b');
    expect(modelForPi(session({ provider: 'pleiades_server', model: 'm' }))).toBe('pleiades-server/m');
    expect(modelForPi(session({ provider: 'pi_authenticated_provider', model: 'openai-codex/gpt-5.4' }))).toBe(
      'openai-codex/gpt-5.4',
    );
  });
});
