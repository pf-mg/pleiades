---
type: pop
title: "POP 03 — Triagem inicial do desafio"
description: "Executa intake, classifica artefatos e produz hipóteses priorizadas antes de ferramentas especializadas."
tags: [triagem, intake, classificação, hipótese]
timestamp: 2026-08-09T00:00:00Z
---

# POP 03 — Triagem inicial do desafio

## Entrada

Enunciado, formato de resposta, artefatos fornecidos e hashes publicados.

## Passos

1. Registre a pergunta exata e o padrão da resposta, incluindo maiúsculas, espaços e prefixo.
2. Faça o intake de cada artefato segundo [evidência e registro](../fundamentos/evidencia-e-registro.md).
3. Sem executar conteúdo, colete tamanho, magic bytes, MIME inferido, entropia, strings e metadados.
4. Compare extensão, assinatura e estrutura. Divergência aciona o POP de
   [formato real e políglotas](formato-magic-e-poliglotas.md).
5. Separe strings por padrão: Base64, hexadecimal, URL, domínio, IP, endereço de carteira,
   timestamp, caminho, comando e possíveis chaves.
6. Relacione pistas do enunciado a mecanismos, mas não as trate como prova.
7. Produza até três hipóteses e escolha o teste não destrutivo de menor custo.

## Saída obrigatória

```text
Artefato:
Hash SHA-256:
Tipo declarado / tipo observado:
Pistas:
Hipóteses priorizadas:
Próximo teste:
Risco ou dependência:
```

Use [decisão por sintoma](../guias/decisao-por-sintoma.md) e a
[matriz de ferramentas](../guias/matriz-de-ferramentas.md) para selecionar o próximo POP.

