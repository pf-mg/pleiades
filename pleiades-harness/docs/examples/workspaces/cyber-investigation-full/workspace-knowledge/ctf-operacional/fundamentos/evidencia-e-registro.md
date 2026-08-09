---
type: pop
title: "POP 02 — Evidência e registro reproduzível"
description: "Preserva o artefato original e mantém um diário mínimo de hashes, comandos, receitas, saídas e interpretações."
tags: [evidência, hash, cadeia-de-custódia, reprodutibilidade]
timestamp: 2026-08-09T00:00:00Z
---

# POP 02 — Evidência e registro reproduzível

## Estrutura mínima

- `evidence/`: originais, somente leitura sempre que possível;
- `derived/`: cópias transformadas e extrações;
- `tool-runs/`: parâmetros, receitas e saídas completas;
- `findings/`: achados com nível de confiança;
- `reports/`: síntese final.

## Intake

1. Atribua um identificador estável ao artefato.
2. Registre nome, tamanho, origem, horário e hashes SHA-256 e, se fornecido pelo desafio, MD5.
3. Copie para `derived/` antes de editar cabeçalho, descompactar ou converter.
4. Anote versão da ferramenta, parâmetros, horário, arquivo de entrada e arquivo de saída.
5. Calcule o hash de cada derivado importante.

MD5 pode servir para conferir o identificador publicado pelo desafio, mas SHA-256 deve ser o
hash de integridade operacional.

## Registro de cada teste

Use quatro campos:

| Campo | Conteúdo |
|---|---|
| Observação | O que os bytes ou a ferramenta mostraram |
| Hipótese | Explicação provisória e refutável |
| Teste | Comando, receita ou inspeção usada |
| Resultado | Saída e efeito sobre a hipótese |

Não reescreva uma tentativa malsucedida como se nunca tivesse existido. Marque-a como
refutada e explique por quê; isso evita repetir caminhos e ajuda a reconhecer pistas falsas.

## Saída

O resultado é reproduzível quando outra pessoa consegue refazer a sequência usando os
originais, versões e parâmetros registrados. Veja [registro e reporte](../procedimentos/registro-e-reporte.md).

