---
type: metodologia
title: "Método investigativo orientado por hipóteses"
description: "Organiza pistas, hipóteses e testes por custo e poder discriminatório, reduzindo tentativas aleatórias."
tags: [hipótese, método, validação, confiança]
timestamp: 2026-08-09T00:00:00Z
---

# Método investigativo orientado por hipóteses

## Ciclo

1. **Descrever sem interpretar:** tamanho, caracteres, magic bytes, metadados, protocolos.
2. **Gerar poucas hipóteses:** no máximo três caminhos concorrentes por rodada.
3. **Ordenar testes:** primeiro os baratos, offline, não destrutivos e mais discriminatórios.
4. **Atualizar confiança:** confirmada, compatível, inconclusiva ou refutada.
5. **Validar por segundo sinal:** transformação inversa, checksum, estrutura ou coerência contextual.

## Heurísticas úteis

- Aparência não define formato; cabeçalho, estrutura interna e ferramenta independente pesam mais.
- Entropia alta pode indicar compressão ou codificação, não apenas criptografia.
- String com alfabeto restrito e comprimento característico é pista de encoding, não prova.
- Metadado isolado pode ser fabricado; compare timestamps, fuso, altitude, modelo e conteúdo visual.
- Em desafios encadeados, uma saída pode ser chave, IV, senha, nome de arquivo ou instrução para
  a próxima camada.

## Critério de conclusão

Uma flag ou resposta deve obedecer ao formato pedido, resultar de uma cadeia documentada e
ser coerente com o enunciado. Se só um desses elementos estiver presente, trate como hipótese.

Use o [mapa de decisão](../guias/decisao-por-sintoma.md) para escolher o POP seguinte.

