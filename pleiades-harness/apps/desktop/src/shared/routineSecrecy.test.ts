/**
 * F6 — que modelos uma rotina pode usar.
 *
 * Bug de campo (2026-08-06): o editor filtrava os modelos por IGUALDADE com a rota padrão
 * do projeto, então um projeto que permite assinatura externa só oferecia modelos externos —
 * escondendo justamente as opções mais seguras. O eixo certo é a CUSTÓDIA permitida pelo
 * perfil de sigilo (∩ teto da persona), a mesma regra do seletor de modelo da conversa.
 *
 * O outro lado da moeda está aqui também: agora que a rota da rotina acompanha o modelo
 * escolhido, gravar não pode ser caminho para ampliar permissão.
 */
import { describe, expect, it } from 'vitest';
import {
  isModeAllowed,
  type ModelEndpoint,
  pathForMode,
  providerForPath,
  routineEligibleModels,
} from '@pleiades/contracts';
import { createBackend } from './backend';

const endpoint = (over: Partial<ModelEndpoint>): ModelEndpoint =>
  ({
    model_id: 'm',
    display_name: 'M',
    provider: 'local',
    runtime: 'ollama',
    inference_path: 'local_only',
    supports_streaming: true,
    available: true,
    shared_locally: false,
    approved_centrally: false,
    blocked_reason: null,
    context_window: null,
    capabilities: [],
    ...over,
  }) as ModelEndpoint;

const LOCAL = endpoint({ model_id: 'qwen', inference_path: 'local_only', provider: 'local' });
const SERVER = endpoint({ model_id: 'srv', inference_path: 'pleiades_server', provider: 'pleiades_server' });
const EXTERNO = endpoint({
  model_id: 'gpt',
  inference_path: 'pi_provider',
  provider: 'pi_authenticated_provider',
});
const COMPAT_LOOPBACK = endpoint({
  model_id: 'lm::x',
  inference_path: 'openai_compat',
  provider: 'openai_compatible',
  trust_zone: 'machine',
});
const COMPAT_EXTERNO = endpoint({
  model_id: 'vps::y',
  inference_path: 'openai_compat',
  provider: 'openai_compatible',
  trust_zone: 'external',
});
/** Zona indeterminável: fail-closed manda ficar de fora. */
const COMPAT_SEM_ZONA = endpoint({
  model_id: 'orfao::z',
  inference_path: 'openai_compat',
  provider: 'openai_compatible',
});
const INDISPONIVEL = endpoint({ model_id: 'off', inference_path: 'local_only', available: false });

describe('routineEligibleModels', () => {
  const todos = [LOCAL, SERVER, EXTERNO, COMPAT_LOOPBACK, COMPAT_EXTERNO, COMPAT_SEM_ZONA, INDISPONIVEL];
  const ids = (list: ModelEndpoint[]): string[] => list.map((m) => m.model_id);

  it('projeto que permite assinatura externa também oferece os modelos mais restritivos', () => {
    // O bug relatado: só os externos apareciam.
    expect(ids(routineEligibleModels(todos, ['pi_subscriptions_allowed']))).toEqual([
      'qwen',
      'srv',
      'gpt',
      'lm::x',
      'vps::y',
    ]);
  });

  it('projeto institucional não oferece externo, mas oferece local', () => {
    // Inclui o servidor OpenAI-compat em loopback (custódia `machine`) e exclui o externo:
    // a decisão é pela ZONA declarada do provedor, não pela rota.
    expect(ids(routineEligibleModels(todos, ['institutional_internal']))).toEqual(['qwen', 'srv', 'lm::x']);
  });

  it('local_strict oferece a máquina — inclusive um servidor OpenAI-compat em loopback', () => {
    expect(ids(routineEligibleModels(todos, ['local_strict']))).toEqual(['qwen', 'lm::x']);
  });

  it('teto da persona aperta o que o projeto permitiria', () => {
    expect(ids(routineEligibleModels(todos, ['pi_subscriptions_allowed', 'institutional_internal']))).toEqual([
      'qwen',
      'srv',
      'lm::x',
    ]);
  });

  it('deixa de fora indisponíveis e endpoint sem custódia determinável (fail-closed)', () => {
    const list = routineEligibleModels(todos, ['pi_subscriptions_allowed']);
    expect(ids(list)).not.toContain('off');
    expect(ids(list)).not.toContain('orfao::z');
  });
});

