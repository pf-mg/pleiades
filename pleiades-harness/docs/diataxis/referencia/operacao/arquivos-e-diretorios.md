---
type: "Reference"
title: "Arquivos e diretórios em disco"
description: "O que o PLEIADES Harness grava em disco: store, settings, cofre de segredos e estado isolado do Pi."
tags: ["reference", "operacao", "persistencia", "arquivos"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "operador-de-nodo, administrador"
---

# Arquivos e diretórios em disco

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* `~/.pleiades/`: `store.json`, `settings.json`, cofre e índices;
* permissões de arquivo esperadas (600 para segredos);
* diretório de estado isolado do Pi;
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

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — operacao](index.md)
