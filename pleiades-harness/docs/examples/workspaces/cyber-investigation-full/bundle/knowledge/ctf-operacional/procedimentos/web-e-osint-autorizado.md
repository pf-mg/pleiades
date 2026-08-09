---
type: pop
title: "POP 13 — Web e OSINT autorizado"
description: "Investiga pistas públicas e enumera conteúdo somente em alvo autorizado, com limites de taxa, caminho e evidência."
tags: [web, osint, enumeração, ffuf, urlscan]
timestamp: 2026-08-09T00:00:00Z
---

# POP 13 — Web e OSINT autorizado

## OSINT passivo

1. Normalize e defangue indicadores antes de incluí-los em notas.
2. Registre fonte, data da consulta e se o dado é primário ou agregado.
3. Correlacione certificado, DNS histórico, conteúdo arquivado e relações conhecidas sem
   transformar associação técnica em atribuição pessoal.
4. Preserve capturas ou resultados permitidos e marque dados voláteis.

## Enumeração ativa em CTF

Somente após [escopo e autorização](../fundamentos/escopo-e-autorizacao.md):

1. fixe exatamente esquema, host, porta e prefixo de caminho autorizados;
2. use lista pequena derivada do enunciado antes de listas genéricas;
3. defina taxa, concorrência, timeout e códigos/tamanhos de baseline;
4. filtre respostas pelo conteúdo ou tamanho, não apenas por status;
5. pare ao encontrar o recurso pedido ou comportamento anômalo;
6. não siga links para domínio diferente sem autorização separada.

## Consultas parametrizadas

Ao testar valores fornecidos pelo próprio desafio, mantenha o parâmetro e o conjunto de
entradas no escopo. Compare resposta de baseline e resposta divergente; registre o critério
de correspondência, pois uma diferença de status sozinha pode ser enganosa.

## Saída

Liste alvo autorizado, lista de entradas, limites, baseline, recurso encontrado e evidência.

