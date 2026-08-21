---
type: "Reference"
title: "Eventos do harness (`HarnessEvent`)"
description: "Catálogo dos eventos traduzidos do Pi para a interface do PLEIADES Desktop."
tags: ["reference", "contratos", "eventos", "pi"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
audiencia: "contribuidor"
---

# Eventos do harness (`HarnessEvent`)

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* catálogo de eventos, com payload e origem;
* eventos de tool call, permission gate e proposta de diff;
* eventos de streaming e de progresso;
* `startup_notice` no evento inicial de mensagem: rótulo da API e diretório de execução como metadado transitório, fora de `ChatMessage.content` e da persistência;
* eventos de erro e degradação de capacidade;
* como um evento novo do Pi é absorvido pelo adaptador.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `packages/harness-adapter/src/`
* `packages/contracts/src/index.ts` (`HarnessEvent`)
* `docs/desktop-harness-requirements-v3b.md` §14.8
* `apps/desktop/src/main/piHarness.ts`
* `apps/desktop/src/renderer/store.tsx`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — contratos](index.md)
