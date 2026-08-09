---
type: pop
title: "POP 07 — Metadados e geolocalização de mídia"
description: "Extrai e cruza metadados de imagem, áudio e vídeo, distinguindo coordenadas verdadeiras, inconsistências e pistas fabricadas."
tags: [exif, quicktime, gps, geolocalização, mídia]
timestamp: 2026-08-09T00:00:00Z
---

# POP 07 — Metadados e geolocalização de mídia

## Coleta

1. Extraia todos os grupos e duplicatas de metadados; em vídeo, inclua streams e metadados temporais.
2. Registre coordenadas, altitude, precisão, fuso, criação, modificação, modelo e software.
3. Converta coordenadas sem substituir o valor original.
4. Compare metadados globais, por stream e por frame quando disponíveis.

## Validação cruzada

- altitude declarada versus relevo;
- fuso e horário versus local e estação;
- modelo/software versus data de gravação;
- coordenadas versus elementos visuais e topografia;
- data de criação da mídia versus data de edição do contêiner.

## Regra de decisão

Metadado isolado é **pista**, não conclusão. Uma coordenada contradita por altitude, fuso ou
imagem deve ser marcada como possível isca. Priorize combinações consistentes de pelo menos
dois sinais independentes.

## Saída

Liste valores brutos, conversões, inconsistências, fontes cartográficas consultadas e confiança.
Se a tarefa exigir nome de local, mantenha a grafia da fonte e aplique o formato de flag só no final.

