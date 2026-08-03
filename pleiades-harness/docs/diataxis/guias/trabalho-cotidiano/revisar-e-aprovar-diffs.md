---
type: "How-to Guide"
title: "Revisar e aprovar edições propostas (diff)"
description: "Como ler a proposta de edição do assistente e aceitar ou rejeitar arquivo a arquivo antes de qualquer escrita em disco."
tags: ["how-to", "diff", "aprovacao", "gates"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario"
---

# Revisar e aprovar edições propostas (diff)

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *O assistente quer alterar meus arquivos. Como eu controlo isso?*

## O que esta página deve conter

* onde o diff aparece e como ler a marcação por arquivo;
* aceitar/rejeitar por arquivo e o efeito de aceitar parcialmente;
* escopo de aprovação do permission gate: uma vez, a sessão, o projeto;
* o que garante que nada foi escrito antes da aprovação;
* recuperar o estado anterior quando o projeto tem Git.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/desktop-harness-requirements-v3b.md` RF-013, §13A
* `packages/harness-adapter/src/` (tradução de eventos do Pi)

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — trabalho cotidiano](index.md)