/** Projetos semeados no preview, com perfis deliberadamente contrastantes. */
const PROJ_LOCAL_STRICT = 'proj_marola'; // local_strict / local_only
const PROJ_INSTITUCIONAL = 'proj_acervo'; // institutional_internal / pleiades_server_allowed

const action = { kind: 'prompt_template' as const, template_id: '', input_mapping: {} };

async function templateId(backend: ReturnType<typeof createBackend>): Promise<string> {
  const templates = await backend.listPromptTemplates();
  return templates[0]!.template_id;
}

describe('pathForMode / isModeAllowed', () => {
  it('mapeia cada modo para a rota concreta que o runner usa', () => {
    expect(pathForMode('local_only')).toBe('local_only');
    expect(pathForMode('pleiades_server_allowed')).toBe('pleiades_server');
    expect(pathForMode('institutional_allowed')).toBe('pleiades_server');
    expect(pathForMode('pi_authenticated_providers_allowed')).toBe('pi_provider');
  });

  it('perfil permite tudo que é MAIS restritivo que ele, não só o seu próprio nível', () => {
    // O coração do bug: `institutional_internal` permite rodar local.
    expect(isModeAllowed('local_only', ['institutional_internal'])).toBe(true);
    expect(isModeAllowed('pleiades_server_allowed', ['institutional_internal'])).toBe(true);
    expect(isModeAllowed('pi_authenticated_providers_allowed', ['institutional_internal'])).toBe(false);

    expect(isModeAllowed('local_only', ['pi_subscriptions_allowed'])).toBe(true);
    expect(isModeAllowed('pi_authenticated_providers_allowed', ['pi_subscriptions_allowed'])).toBe(true);
  });

  it('local_strict só permite a própria máquina', () => {
    expect(isModeAllowed('local_only', ['local_strict'])).toBe(true);
    expect(isModeAllowed('pleiades_server_allowed', ['local_strict'])).toBe(false);
    expect(isModeAllowed('pi_authenticated_providers_allowed', ['local_strict'])).toBe(false);
  });

  it('a política efetiva é a interseção — o teto mais apertado vence', () => {
    expect(isModeAllowed('pleiades_server_allowed', ['pi_subscriptions_allowed', 'local_strict'])).toBe(false);
    expect(isModeAllowed('local_only', ['pi_subscriptions_allowed', 'local_strict'])).toBe(true);
  });
});

describe('saveRoutine — a rota nunca amplia o sigilo permitido', () => {
  it('aceita rota mais restritiva que o padrão do projeto', async () => {
    // Projeto institucional gravando uma rotina que roda só local: é MENOS exposição, e era
    // exatamente o que a tela escondia.
    const backend = createBackend();
    const routine = await backend.saveRoutine({
      name: 'Triagem local',
      project_id: PROJ_INSTITUCIONAL,
      action: { ...action, template_id: await templateId(backend) },
      inference_route: 'local_only',
    });
    expect(routine.inference_route).toBe('local_only');
  });

  it('recusa rota que excede o perfil do projeto', async () => {
    const backend = createBackend();
    await expect(
      backend.saveRoutine({
        name: 'Triagem externa',
        project_id: PROJ_LOCAL_STRICT,
        action: { ...action, template_id: await templateId(backend) },
        inference_route: 'pi_authenticated_providers_allowed',
      }),
    ).rejects.toThrow(/não é permitida pelo sigilo/i);
  });

  it('teto da persona NÃO reprova a gravação — é aplicado por rebaixamento na execução', async () => {
    // Regra do harness (`createSession`): rota fora de persona ∩ projeto é cortada para
    // local ao criar a sessão do item. Recusar a gravação tornaria insalvável uma rotina que
    // rodaria em segurança; o editor já oferece só os modelos da interseção. O que o gate de
    // gravação protege é o limite do PROJETO, que é o teto duro.
    const backend = createBackend();
    const personas = await backend.listPersonas();
    const restrita = personas.find((p) => p.secrecy_ceiling === 'local_strict');
    expect(restrita).toBeDefined();
    const routine = await backend.saveRoutine({
      name: 'Tarefa da persona restrita',
      project_id: PROJ_INSTITUCIONAL,
      action: { kind: 'persona_task', persona_id: restrita!.persona_id, task_prompt: 'faça $item.file' },
      inference_route: 'pleiades_server_allowed',
    });
    expect(routine.inference_route).toBe('pleiades_server_allowed');
  });

  it('sem rota explícita, herda o padrão do projeto (que é permitido por construção)', async () => {
    const backend = createBackend();
    const routine = await backend.saveRoutine({
      name: 'Herda o padrão',
      project_id: PROJ_INSTITUCIONAL,
      action: { ...action, template_id: await templateId(backend) },
    });
    expect(routine.inference_route).toBe('pleiades_server_allowed');
  });

  it('editar uma rotina existente não pode ampliar a rota pela porta dos fundos', async () => {
    const backend = createBackend();
    const routine = await backend.saveRoutine({
      name: 'Triagem',
      project_id: PROJ_LOCAL_STRICT,
      action: { ...action, template_id: await templateId(backend) },
    });
    await expect(
      backend.saveRoutine({ ...routine, inference_route: 'pi_authenticated_providers_allowed' }),
    ).rejects.toThrow(/não é permitida pelo sigilo/i);
    // E a rotina gravada segue com a rota original.
    const stored = (await backend.listRoutines()).find((r) => r.routine_id === routine.routine_id);
    expect(stored?.inference_route).toBe('local_only');
  });
});

