---
type: "How-to Guide"
title: "Criar uma persona (assistente restrito)"
description: "Como definir uma persona no PLEIADES Harness com instruções, teto de sigilo e recursos associados."
tags: ["how-to", "personas", "skills", "f1"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "how-to"
audiencia: "autor-de-recursos, usuario"
---

# Criar uma persona (assistente restrito)

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Quero um assistente especializado que se comporte sempre do mesmo jeito.*

## O que esta página deve conter

* criar a persona e escrever instruções que se somam às do projeto;
* definir o teto de sigilo e por que ele só restringe, nunca amplia;
* associar skills, ferramentas e wikis à persona, distinguindo instalação global de ativação contextual;
* selecionar a persona numa conversa e ver o que está ativo no turno; explicar que as skills da persona continuam sujeitas ao estado global e só funcionam em rotas executadas pelo Pi;
* exportar a persona para um colega.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-f1-personas.md` §3, §4, §7
* `apps/desktop/src/renderer/components/AssistantsPanel.tsx`
* `docs/examples/assistentes.pleiades-personas.json`
* `docs/estudo-skills-tools-conversas-avulsas.md` §3

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — autoria de recursos](index.md)
