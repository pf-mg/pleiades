---
type: "How-to Guide"
title: "Instalar e executar pela primeira vez"
description: "Como instalar as dependências do PLEIADES Harness e executá-lo em desenvolvimento ou empacotado."
tags: ["how-to", "instalacao", "electron"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario, operador-de-nodo"
---

# Instalar e executar pela primeira vez

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Como coloco o harness para rodar nesta máquina?*

## O que esta página deve conter

* pré-requisitos por plataforma (macOS, Windows, Linux);
* `npm install` a partir de `pleiades-harness/` e o que ele instala;
* `npm run dev` (Electron com HMR) versus `npm run preview:web` (mock no navegador);
* o que esperar da primeira execução: onboarding, criação de `~/.pleiades` e cold start do Pi embutido;
* como interpretar “Pi não disponível”: o probe inicial tem retentativa em caso de timeout e resultados negativos expiram após 30 segundos, sem exigir reinício do app;
* diagnóstico dos três erros mais comuns de primeira execução e uso de `pi-harness.log` sem ativar payloads sensíveis por padrão.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `README.md` (seção *Run*)
* `package.json` (scripts)
* `docs/embedded-pi-spec.md` §3 (resolução do caminho do Pi)
* `apps/desktop/src/main/piHarness.ts`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** O estado de empacotamento/instaladores está pendente (README, *Remaining*); a página deve ser honesta sobre isso enquanto assim for.

---

↑ [Guias — instalacao e conexao](index.md)
