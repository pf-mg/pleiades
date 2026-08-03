---
type: "Reference"
title: "Variáveis de ambiente"
description: "Variáveis de ambiente reconhecidas pelo PLEIADES Harness e por suas ferramentas."
tags: ["reference", "operacao", "ambiente", "configuracao"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "operador-de-nodo, contribuidor"
---

# Variáveis de ambiente

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* `PLEIADES_API_URL`, `PLEIADES_NODE_TOKEN` e precedência sobre `settings.json`;
* `PLEIADES_TOOL_*` e `PLEIADES_OPENROUTER_API_KEY`;
* `ELECTRON_RUN_AS_NODE` e o Pi embutido;
* variáveis de proxy — e em que caminhos elas são deliberadamente ignoradas;
* sintaxe nas três shells (bash/zsh, PowerShell, cmd).

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `README.md` (seção de conexão ao servidor)
* `docs/embedded-pi-spec.md` §3, §4
* `docs/feature-f7-ferramentas.md` (cofre de segredos)

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — operacao](index.md)
