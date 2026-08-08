# validar_wiki_okf — ferramenta de exemplo (F7)

Ferramenta de referência para o motor de ferramentas do harness (`feature-f7-ferramentas.md`).
Ela audita uma pasta Markdown/OKF dentro do workspace e aponta problemas estruturais,
links internos quebrados, páginas órfãs, títulos duplicados e sinais simples de prompt
injection em conteúdo Markdown.

A ferramenta é somente leitura: não modifica arquivos, não usa rede e não executa
comandos externos.

## Instalação no app

1. Abra a view **Skills & Ferramentas**.
2. Entre na aba **Ferramentas**.
3. Clique em **Instalar ferramenta...**.
4. Selecione a pasta `validar_wiki_okf`.

## Exemplo de uso

Pergunte ao assistente:

> Valide a wiki em `pleiades-harness/docs/examples/wiki-legislacao-ambiental`.

## Requisitos

- `python3` disponível no `PATH`.

## Limitações

- O frontmatter YAML é analisado de forma simples, sem parser YAML completo.
- O scanner de prompt injection é heurístico e conservador; ele pode gerar falsos
  positivos ou deixar passar textos mais sutis.
- A ferramenta não modifica arquivos e não sugere correções automáticas.
