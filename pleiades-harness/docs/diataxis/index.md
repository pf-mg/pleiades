---
type: "Index"
title: "Documentação do PLEIADES Desktop"
description: "Página inicial da documentação do PLEIADES Desktop, organizada segundo o Diátaxis: tutoriais, guias, referência e explicação."
tags: ["pleiades-harness", "diataxis", "documentacao", "okf"]
timestamp: "2026-08-05T00:00:00-03:00"
okf_version: "0.1"
diataxis: "index"
---

# Documentação do PLEIADES Desktop

O PLEIADES Desktop é o aplicativo desktop (Electron + React + TypeScript) que dá uma
interface governada a modelos de linguagem: conversa unificada, projetos como pastas,
caminhos de inferência explícitos, aprovação de edições, skills e ferramentas locais e
base de conhecimento em Markdown — funcionando offline quando o modelo é local.

Esta pasta é uma **proposta de documentação de produto** construída segundo o
[Diátaxis](https://diataxis.fr/). Ela não substitui as especificações de engenharia que
vivem em `docs/*.md`: aquelas são o registro de decisões do projeto; esta é a
documentação para quem **usa**, **estende**, **administra** e **mantém** o produto. A
relação entre as duas está explicada em
[Arquitetura desta documentação](explicacao/arquitetura-desta-documentacao.md).

> **Estado:** esqueleto proposto. As páginas-índice (esta e as das seções) estão
> escritas; as páginas-folha são **fichas de escopo** — dizem o que a página deve
> responder, o que não deve conter e onde estão as fontes no repositório. Ver
> [log.md](log.md).

## Quatro necessidades, quatro seções

### [Tutoriais](tutoriais/index.md)

Para aprender fazendo, na primeira vez. Percursos guiados, do zero a um resultado
visível: a primeira conversa governada, o primeiro projeto com wiki, a primeira skill e a
primeira ferramenta empacotada. São aulas — não servem para consulta.

### [Guias](guias/index.md)

Para resolver um problema concreto quando já se sabe o que se quer: instalar e conectar,
trabalhar no dia a dia, registrar conhecimento, criar recursos, administrar e contribuir.
Cada guia é uma receita com começo e fim.

### [Referência](referencia/index.md)

Para consultar a descrição exata de uma superfície: telas e ações, formato dos pacotes
(`tool.json`, protocolo de execução, bridge de applets), contratos de dados, variáveis de
ambiente e arquivos em disco. Descreve a máquina, não ensina a usá-la.

### [Explicação](explicacao/index.md)

Para entender por que o produto é assim: caminhos de inferência e sigilo, permission
gates e auditoria, conhecimento OKF em vez de RAG ingênuo, o papel do Pi embutido,
pacotes de domínio. É onde as decisões ganham contexto.

## Como esta documentação está organizada

A divisão de primeiro nível é a do Diátaxis. O **segundo nível existe apenas onde a lista
ficaria longa demais** — em Guias (agrupado por situação e por quem tem o problema) e em
Referência (agrupado por superfície). Tutoriais e Explicação são listas curtas e planas.

O harness tem quatro públicos muito diferentes — perito/usuário técnico, autor de
recursos, administrador institucional e contribuidor do código. Esse é o "problema
bidimensional" que o Diátaxis descreve quando sua estrutura encontra outra. A decisão de
resolvê-lo **dentro** das seções, e não acima delas, está justificada em
[Arquitetura desta documentação](explicacao/arquitetura-desta-documentacao.md).

## Convenções OKF

Esta pasta é, ao mesmo tempo, documentação para humanos e um **bundle OKF** válido —
pronto para ser registrado como wiki de projeto no próprio harness (F3):

- todo arquivo tem frontmatter YAML com `type` (obrigatório no OKF) mais `title`,
  `description`, `tags` e `timestamp`;
- a chave customizada `diataxis` carrega a categoria Diátaxis da página
  (`tutorial`, `how-to`, `reference`, `explanation`, `index`), e `audiencia` diz para
  quem ela é;
- todo diretório tem `index.md` como sumário (*progressive disclosure*);
- [log.md](log.md) registra o histórico de mudanças;
- links internos são Markdown relativos — são as arestas do grafo de conhecimento.

Para validar: `Valide a wiki em pleiades-harness/docs/diataxis` (ferramenta
`validar_wiki_okf`).
