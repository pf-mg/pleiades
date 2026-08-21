---
type: "How-to Guide"
title: "Publicar um applet"
description: "Como dar face visual a um pacote do PLEIADES Desktop e abri-lo pelo launcher de applets."
tags: ["how-to", "applets", "f13", "ui"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "autor-de-recursos"
---

# Publicar um applet

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Quero uma telinha, não só uma ferramenta chamada pelo modelo.*

## O que esta página deve conter

* acrescentar a face applet a um pacote existente (um pacote, duas faces);
* estrutura de `applet/` e o ponto de entrada;
* usar o bridge `window.pleiades` para ler dados e chamar a ferramenta;
* o que a CSP da “sala de vidro” bloqueia;
* aparecer na galeria: habilitação por projeto e selos de permissão;
* empacotar recursos de terceiros (vendor) sem rede.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/feature-f13-applets-governados.md` §5, §6, §7, §8, §12
* `docs/spike-f13-applet-host.md`
* `docs/examples/applets/navegador_arquivos/`, `neuron_skills/`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Ligar para a [referência do bridge](../../referencia/formatos-de-pacote/bridge-window-pleiades.md); o guia não repete a API.

---

↑ [Guias — autoria de recursos](index.md)
