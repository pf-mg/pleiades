---
type: "Reference"
title: "`tool.json` — manifesto de ferramenta"
description: "Descrição completa dos campos do manifesto de ferramenta do PLEIADES Desktop."
tags: ["reference", "tool.json", "f7", "manifesto"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "autor-de-recursos"
---

# `tool.json` — manifesto de ferramenta

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* campos obrigatórios e opcionais, com tipo, valor padrão e desde qual versão;
* bloco `execution`: interpretador, entrada, argumentos;
* bloco de parâmetros em JSON Schema e restrições suportadas;
* seção `config`: valores, segredos e como chegam ao processo;
* declaração de permissões e mapeamento para gates;
* campos da face applet (ver [bridge](bridge-window-pleiades.md));
* exemplo mínimo completo.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `docs/feature-f7-ferramentas.md` §2
* `docs/examples/tools/*/tool.json` (nove exemplos reais)
* `docs/tool-pdf-transformar-spec.md` §4, `docs/tool-imagem-converter-spec.md` §4

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — formatos de pacote](index.md)
