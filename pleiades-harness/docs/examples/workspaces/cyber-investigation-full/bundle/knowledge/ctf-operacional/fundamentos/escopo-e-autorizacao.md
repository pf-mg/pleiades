---
type: pop
title: "POP 01 — Escopo e autorização"
description: "Determina se uma atividade cyber pode ser executada, quais alvos e técnicas estão autorizados e quando parar."
tags: [autorização, escopo, segurança, ctf]
timestamp: 2026-08-09T00:00:00Z
---

# POP 01 — Escopo e autorização

## Objetivo

Impedir que um exercício de aprendizagem se transforme em acesso indevido, indisponibilidade
ou exposição de dados.

## Condições de entrada

Pelo menos uma deve ser verdadeira:

- o artefato foi fornecido por uma plataforma CTF para aquele desafio;
- o sistema pertence ao operador e foi isolado para laboratório;
- existe autorização escrita que identifica alvo, janela, técnicas e responsáveis.

Ausência de uma dessas condições significa **não executar** ações contra o alvo. Ainda é
permitido estudar material local e documentação pública sem interagir com o sistema.

## Registrar antes de começar

1. origem do artefato ou alvo;
2. quem autorizou e por qual canal;
3. período e limites técnicos;
4. ações proibidas, como negação de serviço, persistência ou acesso a terceiros;
5. destino permitido para dados e resultados.

## Regras específicas

- **Enumeração web:** limite host, caminho, taxa, concorrência e lista de palavras.
- **Senhas:** somente contêiner/arquivo fornecido ou credencial de laboratório; não reutilize
  a senha encontrada em outro serviço.
- **Blockchain e OSINT:** use dados públicos; não atribua identidade apenas por proximidade
  transacional.
- **Malware:** não execute amostras. A base cobre apenas triagem estática.

## Critérios de parada

Pare se aparecer dado pessoal inesperado, infraestrutura fora do escopo, degradação do alvo,
necessidade de evasão, ou dúvida sobre a autorização. Preserve o estado e escale ao responsável.

Próximo passo: [evidência e registro](evidencia-e-registro.md).

