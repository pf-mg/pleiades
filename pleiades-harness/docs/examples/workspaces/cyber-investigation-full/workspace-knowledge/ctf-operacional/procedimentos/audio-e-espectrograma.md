---
type: pop
title: "POP 10 — Áudio e espectrograma"
description: "Inspeciona áudio por metadados, canais, espectrograma e padrões temporais sem alterar o original."
tags: [áudio, wav, espectrograma, ffmpeg, esteganografia]
timestamp: 2026-08-09T00:00:00Z
---

# POP 10 — Áudio e espectrograma

## Procedimento

1. Identifique contêiner, codec, taxa de amostragem, canais, duração e metadados.
2. Escute somente se a política do laboratório permitir e em volume seguro; preserve o original.
3. Gere espectrogramas com resoluções e escalas documentadas. Não substitua o áudio pela imagem gerada.
4. Compare canais esquerdo/direito, fase e regiões silenciosas.
5. Procure texto ou formas intencionais no espectrograma, além de padrões como tons repetidos.
6. Se transformar velocidade, inverter ou separar canais, salve cada derivado com parâmetros e hash.
7. Valide qualquer leitura visual por outra pessoa ou por repetição em configuração diferente.

## Exemplo de transformação documentada

Uma execução típica registra filtro, dimensão, legenda, entrada e saída; o nome da ferramenta
sozinho não torna a análise reproduzível.

## Armadilhas

Compressão, ruído e resolução podem criar formas aparentes. Uma mensagem deve ser estável em
mais de uma renderização e coerente com o desafio.

