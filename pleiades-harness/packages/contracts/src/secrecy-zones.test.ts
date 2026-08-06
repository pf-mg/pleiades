/**
 * F16 Fase 1 — o teste que autoriza o resto da feature.
 *
 * A F16 troca o eixo da governança de sigilo: a tabela deixa de ser indexada por ROTA
 * (`SECRECY_ALLOWED_PATHS`, mecanismo) e passa a ser indexada por CUSTÓDIA
 * (`SECRECY_ALLOWED_ZONES`). O desenho só se sustenta se essa troca for PRESERVADORA DE
 * COMPORTAMENTO para tudo que já existia — caso contrário estaríamos reclassificando em
 * silêncio o sigilo de projetos e personas já em uso.
 *
 * Este arquivo trava exatamente isso: a tabela antiga está reproduzida literalmente abaixo,
 * e os testes exigem que a implementação nova produza resultado IDÊNTICO para toda
 * combinação de perfis sobre as quatro rotas pré-F16.
 */
import { describe, expect, it } from 'vitest';
import {
  InferenceMode,
  InferencePath,
  SecrecyProfile,
  SECRECY_ALLOWED_ZONES,
  TrustZone,
  describeHost,
  zoneCorroborationWarning,
  effectiveAllowedPaths,
  effectiveAllowedZones,
  isEndpointAllowed,
  normalizeInferenceMode,
  normalizeInferencePath,
  zoneOf,
  zoneOfPath,
} from './index.js';

/**
 * A rota `openshift_ai` foi REMOVIDA do produto depois da F16 — o suporte a servidores
 * OpenAI-compat com custódia declarada cobre o caso institucional sem uma rota fixa dedicada.
 * A tabela histórica abaixo continua reproduzida verbatim (é o registro do comportamento que
 * se quis preservar), mas o UNIVERSO comparado só contém as rotas que ainda existem: uma rota
 * inexistente não tem comportamento a preservar. As linhas da tabela não mudaram, então a
 * equivalência que os testes travam segue sendo a mesma propriedade.
 */
type PreF16Path = InferencePath | 'openshift_ai';

/** A tabela EXATA de antes da F16 (git: packages/contracts/src/index.ts:1129). Não editar. */
const SECRECY_ALLOWED_PATHS_PRE_F16: Record<SecrecyProfile, readonly PreF16Path[]> = {
  local_strict: ['local_only'],
  institutional_internal: ['local_only', 'pleiades_server', 'openshift_ai'],
  pi_subscriptions_allowed: ['local_only', 'pleiades_server', 'openshift_ai', 'pi_provider'],
  mixed_controlled: ['local_only', 'pleiades_server', 'openshift_ai', 'pi_provider'],
};

/** A implementação EXATA de antes da F16, para comparação lado a lado. */
function effectiveAllowedPathsPreF16(
  profiles: (SecrecyProfile | null | undefined)[],
  universe: readonly InferencePath[],
): InferencePath[] {
  let allowed: readonly InferencePath[] = universe;
  for (const profile of profiles) {
    if (!profile) continue;
    const set = new Set<PreF16Path>(SECRECY_ALLOWED_PATHS_PRE_F16[profile]);
    allowed = allowed.filter((p) => set.has(p));
  }
  return [...allowed];
}

/** Rotas pré-F16 que sobreviveram à remoção do OpenShift AI. */
const PRE_F16_PATHS = ['local_only', 'pleiades_server', 'pi_provider'] as const;
const PROFILES = SecrecyProfile.options;

