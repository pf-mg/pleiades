---
type: "How-to Guide"
title: "Usar um vault Obsidian como base de conhecimento"
description: "Como registrar um vault Obsidian no PLEIADES Harness em modo compatível ou como fonte de uma wiki companheira."
tags: ["how-to", "obsidian", "okf", "wikilinks"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario"
---

# Usar um vault Obsidian como base de conhecimento

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Minhas notas estão no Obsidian. Preciso convertê-las?*

## O que esta página deve conter

* escolher entre modo compatível (leitura direta) e wiki companheira;
* o que é lido e o que é ignorado (`.obsidian/`, canvases, bases, mídias);
* wikilinks do Obsidian (colchetes duplos) e resolução por nome no leitor embutido;
* sigilo: por que vault pessoal tende a `local_strict`;
* o que o harness nunca faz no vault: renomear, reestruturar, remover frontmatter.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

> **Nota para quem escrever.** Ao mostrar a sintaxe de wikilink literalmente, o validador
> `validar_wiki_okf` a interpreta como link e reporta `broken_wikilink` — o texto precisa
> escapar os colchetes ou a exceção precisa ser aceita conscientemente.

## Fontes no repositório

* `docs/feature-f3-conhecimento-local-okf.md` US-02 e Apêndices C, D
* `apps/desktop/src/renderer/components/wikiDoc.ts`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — conhecimento](index.md)
