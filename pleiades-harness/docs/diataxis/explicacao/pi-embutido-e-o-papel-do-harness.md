---
type: "Explanation"
title: "O Pi embutido e o papel do harness"
description: "O que o PLEIADES Harness acrescenta a um agente de linha de comando, e por que o Pi é embutido em vez de instalado."
tags: ["explanation", "pi", "arquitetura", "agente"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "explanation"
---

# O Pi embutido e o papel do harness

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* o Pi como motor agêntico e o harness como camada de governança e interface;
* por que embutir: independência da máquina, isolamento de estado, previsibilidade;
* a tradução de eventos do Pi para a interface e por que ela é um contrato próprio;
* conversa de projeto sempre pelo Pi; conversa avulsa e suas restrições;
* os custos assumidos: tamanho do pacote, acoplamento de versão, catálogo de modelos versionado.

## O que não pertence a esta página

* passo a passo — isso é [Guia](../guias/index.md);
* descrição exaustiva de campos — isso é [Referência](../referencia/index.md);
* detalhe de implementação que muda a cada sprint.

## Fontes no repositório

* `docs/embedded-pi-spec.md` §1, §2, §11
* `docs/spike-f7-pi-extensions.md`
* `docs/estudo-skills-tools-conversas-avulsas.md`

## Critérios de pronto

* é compreensível longe do teclado, sem o produto aberto;
* admite ao menos uma alternativa considerada e por que foi descartada;
* aponta as specs de origem em `docs/` para quem quiser o histórico.

---

↑ [Explicação](index.md)
