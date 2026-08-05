---
type: "Changelog"
title: "Histórico da documentação"
description: "Registro datado de mudanças estruturais na documentação Diátaxis do PLEIADES Harness."
tags: ["log", "okf", "diataxis"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "index"
---

# Histórico da documentação

Nome reservado pelo OKF para o histórico datado de mudanças do bundle. Registrar aqui
apenas mudanças **estruturais** (páginas criadas, movidas, fundidas, removidas) e
decisões de arquitetura de informação — não revisões de texto.

## 2026-08-05 — percurso e referência de skills

- Criados [Sua primeira skill](tutoriais/primeira-skill.md), [Criar e instalar uma skill](guias/autoria-de-recursos/criar-skill.md) e a referência [`SKILL.md` — pacote de skill](referencia/formatos-de-pacote/skill-md.md).
- A explicação [Recursos: skills, ferramentas e applets](explicacao/recursos-skills-ferramentas-applets.md) deixou de ser ficha de escopo e passou a documentar ativação, carregamento progressivo, isolamento e limites por rota.
- Adicionado o pacote demonstrativo `docs/examples/skills/resumo-decisao/` e ligados os novos conteúdos aos índices de Tutoriais, Guias e Referência.

## 2026-08-05 — provedores OpenAI-compat

- Criada a ficha de escopo [Conectar um provedor compatível com a API OpenAI](guias/instalacao-e-conexao/conectar-provedor-openai-compat.md), ligada ao índice de instalação e conexão.
- Mantida a arquitetura existente: a nova capacidade entrou como guia da situação “instalação e conexão”; contratos, UI, persistência, diagnóstico do Pi e modelo de sigilo foram incorporados às fichas de Referência e Explicação já existentes, sem criar uma seção temática paralela.

## 2026-08-03 — proposta inicial

- Criada a pasta `docs/diataxis/` com a estrutura de quatro seções do Diátaxis.
- Escritas as páginas-índice (raiz, seções e grupos) e a explicação
  [Arquitetura desta documentação](explicacao/arquitetura-desta-documentacao.md), que
  registra a decisão sobre o problema bidimensional (Diátaxis no primeiro nível;
  público como segundo nível apenas em Guias).
- Páginas-folha criadas como **fichas de escopo** (pergunta que respondem, conteúdo
  esperado, fontes no repositório, critérios de pronto), a serem substituídas pelo texto
  final página a página.
- Adotadas as convenções OKF descritas em [index.md](index.md), tornando a pasta
  registrável como wiki de projeto pela F3.
- Validada com `validar_wiki_okf` em modo `estrutura`: 64 arquivos, 0 erros, 0 avisos,
  0 links quebrados, 0 páginas órfãs. Os achados do modo `completo` estão analisados em
  [Arquitetura desta documentação](explicacao/arquitetura-desta-documentacao.md) §5.
