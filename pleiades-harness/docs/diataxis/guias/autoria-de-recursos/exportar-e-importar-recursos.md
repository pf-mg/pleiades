---
type: "How-to Guide"
title: "Exportar e importar recursos"
description: "Como levar personas, prompts, skills e ferramentas do PLEIADES Desktop de uma máquina para outra."
tags: ["how-to", "export", "import", "f9"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "how-to"
audiencia: "autor-de-recursos, usuario"
---

# Exportar e importar recursos

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Como mando isto que fiz para um colega?*

## O que esta página deve conter

* selecionar e exportar personas, prompts, skills e ferramentas como um pacote `.zip`;
* o que viaja e o que nunca viaja (segredos, caminhos absolutos);
* importar revisando antes de habilitar; skills e ferramentas passam novamente pela checagem de manifesto;
* conflitos de nome e versão;
* quando usar o registro do time em vez de arquivo solto.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-f9-exportacao-importacao-de-recursos.md` §3, §6, §7, §11
* `docs/feature-f10-registro-de-recursos.md`
* `apps/desktop/src/renderer/components/ResourceBundle.tsx`
* `packages/project-store/src/resource-bundle.ts`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — autoria de recursos](index.md)
