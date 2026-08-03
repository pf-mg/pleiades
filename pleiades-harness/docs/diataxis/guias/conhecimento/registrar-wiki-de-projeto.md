---
type: "How-to Guide"
title: "Registrar uma wiki de projeto"
description: "Como registrar uma pasta Markdown como base de conhecimento consultável pelo assistente nas conversas do projeto."
tags: ["how-to", "okf", "wiki", "conhecimento"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario"
---

# Registrar uma wiki de projeto

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Tenho uma pasta de documentos organizados. Como faço o assistente consultá-la sozinho?*

## O que esta página deve conter

* abrir Editar projeto → Conhecimento (wikis) — ou a ação “Wikis…” na aba Arquivos;
* apontar a pasta; nomes de sumário aceitos além de `index.md`;
* registrar o projeto inteiro como wiki (raiz vazia) e o que isso implica;
* criar o esqueleto quando a pasta ou o sumário não existem;
* conferir o resultado: a wiki fica ativa automaticamente e o bloco 📚 Fontes aparece nas respostas;
* remover uma wiki sem apagar arquivos.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-conhecimento-config-projeto.md` §4
* `docs/feature-f3-conhecimento-local-okf.md` US-01 e Apêndice C
* `packages/project-store/src/fs-workspace.ts` (`inspectKnowledgeDir`)

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — conhecimento](index.md)
