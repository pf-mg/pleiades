/**
 * F16/fase 4 — a cor vem da CUSTÓDIA, não da rota.
 *
 * Estes testes existem porque a diferença entre as duas regras só aparece numa combinação
 * que os dados de exemplo do app não contêm: um servidor `openai_compat` cuja zona
 * declarada é `external`. Nas outras três rotas, colorir por rota dava a resposta certa por
 * coincidência — o que faz o defeito ser invisível em qualquer inspeção visual casual.
 */
import { describe, expect, it } from 'vitest';
import type { ModelEndpoint, Session } from '@pleiades/contracts';
import { zoneClass, zoneOfSession } from './util';

function endpoint(over: Partial<ModelEndpoint>): ModelEndpoint {
  return {
    model_id: 'm1',
    display_name: 'M1',
    provider: 'openai_compatible',
    runtime: 'vllm',
    inference_path: 'openai_compat',
    available: true,
    approved_centrally: false,
    blocked_reason: null,
    supports_streaming: true,
    ...over,
  } as ModelEndpoint;
}

function session(over: Partial<Session>): Session {
  return { inference_path: 'local_only', model: 'm1', ...over } as Session;
}

describe('zoneClass', () => {
  it('mapeia cada custódia para o seu portador de cor', () => {
    expect(zoneClass('machine')).toBe('zone-machine');
    expect(zoneClass('institutional')).toBe('zone-institutional');
    expect(zoneClass('external')).toBe('zone-external');
  });

  it('não chuta cor quando a custódia é desconhecida', () => {
    // Um servidor sem zona declarada é justamente o caso em que afirmar uma cor seria
    // afirmar algo que ninguém declarou. Cinza é a resposta honesta.
    expect(zoneClass(null)).toBe('zone-unknown');
    expect(zoneClass(undefined)).toBe('zone-unknown');
  });
});

describe('zoneOfSession', () => {
  it('deriva a custódia da rota quando a rota já a determina', () => {
    expect(zoneOfSession(session({ inference_path: 'local_only' }), [])).toBe('machine');
    expect(zoneOfSession(session({ inference_path: 'pleiades_server' }), [])).toBe('institutional');
    expect(zoneOfSession(session({ inference_path: 'pi_provider' }), [])).toBe('external');
  });

  it('lê a zona declarada do endpoint quando a rota não a determina', () => {
    const interno = endpoint({ model_id: 'lab', trust_zone: 'institutional' });
    const externo = endpoint({ model_id: 'saas', trust_zone: 'external' });
    const s = session({ inference_path: 'openai_compat', model: 'saas' });

    // O ponto inteiro da mudança: a MESMA rota, dois servidores, duas custódias — e agora
    // duas cores. A regra antiga pintava ambos de institucional.
    expect(zoneOfSession(s, [interno, externo])).toBe('external');
    expect(zoneClass(zoneOfSession(s, [interno, externo]))).toBe('zone-external');
    expect(zoneOfSession(session({ inference_path: 'openai_compat', model: 'lab' }), [interno, externo])).toBe(
      'institutional',
    );
  });

  it('fica em desconhecido quando o endpoint não está na lista', () => {
    // Modelo removido da whitelist, ou lista ainda carregando: fail-closed visual.
    expect(zoneOfSession(session({ inference_path: 'openai_compat', model: 'sumiu' }), [])).toBeNull();
  });
});
