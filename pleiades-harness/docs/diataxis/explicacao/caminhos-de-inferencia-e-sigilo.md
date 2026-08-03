---
type: "Explanation"
title: "Caminhos de inferência e sigilo"
description: "Por que o PLEIADES Harness trata a origem da resposta como informação de primeira classe na interface."
tags: ["explanation", "sigilo", "inferencia", "governanca"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "explanation"
---

# Caminhos de inferência e sigilo

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* o problema: num chat comum, o usuário não sabe onde seu dado foi parar;
* os quatro caminhos e o que cada um implica em termos de saída de dados;
* por que o caminho é exibido na sessão, na mensagem e no seletor — e não só nas configurações;
* por que o streaming difere por caminho, e por que a degradação é sinalizada em vez de escondida;
* o perfil de sigilo como teto, não como preferência;
* o que ainda não está resolvido (contrato do OpenShift AI, cofre do SO).

## O que não pertence a esta página

* passo a passo — isso é [Guia](../guias/index.md);
* descrição exaustiva de campos — isso é [Referência](../referencia/index.md);
* detalhe de implementação que muda a cada sprint.

## Fontes no repositório

* `docs/desktop-harness-requirements-v3b.md` §5, §10A, §15
* `docs/analise-usos-reais.md` §8 (onde a brecha de sigilo realmente estava)

## Critérios de pronto

* é compreensível longe do teclado, sem o produto aberto;
* admite ao menos uma alternativa considerada e por que foi descartada;
* aponta as specs de origem em `docs/` para quem quiser o histórico.

---

↑ [Explicação](index.md)
