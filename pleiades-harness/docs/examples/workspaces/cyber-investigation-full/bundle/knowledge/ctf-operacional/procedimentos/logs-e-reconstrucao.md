---
type: pop
title: "POP 11 — Logs e reconstrução de texto"
description: "Filtra eventos, ordena fragmentos e reconstrói conteúdo codificado preservando contexto e separadores."
tags: [logs, base64, timeline, reconstrução, exfiltração]
timestamp: 2026-08-09T00:00:00Z
---

# POP 11 — Logs e reconstrução de texto

## Procedimento

1. Determine esquema, timezone, delimitador e unidade de evento.
2. Preserve a ordem original e crie uma visão normalizada separada.
3. Filtre por marcadores de anomalia, sessão, origem, destino e janela temporal.
4. Extraia candidatos codificados sem descartar os campos vizinhos.
5. Decida se fragmentos devem ser decodificados individualmente ou concatenados primeiro.
6. Registre a ordem de concatenação e qualquer remoção de espaço, prefixo ou padding.
7. Decodifique com uma etapa por vez e valide por estrutura e contexto.
8. Monte uma timeline mínima com fato observado, não inferência.

## Regra sobre fragmentos

Padding `=` no meio de uma sequência costuma indicar blocos independentes; ausência de padding
não prova que os blocos devam ser unidos. Teste as duas hipóteses e escolha a que preserva
limites e produz estrutura coerente.

## Saída

Inclua linhas ou IDs fonte, ordem aplicada, transformação, texto reconstruído, lacunas e confiança.
Para tráfego capturado, use [PCAP, HTTP e exfiltração](pcap-http-e-exfiltracao.md).

