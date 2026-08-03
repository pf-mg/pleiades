---
type: "Reference"
title: "Views e painéis"
description: "Inventário das views e painéis da interface do PLEIADES Harness, com os rótulos exatos em pt-BR."
tags: ["reference", "ui", "paineis"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "reference"
---

# Views e painéis

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* a conversa como tela inicial; barra do projeto e seus controles;
* lista de projetos e sessões;
* painel de contexto e suas quatro abas — Arquivos, Git, Dados, Recursos;
* configuração do projeto, incluindo a seção Conhecimento (wikis);
* seletor de modelo e como o caminho de inferência é sinalizado;
* galeria de applets, leitor de wiki, linha do tempo de auditoria, onboarding.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `apps/desktop/src/renderer/components/` (um bloco por componente)
* `docs/feature-aba-recursos.md` §7 (estado final do painel)
* `docs/feature-conhecimento-config-projeto.md` §4

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

> **Nota para quem escrever.** Página cara de manter: deve referenciar o componente-fonte de cada bloco para que a defasagem seja detectável.

---

↑ [Referência — interface](index.md)
