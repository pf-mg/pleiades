---
type: "Reference"
title: "Modelos e caminhos de inferência"
description: "Contratos de modelo, inventário e caminhos de inferência do PLEIADES Harness."
tags: ["reference", "contratos", "modelos", "inferencia"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
audiencia: "contribuidor"
---

# Modelos e caminhos de inferência

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* os cinco caminhos (`local_only`, `pleiades_server`, `openshift_ai`, `pi_provider`, `openai_compat`) e seu estado de implementação;
* a separação contratual entre mecanismo (`InferencePath`) e custódia (`TrustZone`: `machine`, `institutional`, `external`);
* o registro de modelo: campos, origem, capacidades declaradas, `trust_zone`, `provider_id` e namespace `<provider_id>::<model_id_remoto>`;
* contratos de configuração e estado dos provedores OpenAI-compat (`OpenAiProviderInput`, `OpenAiProviderView`, `ProviderStatus`) e a ausência deliberada de segredos nesses payloads;
* regra de resolução da whitelist dupla e decisão por zona, com bloqueio fail-closed quando a zona não pode ser determinada;
* sinalização de streaming por caminho;
* perfis de sigilo e a relação de precedência entre eles.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `packages/contracts/src/index.ts`
* `packages/core/src/`
* `docs/desktop-harness-requirements-v3b.md` §10A, §14
* `docs/feature-f16-provedores-openai-compat.md` §4–§10

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — contratos](index.md)
