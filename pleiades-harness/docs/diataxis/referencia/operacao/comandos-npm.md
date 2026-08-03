---
type: "Reference"
title: "Comandos npm do monorepo"
description: "Scripts npm disponíveis no monorepo do PLEIADES Harness, com efeito e pré-requisitos."
tags: ["reference", "operacao", "npm", "scripts"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "contribuidor, operador-de-nodo"
---

# Comandos npm do monorepo

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* `dev`, `preview:web`, `build`, `typecheck`, `verify:server`, testes;
* efeito, pré-requisitos e saída esperada de cada um;
* onde cada comando deve ser executado (raiz do monorepo ou workspace);
* diferenças de comportamento por plataforma;
* armadilhas conhecidas por comando.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `package.json`
* `README.md` (seção *Run*)
* `scripts/`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

> **Nota para quem escrever.** Registrar aqui que o `typecheck` da raiz do repositório-mãe falha por falta de `tsconfig.json` raiz.

---

↑ [Referência — operacao](index.md)
