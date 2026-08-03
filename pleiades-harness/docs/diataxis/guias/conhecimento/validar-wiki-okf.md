---
type: "How-to Guide"
title: "Validar a estrutura de uma wiki OKF"
description: "Como auditar frontmatter, links quebrados e páginas órfãs de uma wiki OKF com a ferramenta validar_wiki_okf."
tags: ["how-to", "okf", "linter", "qualidade"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario, autor-de-recursos"
---

# Validar a estrutura de uma wiki OKF

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Como sei se minha wiki está bem formada?*

## O que esta página deve conter

* instalar a ferramenta `validar_wiki_okf` e pedir a validação em linguagem natural;
* ler o relatório: erro, aviso e informação;
* os achados mais comuns — `type` ausente, link quebrado, página órfã, título duplicado;
* o modo de varredura de prompt injection e seus falsos positivos;
* corrigir: a ferramenta não altera arquivos.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/examples/tools/validar_wiki_okf/`
* `docs/feature-f3-conhecimento-local-okf.md` US-07

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Esta pasta de documentação é um alvo válido de teste: `Valide a wiki em pleiades-harness/docs/diataxis`.

---

↑ [Guias — conhecimento](index.md)
