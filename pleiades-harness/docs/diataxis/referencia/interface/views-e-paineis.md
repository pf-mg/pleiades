---
type: "Reference"
title: "Views e painéis"
description: "Inventário das views e painéis da interface do PLEIADES Desktop, com os rótulos exatos em pt-BR."
tags: ["reference", "ui", "paineis"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
---

# Views e painéis

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* a conversa como tela inicial; barra do projeto e seus controles;
* lista de projetos e sessões;
* painel de contexto e suas quatro abas — Arquivos, Git, Dados, Recursos — incluindo busca, herança e toggles por thread para skills e ferramentas;
* configuração do projeto, incluindo a seção Conhecimento (wikis);
* seletor de modelo e como caminho de inferência, provedor e zona de confiança são sinalizados;
* **Configurações → Provedores de modelos**: lista, formulário, teste, estados, avisos de custódia e fluxo de certificado suspenso;
* aviso operacional temporário no início do turno do Pi (API e diretório), separado do conteúdo da mensagem e ausente da cópia/exportação;
* página **Skills & Ferramentas**: instalação por pasta/Git/npm (Git aceita subpasta, por `#subpasta` ou pela URL da pasta no GitHub/GitLab), importação de `~/.agents/skills`, atualização por card (reinstalação por cima, com confirmação), estado global e pacotes de recursos;
* **Configurações → Atualizações**: verificação sob demanda (nada roda em segundo plano) do runtime Pi e das skills, os cinco estados possíveis de uma linha (atualização disponível, em dia, origem fixada, sem origem, não verificada), atualização individual e em lote — e o registro explícito do que **não** é atualizável ali: ferramentas, pacotes de recursos e o próprio app;
* galeria de applets, leitor de wiki, linha do tempo de auditoria, onboarding.

## O que não pertence a esta página

* instruções de uso — isso é [Guia](../../guias/index.md);
* justificativa de decisão — isso é [Explicação](../../explicacao/index.md);
* exemplos longos e narrativos: exemplo mínimo, sim; roteiro, não.

## Fontes no repositório

* `apps/desktop/src/renderer/components/` (um bloco por componente)
* `docs/feature-aba-recursos.md` §7 (estado final do painel)
* `docs/feature-conhecimento-config-projeto.md` §4
* `docs/feature-f16-provedores-openai-compat.md` §8, §15–§16
* `apps/desktop/src/renderer/components/ProvidersSection.tsx`
* `apps/desktop/src/renderer/components/Message.tsx`
* `apps/desktop/src/renderer/components/Panels.tsx`
* `apps/desktop/src/renderer/components/ContextPanel.tsx`

## Critérios de pronto

* descreve tudo o que existe na superfície, sem lacunas silenciosas;
* aponta o arquivo-fonte no código para cada bloco descrito;
* não contém nenhuma frase que comece por “você deve”.

> **Nota para quem escrever.** Página cara de manter: deve referenciar o componente-fonte de cada bloco para que a defasagem seja detectável.

---

↑ [Referência — interface](index.md)
