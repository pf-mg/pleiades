---
type: "How-to Guide"
title: "Importar uma CLI existente como ferramenta governada"
description: "Como transformar um binário já instalado na máquina em ferramenta do PLEIADES Harness sob permission gates."
tags: ["how-to", "cli", "f12", "adaptadores"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "autor-de-recursos, usuario"
---

# Importar uma CLI existente como ferramenta governada

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Já uso esta ferramenta no terminal. Dá para o assistente usá-la também?*

## O que esta página deve conter

* os modos de importação e quando cada um serve;
* mapear subcomandos e flags para parâmetros declarados;
* restringir o que pode ser executado — a CLI não vira shell livre;
* proveniência: registrar versão e origem do binário;
* o caso de referência do adaptador Obsidian.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-f12-importacao-de-clis.md` §5, §6, §8, §10, §11
* `docs/examples/tools/obsidian_buscar_notas/`, `obsidian_ler_nota/`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Armadilha conhecida: a ponte Obsidian responde vazio com exit 0 quando o instalador antigo está presente — a CLI é o binário do app.

---

↑ [Guias — autoria de recursos](index.md)
