---
type: "How-to Guide"
title: "Analisar uma planilha ou CSV"
description: "Como usar a análise de dados do PLEIADES Harness para consultar arquivos tabulares com SQL e obter tabelas e gráficos."
tags: ["how-to", "dados", "duckdb", "graficos"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario"
---

# Analisar uma planilha ou CSV

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Tenho um CSV grande. Como pergunto coisas sobre ele?*

## O que esta página deve conter

* registrar o arquivo na aba Dados;
* perguntar em linguagem natural e ler o SQL gerado antes de confiar no número;
* tabelas e gráficos como artefatos persistentes da conversa;
* limites de tamanho e tipos suportados;
* por que os dados não saem da máquina neste caminho.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-f4-analise-de-dados.md` §3, §11, §12
* `docs/spike-f4-duckdb.md`
* `apps/desktop/src/renderer/components/VegaChart.tsx`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Armadilha conhecida do VegaChart: `width`/`height` não numéricos (`container`, `step`) produzem gráfico vazio.

---

↑ [Guias — trabalho cotidiano](index.md)