describe('F16 — equivalência com a governança pré-F16', () => {
  it('produz o mesmo conjunto de rotas para cada perfil isolado', () => {
    for (const profile of PROFILES) {
      expect(effectiveAllowedPaths([profile]), `perfil ${profile}`).toEqual(
        effectiveAllowedPathsPreF16([profile], PRE_F16_PATHS),
      );
    }
  });

  it('produz o mesmo conjunto para toda interseção de dois perfis (persona ∩ projeto)', () => {
    for (const a of PROFILES) {
      for (const b of PROFILES) {
        expect(effectiveAllowedPaths([a, b]), `${a} ∩ ${b}`).toEqual(
          effectiveAllowedPathsPreF16([a, b], PRE_F16_PATHS),
        );
      }
    }
  });

  it('produz o mesmo conjunto para toda interseção de três perfis (persona ∩ projeto ∩ central)', () => {
    for (const a of PROFILES) {
      for (const b of PROFILES) {
        for (const c of PROFILES) {
          expect(effectiveAllowedPaths([a, b, c]), `${a} ∩ ${b} ∩ ${c}`).toEqual(
            effectiveAllowedPathsPreF16([a, b, c], PRE_F16_PATHS),
          );
        }
      }
    }
  });

  it('ignora perfis nulos/indefinidos como antes', () => {
    for (const profile of PROFILES) {
      expect(effectiveAllowedPaths([null, profile, undefined])).toEqual(
        effectiveAllowedPathsPreF16([null, profile, undefined], PRE_F16_PATHS),
      );
    }
    expect(effectiveAllowedPaths([null, undefined])).toEqual([...PRE_F16_PATHS]);
  });

  it('mantém a decisão por endpoint idêntica à decisão por rota, nas rotas pré-F16', () => {
    for (const a of PROFILES) {
      for (const b of PROFILES) {
        const byPath = new Set(effectiveAllowedPathsPreF16([a, b], PRE_F16_PATHS));
        for (const path of PRE_F16_PATHS) {
          expect(isEndpointAllowed({ inference_path: path }, [a, b]), `${path} sob ${a} ∩ ${b}`).toBe(
            byPath.has(path),
          );
        }
      }
    }
  });
});

describe('F16 — mapa de custódia', () => {
  it('dá zona constante às rotas de mecanismo fixo', () => {
    expect(zoneOfPath('local_only')).toBe('machine');
    expect(zoneOfPath('pleiades_server')).toBe('institutional');
    expect(zoneOfPath('pi_provider')).toBe('external');
  });

  it('não dá zona constante a openai_compat — ela é declarada por provedor', () => {
    expect(zoneOfPath('openai_compat')).toBeNull();
  });

  it('prefere a zona declarada do endpoint quando ela existe', () => {
    expect(zoneOf({ inference_path: 'openai_compat', trust_zone: 'institutional' })).toBe(
      'institutional',
    );
    expect(zoneOf({ inference_path: 'openai_compat', trust_zone: 'external' })).toBe('external');
  });

  it('cobre todas as rotas do enum (nenhuma rota nova fica sem custódia)', () => {
    for (const path of InferencePath.options) {
      expect(() => zoneOfPath(path)).not.toThrow();
    }
  });

  it('cobre todos os perfis do enum na tabela de zonas', () => {
    for (const profile of SecrecyProfile.options) {
      expect(SECRECY_ALLOWED_ZONES[profile], `perfil ${profile}`).toBeDefined();
    }
  });
});

describe('F16 — invariantes de governança (§6.2)', () => {
  it('local_strict só admite a zona machine, qualquer que seja o mecanismo', () => {
    expect(effectiveAllowedZones(['local_strict'])).toEqual(['machine']);
    for (const zone of TrustZone.options) {
      expect(
        isEndpointAllowed({ inference_path: 'openai_compat', trust_zone: zone }, ['local_strict']),
        `zona ${zone} sob local_strict`,
      ).toBe(zone === 'machine');
    }
  });

  it('institutional_internal admite institutional mas nunca external', () => {
    expect(
      isEndpointAllowed({ inference_path: 'openai_compat', trust_zone: 'institutional' }, [
        'institutional_internal',
      ]),
    ).toBe(true);
    expect(
      isEndpointAllowed({ inference_path: 'openai_compat', trust_zone: 'external' }, [
        'institutional_internal',
      ]),
    ).toBe(false);
  });

  it('é fail-closed: openai_compat sem zona declarada é bloqueado em todo perfil', () => {
    for (const profile of PROFILES) {
      expect(
        isEndpointAllowed({ inference_path: 'openai_compat' }, [profile]),
        `perfil ${profile}`,
      ).toBe(false);
    }
    // inclusive sem nenhum perfil restringindo
    expect(isEndpointAllowed({ inference_path: 'openai_compat' }, [])).toBe(false);
  });

  it('effectiveAllowedPaths nunca devolve openai_compat (zona varia por provedor)', () => {
    for (const profile of PROFILES) {
      expect(effectiveAllowedPaths([profile])).not.toContain('openai_compat');
    }
    expect(effectiveAllowedPaths([])).not.toContain('openai_compat');
  });

  it('a interseção só restringe — nunca amplia (F1 §7)', () => {
    for (const a of PROFILES) {
      for (const b of PROFILES) {
        const inter = new Set(effectiveAllowedZones([a, b]));
        for (const zone of inter) {
          expect(SECRECY_ALLOWED_ZONES[a], `${zone} veio de ${a}`).toContain(zone);
          expect(SECRECY_ALLOWED_ZONES[b], `${zone} veio de ${b}`).toContain(zone);
        }
      }
    }
  });
});

