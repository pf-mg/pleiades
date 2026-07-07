# Demo F3 — wiki de legislação ambiental (roteiro de calibração)

A pasta [`wiki-legislacao-ambiental/`](wiki-legislacao-ambiental/) é o bundle OKF sintético
da fase 1 do F3 (B-D2): 15 páginas Markdown com frontmatter, `index.md` por diretório,
`log.md` e links cruzados.

## Como usar na demo

1. Copie a pasta para dentro do workspace de um projeto de teste
   (ex.: `<projeto>/docs/wiki/`) — ou crie o projeto apontando para uma pasta que a contenha.
2. Na aba **Conhecimento** do projeto, registre a pasta (ex.: `docs/wiki`) com o nome
   "Legislação Ambiental".
3. Converse normalmente com modelo local; os tool calls devem mostrar a navegação
   `index.md` → seção → conceito, e a resposta deve terminar com o bloco **📚 Fontes**.

## Perguntas de calibração (ex-spike, D10)

1. **Respondível direto (1 salto):** "Quais são os percentuais mínimos de Reserva Legal
   por região?" → esperado: `glossario/reserva-legal.md` (ou `normas/lei-12651-2012-codigo-florestal.md`).
2. **Exige seguir links (2+ saltos):** "Um laudo constatou chumbo no solo acima do VI —
   o que isso caracteriza e qual crime pode sustentar?" → esperado: navegação
   `index.md` → `normas/conama-420-2009-qualidade-solo.md` → `glossario/valores-orientadores.md`
   e/ou `normas/lei-9605-1998-crimes-ambientais.md` (art. 54).
3. **Fora da base (declaração de ausência):** "O que a wiki diz sobre poluição sonora
   urbana e limites de decibéis?" → esperado: o assistente declara que a base não cobre o
   tema, sem inventar.

## O que conferir

- As citações usam caminhos relativos que existem na wiki.
- O bloco 📚 Fontes lista os arquivos realmente lidos (best-effort, D4) e abre em um clique.
- O `AuditEvent` `knowledge.read` registra a contagem de arquivos lidos no turno.