describe('providerForPath', () => {
  it('é bijeção com a rota — é o que permite guardar só o caminho na rotina', () => {
    expect(providerForPath('local_only')).toBe('local');
    expect(providerForPath('pleiades_server')).toBe('pleiades_server');
        expect(providerForPath('pi_provider')).toBe('pi_authenticated_provider');
    expect(providerForPath('openai_compat')).toBe('openai_compatible');
  });

  it('distingue servidor configurado de Ollama, que o MODO confunde', () => {
    // Um servidor OpenAI-compat em loopback tem modo `local_only`, igual ao Ollama. Derivar
    // o provedor do modo mandaria o modelo do servidor configurado para o cliente do Ollama.
    expect(pathForMode('local_only')).toBe('local_only');
    expect(providerForPath('local_only')).not.toBe(providerForPath('openai_compat'));
  });
});

describe('rotina com modelo de servidor OpenAI-compat', () => {
  /** Semeado no inventário mock: vLLM do laboratório, custódia institucional declarada. */
  const OC_INSTITUCIONAL = 'lab-inferencia::llama-3.3-70b';

  it('grava o caminho concreto, não só o modo', async () => {
    const backend = createBackend();
    const routine = await backend.saveRoutine({
      name: 'Triagem no vLLM',
      project_id: PROJ_INSTITUCIONAL,
      action: { ...action, template_id: await templateId(backend) },
      model: OC_INSTITUCIONAL,
      inference_route: 'institutional_allowed', // modo implicado pela zona institucional
      inference_path: 'openai_compat',
    });
    // Sem o caminho, o runner não teria como saber de QUAL servidor o modelo veio.
    expect(routine.inference_path).toBe('openai_compat');
    expect(routine.model).toBe(OC_INSTITUCIONAL);
    expect(providerForPath(routine.inference_path!)).toBe('openai_compatible');
  });

  it('recusa quando a custódia declarada do servidor excede o sigilo do projeto', async () => {
    const backend = createBackend();
    await expect(
      backend.saveRoutine({
        name: 'Triagem no vLLM',
        project_id: PROJ_LOCAL_STRICT, // só permite `machine`
        action: { ...action, template_id: await templateId(backend) },
        model: OC_INSTITUCIONAL, // zona institucional
        inference_route: 'institutional_allowed',
        inference_path: 'openai_compat',
      }),
    ).rejects.toThrow(/não é permitida pelo sigilo|não está utilizável/i);
  });

  it('recusa modelo de servidor desconhecido — zona indeterminável reprova (fail-closed)', async () => {
    const backend = createBackend();
    await expect(
      backend.saveRoutine({
        name: 'Servidor fantasma',
        project_id: PROJ_INSTITUCIONAL,
        action: { ...action, template_id: await templateId(backend) },
        model: 'provedor-que-nao-existe::modelo',
        inference_route: 'local_only',
        inference_path: 'openai_compat',
      }),
    ).rejects.toThrow(/não está utilizável|não é permitida/i);
  });

  it('rotina antiga (sem o campo) continua válida e cai no modo', async () => {
    const backend = createBackend();
    const routine = await backend.saveRoutine({
      name: 'Rotina anterior ao campo',
      project_id: PROJ_INSTITUCIONAL,
      action: { ...action, template_id: await templateId(backend) },
    });
    expect(routine.inference_path).toBeNull();
    expect(pathForMode(routine.inference_route)).toBe('pleiades_server');
  });
});
