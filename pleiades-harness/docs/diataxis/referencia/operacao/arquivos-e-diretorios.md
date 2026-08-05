---
type: "Reference"
title: "Arquivos e diretórios em disco"
description: "O que o PLEIADES Harness grava em disco: store, settings, cofre de segredos e estado isolado do Pi."
tags: ["reference", "operacao", "persistencia", "arquivos"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
audiencia: "operador-de-nodo, administrador"
---

# Arquivos e diretórios em disco

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* `~/.pleiades/`: `store.json`, `settings.json`, cofres, índices, `pi-harness.log` e `pi-harness.log.1`;
* `settings.json.openAiProviders`: configuração, zona declarada e histórico, sem token;
* `~/.pleiades/pi-home/agent/provider-secrets.json`: tokens OpenAI-compat cifrados via `safeStorage` quando disponível, com permissão 600 e degradação explícita para texto claro quando o chaveiro do SO não está disponível;
* rotação do diagnóstico do Pi ao atingir 5 MiB, mantendo uma geração anterior;
* permissões de arquivo esperadas (600 para segredos);
* diretório de estado isolado do Pi, incluindo `pi-home/agent/skills/` para skills explicitamente instaladas e `pi-home/agent/tools/` para ferramentas F7;
* o que fica na pasta do projeto e o que fica fora dela;
* backup e migração de uma instalação.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `packages/project-store/src/`
* `docs/embedded-pi-spec.md` §4
* `docs/analise-metadados-no-projeto.md` §2 (inventário: o que vive onde)
* `docs/feature-f16-provedores-openai-compat.md` §5–§6
* `apps/desktop/src/main/providerSecrets.ts`
* `apps/desktop/src/main/piHarness.ts`
* `packages/project-store/src/json-store.ts`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — operacao](index.md)
