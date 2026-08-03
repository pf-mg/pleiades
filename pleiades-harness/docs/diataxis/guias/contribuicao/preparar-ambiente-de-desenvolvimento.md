---
type: "How-to Guide"
title: "Preparar o ambiente de desenvolvimento"
description: "Como preparar o monorepo do PLEIADES Harness para desenvolvimento: instalação, execução, typecheck e testes."
tags: ["how-to", "desenvolvimento", "monorepo", "testes"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "contribuidor"
---

# Preparar o ambiente de desenvolvimento

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Clonei o repositório. Como trabalho nele?*

## O que esta página deve conter

* npm workspaces: o que vive em `packages/` e o que vive em `apps/desktop`;
* `npm run dev`, `preview:web` e quando cada um é suficiente;
* typecheck e testes (vitest) — e o que rodar antes de abrir um PR;
* depurar o processo main versus o renderer;
* trabalhar sem Pi, sem Ollama e sem servidor.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `package.json`, `tsconfig.base.json`, `vitest.config.ts`
* `README.md` (seção *Layout*)

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Armadilha conhecida: `npm run typecheck` na raiz falha (não há `tsconfig.json` raiz); usar o typecheck de `apps/desktop`, que cobre `packages/*`.

---

↑ [Guias — contribuicao](index.md)
