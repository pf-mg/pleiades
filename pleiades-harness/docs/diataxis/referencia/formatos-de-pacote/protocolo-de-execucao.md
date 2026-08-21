---
type: "Reference"
title: "Protocolo de execução"
description: "Contrato de execução de ferramentas no PLEIADES Desktop: stdin, stdout, códigos de saída, segredos e artefatos."
tags: ["reference", "protocolo", "f7", "artefatos"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
audiencia: "autor-de-recursos"
---

# Protocolo de execução

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* payload de entrada por stdin e seu formato;
* formato de saída esperado em stdout e o tratamento de saída malformada;
* códigos de saída e semântica de erro;
* variáveis de ambiente injetadas, incluindo `PLEIADES_TOOL_*`;
* artefatos: tipos suportados e como chegam à conversa;
* limites: tempo, tamanho de saída, rede, diretório de trabalho.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `docs/feature-f7-ferramentas.md` §3, §10
* `docs/tool-pdf-transformar-spec.md` §7
* `docs/examples/tools/gerar_imagem/run.py`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — formatos de pacote](index.md)
