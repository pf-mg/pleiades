---
type: "How-to Guide"
title: "Configurar um provedor de assinatura no Pi"
description: "Como autenticar um provedor de modelos no Pi embutido e usar o caminho de inferência pi_provider."
tags: ["how-to", "pi", "pi_provider", "openrouter"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario"
---

# Configurar um provedor de assinatura no Pi

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Quero usar um modelo de assinatura que já pago. Como autorizo?*

## O que esta página deve conter

* abrir o terminal de login e autenticar o provedor;
* onde a credencial fica (auth.json isolado do Pi, modo 600) e por que não no store do app;
* atualizar o inventário (`pi --list-models`) e reconhecer o caminho `pi_provider` na UI;
* o que muda em relação ao caminho local: sigilo, streaming e custo;
* revogar/trocar credencial.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/embedded-pi-spec.md` §2.6 e §4
* `apps/desktop/src/renderer/components/LoginTerminal.tsx`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** O catálogo de modelos do Pi é versionado no pacote: refresh não traz modelos novos, atualizar o pacote traz. Registrar isso como armadilha conhecida.

---

↑ [Guias — instalacao e conexao](index.md)
