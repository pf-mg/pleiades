---
type: "Reference"
title: "Conhecimento (`KnowledgeBundle`)"
description: "Contrato de base de conhecimento do PLEIADES Harness: escopo, origem, filtros, acesso e validação."
tags: ["reference", "contratos", "okf", "conhecimento"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "contribuidor, autor-de-recursos"
---

# Conhecimento (`KnowledgeBundle`)

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* `KnowledgeBundle` campo a campo, com valores padrão;
* `KnowledgeScope`, `KnowledgeSourceKind`, `KnowledgeLocation`, `KnowledgeAccess`;
* `entry_file` e `OKF_ENTRY_CANDIDATES`; a convenção de raiz vazia;
* filtros de origem (`include_globs`, `exclude_globs`, tamanho máximo);
* funções auxiliares: `normalizeRelativeFolder`, `joinBundlePath`, `buildOkfNavigationInstructions`, `matchBundleSourcePaths`;
* métodos do cliente e seu estado de implementação por fase.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `packages/contracts/src/index.ts` (~2050+)
* `packages/project-store/src/fs-workspace.ts`
* `docs/feature-f3-conhecimento-local-okf.md` §4 e Apêndices C–E

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — contratos](index.md)
