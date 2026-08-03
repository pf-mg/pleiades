---
type: "How-to Guide"
title: "Conectar a um PLEIADES Server"
description: "Como registrar o nodo em um PLEIADES Server e habilitar o caminho de inferência governado."
tags: ["how-to", "servidor", "pleiades_server", "nodo"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "operador-de-nodo"
---

# Conectar a um PLEIADES Server

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Recebi a URL do servidor e um Node Token. Como conecto?*

## O que esta página deve conter

* verificar o caminho ponta a ponta sem UI com `npm run verify:server`;
* as duas variáveis (`PLEIADES_API_URL`, `PLEIADES_NODE_TOKEN`) nas três shells;
* persistir credenciais em `~/.pleiades/settings.json` e o que fica em cache ali;
* a diferença entre Node Token (registro/heartbeat) e Application API Key (inferência);
* confirmar a conexão: modelos `pleiades_server` selecionáveis e heartbeat ativo.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `README.md` (seção *Connect to a PLEIADES Server*)
* `docs/desktop-harness-requirements-v3b.md` §15.1
* `scripts/` (`verify:server`)

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

> **Nota para quem escrever.** Segredo em arquivo JSON é limitação assumida do MVP; o cofre do SO é o alvo. Dizer isso na página.

---

↑ [Guias — instalacao e conexao](index.md)
