---
type: "Tutorial"
title: "Sua primeira ferramenta"
description: "Tutorial de autoria: de uma pasta com tool.json e um script até o assistente chamando a ferramenta sob permission gate."
tags: ["tutorial", "ferramentas", "f7", "autoria"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "tutorial"
audiencia: "autor-de-recursos"
---

# Sua primeira ferramenta

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Quero que o assistente faça algo que ele não sabe fazer. Por onde começo?*

## O que esta página deve conter

* criar a pasta do pacote com `tool.json` e `run.py` mínimos;
* declarar um parâmetro no JSON Schema e lê-lo no script;
* instalar o pacote pela aba Recursos → Instalar ferramenta…;
* pedir algo em linguagem natural e ver o assistente escolher a ferramenta;
* aprovar o permission gate e ler o resultado na conversa;
* quebrar a ferramenta de propósito e ver como o erro aparece.

## O que não pertence a esta página

* opções e alternativas — o tutorial escolhe por quem aprende;
* explicação de arquitetura — link para a [Explicação](../explicacao/index.md) e siga;
* tabelas de parâmetros — isso é [Referência](../referencia/index.md).

## Fontes no repositório

* `docs/feature-f7-ferramentas.md` §2 (formato do pacote), §4 (gates)
* `docs/examples/tools/hash_arquivo/` — o exemplo mais simples do repositório
* `docs/examples/tools/validar_identificadores/` — variante em Node com teste

## Critérios de pronto

* um iniciante conclui sozinho, sem consultar outra página;
* cada passo tem resultado observável descrito no texto;
* o percurso foi executado do zero numa máquina limpa antes de publicar.

> **Nota para quem escrever.** Usar `hash_arquivo` como modelo: é curto o bastante para caber inteiro no tutorial.

---

↑ [Tutoriais](index.md)
