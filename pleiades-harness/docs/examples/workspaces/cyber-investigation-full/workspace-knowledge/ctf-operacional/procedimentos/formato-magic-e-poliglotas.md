---
type: pop
title: "POP 06 — Formato real, magic bytes e arquivos políglotas"
description: "Detecta extensão enganosa, cabeçalho alterado, conteúdo anexado e estruturas concorrentes sem executar o arquivo."
tags: [magic-bytes, políglota, carving, binwalk, arquivo]
timestamp: 2026-08-09T00:00:00Z
---

# POP 06 — Formato real, magic bytes e arquivos políglotas

## Procedimento

1. Trabalhe numa cópia e registre o hash do original.
2. Compare extensão, magic bytes, MIME inferido e parser especializado.
3. Procure assinaturas conhecidas fora do offset zero e dados após o marcador lógico de fim.
4. Inspecione estrutura: seções, chunks, atoms, entradas de arquivo e offsets.
5. Faça carving para `derived/`, registrando offset inicial, tamanho e hash do derivado.
6. Se for necessário reparar cabeçalho, altere somente a cópia, registre bytes antigos e novos
   e valide em dois parsers independentes.

## Interpretação

- Assinatura fora do início pode ser conteúdo embutido ou falso positivo em dados comprimidos.
- Extensão divergente pode ser erro, disfarce ou arquivo políglota.
- `strings` revela pistas, mas não substitui parser estrutural.
- Entropia alta não justifica carving indiscriminado.

## Saída

Informe tipo declarado, tipo observado, evidências estruturais, offsets, alterações realizadas
e nível de confiança. Encaminhe imagens ao POP de [esteganografia](esteganografia-em-imagens.md)
e mídia ao de [metadados](metadados-e-geolocalizacao.md).

