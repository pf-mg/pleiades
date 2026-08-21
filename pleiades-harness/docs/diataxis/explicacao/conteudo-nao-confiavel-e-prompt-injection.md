---
type: "Explanation"
title: "Conteúdo não confiável e prompt injection"
description: "Por que todo conteúdo lido pelo PLEIADES Desktop é tratado como dado e nunca como instrução."
tags: ["explanation", "seguranca", "prompt-injection", "f8"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "explanation"
---

# Conteúdo não confiável e prompt injection

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* o modelo de ameaça: de onde vem texto adversarial num harness local;
* a fronteira dado/instrução e por que ela precisa ser explícita no prompt;
* encapsulamento de conteúdo não confiável e seus limites;
* o motor local de checagem: o que ele pega, o que ele não pega, e por que ainda vale;
* por que a resposta certa é reduzir consequência, não confiar na detecção;
* onde isso aparece: wikis, arquivos citados, saídas de ferramenta, applets.

## O que não pertence a esta página

* passo a passo — isso é [Guia](../guias/index.md);
* descrição exaustiva de campos — isso é [Referência](../referencia/index.md);
* detalhe de implementação que muda a cada sprint.

## Fontes no repositório

* `docs/feature-f8-prompt-injection.md` §2, §4, §5, §9
* `docs/feature-f3-conhecimento-local-okf.md` §8

## Critérios de pronto

* é compreensível longe do teclado, sem o produto aberto;
* admite ao menos uma alternativa considerada e por que foi descartada;
* aponta as specs de origem em `docs/` para quem quiser o histórico.

---

↑ [Explicação](index.md)
