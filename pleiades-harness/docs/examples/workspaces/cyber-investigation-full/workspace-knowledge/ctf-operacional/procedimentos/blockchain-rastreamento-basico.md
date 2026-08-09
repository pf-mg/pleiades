---
type: pop
title: "POP 14 — Rastreamento básico em blockchain"
description: "Analisa transferências públicas de uma carteira por ativo, direção, valor e sequência sem atribuição indevida."
tags: [blockchain, ethereum, tokens, osint, transação]
timestamp: 2026-08-09T00:00:00Z
---

# POP 14 — Rastreamento básico em blockchain

## Procedimento

1. Normalize a carteira e confirme rede, ativo e janela temporal.
2. Separe transações nativas de transferências de token e eventos de contrato.
3. Classifique entradas e saídas da carteira vítima; não confunda contrato do token com destinatário.
4. Para cada saída relevante, registre hash da transação, bloco, horário, ativo, quantidade,
   remetente e destinatário.
5. Siga o fluxo por uma ou duas camadas somente quando necessário à pergunta.
6. Compare montantes e proximidade temporal, observando taxas, divisão e agregação.
7. Use rótulos públicos como pista, com fonte e data; não faça atribuição pessoal sem evidência adicional.

## Erro clássico

Selecionar o endereço do contrato do token como “carteira criminosa”. Em transferências de
token, o contrato emite o evento, mas os campos `from` e `to` representam o fluxo relevante.

## Saída

Declare rede, ativo, transação principal, endereço receptor, fluxos seguintes e nível de
confiança. Endereços exigidos em lowercase devem ser formatados só na resposta final.

