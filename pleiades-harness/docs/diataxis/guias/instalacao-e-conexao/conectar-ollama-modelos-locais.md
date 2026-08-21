---
type: "How-to Guide"
title: "Conectar modelos locais (Ollama)"
description: "Como disponibilizar modelos locais no PLEIADES Desktop via Ollama e entender a lista de modelos elegíveis."
tags: ["how-to", "ollama", "local_only", "modelos"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario"
---

# Conectar modelos locais (Ollama)

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Tenho o Ollama instalado. Como faço os modelos aparecerem no seletor?*

## O que esta página deve conter

* verificar o serviço e o inventário dinâmico (`GET /api/tags`);
* atualizar a lista pelo botão de refresh e o que muda com isso;
* por que modelos de embedding não aparecem no seletor de chat;
* por que o ambiente de proxy nunca é consultado no caminho `local_only`;
* o que fazer quando o modelo aparece mas a resposta não flui.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `packages/core/src/` (inventário e whitelist dupla)
* `docs/desktop-harness-requirements-v3b.md` §6.2
* `README.md` (tabela de capacidades)

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — instalacao e conexao](index.md)
