---
type: "Reference"
title: "Projetos, sessões e mensagens"
description: "Contratos de projeto, sessão, mensagem e estado de Git no PLEIADES Desktop."
tags: ["reference", "contratos", "projetos", "sessoes"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "contribuidor"
---

# Projetos, sessões e mensagens

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* `Project` e seus perfis (sigilo, permissão, Git, instruções);
* `Session` e a distinção entre conversa de projeto e conversa avulsa;
* `Message`, papéis, anexos e artefatos;
* estado de Git exposto por projeto;
* persistência: o que vai para `store.json` e o que é derivado.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `packages/contracts/src/index.ts`
* `packages/project-store/src/`
* `docs/estudo-skills-tools-conversas-avulsas.md`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — contratos](index.md)
