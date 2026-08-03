---
type: "How-to Guide"
title: "Empacotar uma ferramenta F7"
description: "Como estruturar, configurar e instalar um pacote de ferramenta no PLEIADES Harness, incluindo segredos e artefatos."
tags: ["how-to", "ferramentas", "f7", "pacotes"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "autor-de-recursos"
---

# Empacotar uma ferramenta F7

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Já tenho um script que funciona. Como o assistente passa a usá-lo?*

## O que esta página deve conter

* estrutura mínima do pacote e campos do manifesto;
* declarar parâmetros em JSON Schema de forma que o modelo acerte a chamada;
* seção `config` e o cofre de segredos (valores por stdin, segredos por `PLEIADES_TOOL_*`);
* declarar permissões e o gate que elas disparam;
* devolver artefatos (tabela, gráfico, arquivo) em vez de texto;
* instalar, atualizar e desinstalar o pacote.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-f7-ferramentas.md` §2, §4, §10, §10A
* `docs/examples/tools/send_email/` — referência do mecanismo de configuração
* `docs/examples/tools/pdf_transformar/` — pacote maior, com módulos

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Ligar para a [referência do `tool.json`](../../referencia/formatos-de-pacote/tool-json.md) em vez de repetir a tabela de campos.

---

↑ [Guias — autoria de recursos](index.md)