describe('remoção do OpenShift AI — leitura de dado persistido', () => {
  it('mapeia a rota legada para a rota institucional que restou', () => {
    expect(normalizeInferencePath('openshift_ai')).toBe('pleiades_server');
  });

  it('mapeia o modo legado para institutional_allowed', () => {
    expect(normalizeInferenceMode('openshift_ai_allowed')).toBe('institutional_allowed');
  });

  it('preserva a CUSTÓDIA na reescrita da rota legada — institutional continua institutional', () => {
    expect(zoneOfPath(normalizeInferencePath('openshift_ai'))).toBe('institutional');
  });

  it('não mexe nos valores atuais', () => {
    for (const path of InferencePath.options) {
      expect(normalizeInferencePath(path), path).toBe(path);
    }
    for (const mode of InferenceMode.options) {
      expect(normalizeInferenceMode(mode), mode).toBe(mode);
    }
  });

  it('é fail-closed com lixo: cai no valor mais restritivo, nunca no mais permissivo', () => {
    for (const junk of [undefined, null, '', 'rota_inventada', 42, {}]) {
      expect(normalizeInferencePath(junk), String(junk)).toBe('local_only');
      expect(normalizeInferenceMode(junk), String(junk)).toBe('local_only');
    }
  });
});

describe('F16 §6.5 — corroboração de rede (avisa, não bloqueia)', () => {
  it('classifica loopback em todas as formas', () => {
    for (const url of ['http://127.0.0.1:1234', 'http://localhost:8000', 'http://[::1]:1234', 'http://127.5.0.1:80']) {
      expect(describeHost(url).kind, url).toBe('loopback');
    }
  });

  it('classifica as faixas privadas de IPv4', () => {
    for (const url of ['http://192.0.2.10:8000', 'http://172.16.0.5:80', 'http://172.31.255.1:80', 'http://192.168.1.10:80', 'http://169.254.1.1:80']) {
      expect(describeHost(url).kind, url).toBe('private');
    }
  });

  it('não confunde faixas vizinhas com privadas', () => {
    // 172.15 e 172.32 estão FORA de 172.16/12; 191.168 e 11.x são públicos.
    for (const url of ['http://172.15.0.1:80', 'http://172.32.0.1:80', 'http://191.168.1.1:80', 'http://11.0.0.1:80', 'http://203.0.113.9:8000']) {
      expect(describeHost(url).kind, url).toBe('public');
    }
  });

  it('reconhece IPv6 de uso local e público', () => {
    expect(describeHost('http://[fd00::1]:8000').kind).toBe('private');
    expect(describeHost('http://[fe80::1]:8000').kind).toBe('private');
    expect(describeHost('http://[2001:db8::1]:8000').kind).toBe('public');
  });

  it('trata nome de host como indeterminado — depende do DNS', () => {
    expect(describeHost('https://inferencia.interno:8000').kind).toBe('hostname');
    expect(describeHost('https://vps.exemplo.com').kind).toBe('hostname');
  });

  it('não quebra com URL inválida', () => {
    expect(describeHost('nao é uma url').kind).toBe('hostname');
  });

  it('avisa quando institutional aponta para IP público — mas não bloqueia', () => {
    // O caso da VPS institucional: aviso, porque pode ser legítimo (§2.1).
    expect(zoneCorroborationWarning('http://203.0.113.9:8000', 'institutional')).toMatch(/público/i);
  });

  it('não avisa quando institutional aponta para IP privado', () => {
    expect(zoneCorroborationWarning('http://192.0.2.10:8000', 'institutional')).toBeNull();
  });

  it('avisa quando external aponta para esta própria máquina', () => {
    expect(zoneCorroborationWarning('http://127.0.0.1:1234', 'external')).toMatch(/Só esta máquina/i);
  });

  it('não avisa nada para machine — a validação dela é dura, não corroborativa', () => {
    expect(zoneCorroborationWarning('http://127.0.0.1:1234', 'machine')).toBeNull();
    expect(zoneCorroborationWarning('http://192.0.2.10:8000', 'machine')).toBeNull();
  });
});
