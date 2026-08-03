---
type: "Explanation"
title: "Conhecimento OKF em vez de RAG ingênuo"
description: "Por que a F3 abandonou o RAG por embeddings em favor de navegação agêntica sobre uma wiki OKF."
tags: ["explanation", "okf", "rag", "conhecimento", "f3"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "explanation"
---

# Conhecimento OKF em vez de RAG ingênuo

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* o que dá errado com chunk fixo + top-k justamente nos acervos que importam;
* a ideia de LLM Wiki e o que o OKF padronizou;
* navegação agêntica como RAG com estrutura explícita: sem vetor, sem reindexação;
* por que isso casa com o que o harness já tem (workspace, leitura de arquivos, Git, auditoria);
* citação como critério de qualidade: a fonte precisa existir, não apenas ser mencionada;
* quando embeddings voltam à mesa — e como entrariam sem virar RAG ingênuo.

## O que não pertence a esta página

* passo a passo — isso é [Guia](../guias/index.md);
* descrição exaustiva de campos — isso é [Referência](../referencia/index.md);
* detalhe de implementação que muda a cada sprint.

## Fontes no repositório

* `docs/feature-f3-conhecimento-local-okf.md` §1, §2, §5, §7
* `docs/examples/pops-pericia-criminal-mjsp-2024/wiki/` (bundle real de referência)

## Critérios de pronto

* é compreensível longe do teclado, sem o produto aberto;
* admite ao menos uma alternativa considerada e por que foi descartada;
* aponta as specs de origem em `docs/` para quem quiser o histórico.

---

↑ [Explicação](index.md)
