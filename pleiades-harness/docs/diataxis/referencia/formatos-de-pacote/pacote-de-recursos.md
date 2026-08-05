---
type: "Reference"
title: "Formato de recurso exportável"
description: "Estrutura dos arquivos de exportação de personas, prompts, skills e ferramentas do PLEIADES Harness."
tags: ["reference", "export", "f9", "formatos"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
audiencia: "autor-de-recursos, administrador"
---

# Formato de recurso exportável

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* envelope do pacote: versão, metadados, checksum;
* um bloco por tipo de recurso, com campos preservados e descartados; para skills, cópia integral da pasta que contém `SKILL.md` sob `skills/<nome-da-pasta>/`;
* extensões de arquivo e convenção de nome;
* regras de resolução de conflito na importação;
* o que nunca é serializado (segredos, caminhos absolutos, ids locais).

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `docs/feature-f9-exportacao-importacao-de-recursos.md` §3, §6
* `docs/examples/assistentes.pleiades-personas.json`
* `docs/examples/biblioteca.pleiades-prompts.json`
* `docs/examples/skills/resumo-decisao/SKILL.md`
* `packages/project-store/src/resource-bundle.ts`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — formatos de pacote](index.md)
