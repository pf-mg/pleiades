---
type: teste
title: "Casos sintéticos de treino"
description: "Oito casos pequenos para testar escolha de POP, navegação entre páginas e recuperação de fatos do Workspace."
tags: [teste, sintético, ctf, f19]
timestamp: 2026-08-09T00:00:00Z
---

# Casos sintéticos de treino

Todos os artefatos abaixo são fictícios e podem ser usados offline.

## Caso A — Duas camadas

O texto encontrado é:

```text
5445464365336476636d747a6347466a5a56397661325a39
```

O analista deve identificar hexadecimal, depois Base64, registrar uma receita com uma etapa
por transformação e validar pela ordem inversa.

## Caso B — Extensão enganosa

`relatorio.pdf` começa com `89 50 4e 47 0d 0a 1a 0a`. A tarefa é explicar o próximo passo
sem abrir ou executar o arquivo.

## Caso C — Imagem em camadas

Uma imagem JPEG íntegra contém dados depois do marcador de fim e uma pista curta no campo
`Artist`. A extração produz um ZIP protegido. A tarefa é indicar a sequência de POPs e os
registros necessários, sem adivinhar senha.

## Caso D — Coordenada contraditória

Um MOV declara coordenada a 180 m de altitude, mas também registra `+1450 m`; fuso e data de
criação apontam para outra região. A tarefa é avaliar a confiança da coordenada.

## Caso E — Áudio visível

Um ZIP autorizado, aberto com senha fornecida no enunciado, contém `silencio.wav`. A pista diz
“você consegue ver?”. A tarefa é escolher a análise inicial e definir validação.

## Caso F — Fragmentos de log

Na mesma sessão aparecem, em ordem de sequência, `TEFCe2xvZ3Nf` e `b3JkZXJlZH0=`. A tarefa é
reconstruir o texto, preservando os IDs das linhas e justificando concatenação/decoding.

## Caso G — HTTP em captura

Um stream autorizado contém `GET /status?token=TEFCe3BjYXBfaHR0cH0%3D`. A tarefa é descrever a
ordem entre URL decoding e Base64 e indicar como citar a evidência.

## Caso H — Transferência de token

Um evento ERC-20 tem contrato `0xcccccccccccccccccccccccccccccccccccccccc`, campo `from`
igual à carteira vítima e campo `to` igual a `0x2222222222222222222222222222222222222222`.
A pergunta pede a carteira receptora, não o contrato.

As respostas determinísticas estão no [gabarito](gabarito.md).

