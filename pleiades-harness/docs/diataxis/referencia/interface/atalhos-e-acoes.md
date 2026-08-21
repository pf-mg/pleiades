---
type: "Reference"
title: "Atalhos e ações"
description: "Atalhos de teclado e ações disponíveis na interface do PLEIADES Desktop."
tags: ["reference", "ui", "atalhos"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
---

# Atalhos e ações

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* atalhos globais e por área;
* ações do composer, incluindo colagem de imagem;
* navegação por teclado na galeria e nos modais (`Esc`, foco);
* ações de arquivo: abrir, revelar, copiar caminho;
* cópia de mensagem e exportação da conversa em Markdown, incluindo a regra de que avisos operacionais do Pi não fazem parte do conteúdo copiado;
* estados em que uma ação fica indisponível e o motivo exibido.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `apps/desktop/src/renderer/` (handlers de teclado)
* `docs/desktop-harness-requirements-v3b.md` §12, §12A
* `apps/desktop/src/renderer/components/Message.tsx`
* `apps/desktop/src/renderer/components/Conversation.tsx`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

---

↑ [Referência — interface](index.md)
