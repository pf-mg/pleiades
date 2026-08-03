---
type: "Explanation"
title: "Arquitetura desta documentação"
description: "Por que a documentação do PLEIADES Harness está organizada assim: aplicação do Diátaxis, tratamento do problema bidimensional dos quatro públicos e compatibilidade com o OKF."
tags: ["diataxis", "arquitetura-da-informacao", "okf", "decisao"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "explanation"
---

# Arquitetura desta documentação

Esta página explica as decisões de arquitetura de informação desta pasta. Ela não ensina
a escrever documentação nem descreve o produto — é o registro de *por que* as outras
páginas estão onde estão.

## 1. Por que Diátaxis

O harness já tem muita documentação: mais de trinta arquivos em `docs/`, alguns com mais
de mil linhas. O problema não é volume, é **gênero**. Praticamente tudo o que existe é
documento de projeto — especificação de feature, spike, análise de alternativa, apêndice
de revisão. São excelentes no que fazem: registram decisões com data, alternativa
descartada e questão em aberto.

Mas nenhum deles responde à pergunta de quem chega: *como eu faço isto?* Um perito que
precisa registrar uma wiki hoje tem de ler a `feature-f3-conhecimento-local-okf.md` —
1.455 linhas, cinco apêndices, contratos `zod`, histórico de correções — para extrair
cinco passos de interface. A informação existe; a **forma** está errada para o uso.

O Diátaxis parte de uma observação simples: existem quatro necessidades distintas
(aprender, resolver, consultar, entender), elas nunca são bem atendidas pelo mesmo texto,
e a documentação deve se organizar em torno delas. É exatamente o diagnóstico do caso.

## 2. A estrutura escolhida

```text
docs/diataxis/
  index.md                  <- página inicial
  log.md                    <- histórico (OKF)
  tutoriais/                <- 3 percursos
  guias/                    <- 6 grupos, ~24 receitas
  referencia/               <- 4 superfícies, ~13 páginas
  explicacao/               <- 8 discussões
```

O primeiro nível é o do Diátaxis. O **segundo nível existe apenas onde a lista ficaria
longa demais** — a orientação do Diátaxis sobre hierarquias complexas é explícita quanto a
isso: listas com mais de sete itens são difíceis de ler, e a saída é agrupar, não
alfabetar. Guias tem seis grupos; Referência tem quatro; Tutoriais e Explicação são planos
porque cabem numa lista curta.

Toda página-índice **introduz** o que contém, com texto e subtítulos, em vez de apresentar
uma lista nua. É a diferença entre um sumário e uma porta de entrada.

## 3. O problema bidimensional: quatro públicos

Aqui está a decisão difícil. O Diátaxis descreve o caso em que sua estrutura encontra
**outra** estrutura — tipicamente áreas temáticas ou públicos muito distintos — e usa o
exemplo de um produto usado em terra, no mar e no ar, onde quem usa em terra dificilmente
usará no mar.

O harness tem esse eixo, e ele é forte. Os requisitos (v3b §4) reconhecem quatro personas:

| Público | O produto, para ele, é… |
|---|---|
| Perito / usuário técnico (persona líder) | um aplicativo de conversa governada sobre os próprios arquivos |
| Autor de recursos | um formato de pacote e um protocolo de execução |
| Administrador institucional | uma política de modelos, gates e trilha de auditoria |
| Contribuidor do código | um monorepo TypeScript com uma cadeia de camadas |

Não é pouca coisa: para o autor de recursos, "o produto" é `tool.json` e stdin/stdout —
vocabulário que o perito nunca precisará ver. As duas organizações possíveis são as que o
Diátaxis apresenta:

**(a) Público no primeiro nível** — `usuario/{tutorial,guias,referencia,explicacao}`,
`autor/{...}`, `admin/{...}`, `contribuidor/{...}`.

**(b) Diátaxis no primeiro nível**, com o público aparecendo abaixo, onde importa.

**A decisão foi (b)**, por três razões concretas — e a orientação do próprio Diátaxis é a
de perguntar como o usuário vê o produto, não de aplicar um esquema:

1. **A camada conceitual é genuinamente compartilhada.** Sigilo, caminhos de inferência,
   permission gates e prompt injection são *a mesma história* para os quatro públicos. O
   administrador que define política precisa do modelo mental que o perito usa na
   conversa; o autor de ferramenta precisa entender o gate que sua ferramenta vai
   disparar. Na opção (a), essa discussão seria escrita quatro vezes e divergiria — e
   documentação de governança que diverge é pior do que documentação ausente.
2. **A referência se divide por superfície, não por público.** `tool.json` é consultado
   pelo autor que escreve o manifesto, pelo administrador que revisa um pacote de
   terceiro e pelo contribuidor que altera o parser. Uma página só, num lugar só.
3. **A fronteira entre os públicos é porosa por desenho.** A F12 (importação de CLIs)
   existe justamente para que o próprio perito transforme um binário que ele já usa em
   ferramenta governada, sem virar programador. Separar "usuário" de "autor" no topo
   criaria uma parede onde o produto quer uma rampa.

Onde o eixo do público realmente pesa — os guias — ele aparece: `guias/autoria-de-recursos/`
e `guias/contribuicao/` são caminhos que um perito nunca precisa abrir, e estão claramente
rotulados como tais. É o arranjo que o Diátaxis sugere ao dizer que se pode ser mais livre
com a estrutura em algumas partes e separar completamente em outras.

**Quando revisitar esta decisão.** Se surgir uma *edição* do produto no sentido de
`pacotes-de-dominio-e-edicoes.md` — PLEIADES Cyber com onboarding, branding e navegação
próprios —, o eixo do domínio pode passar a valer mais do que o do público, e a opção (a)
volta à mesa, com o domínio no lugar do público. Documentação deve ser tão complexa quanto
precisa ser; só não antes de precisar.

## 4. O que ficou fora, deliberadamente

**As especificações continuam em `docs/*.md`.** Não foram movidas nem convertidas. Um
documento como a F8 (prompt injection) é registro de decisão com data, modelo de ameaça,
alternativa descartada e questão em aberto — o gênero de um ADR, que o Diátaxis não
pretende cobrir e que perde valor se for espremido em quatro caixas. A relação entre os
dois acervos é de **fonte e produto**: cada página-folha desta pasta declara de quais
specs foi derivada, e as páginas de explicação linkam para elas quando o leitor quiser o
histórico completo.

Consequência aceita: existe duplicação conceitual entre uma explicação daqui e a seção
"Motivação" da spec correspondente. É duplicação de *narrativa*, não de fato — e o custo
de mantê-las alinhadas é menor do que o de ter um único texto que não serve bem a
nenhum dos dois usos.

**O `README.md` não foi tocado.** Ele hoje faz o trabalho de porta de entrada do
repositório. A proposta é que, quando esta pasta amadurecer, o README encolha para
identificação + "comece por aqui" apontando para [index.md](../index.md), e que os
comandos migrem para [Comandos npm](../referencia/operacao/comandos-npm.md).

## 5. Compatibilidade com a gestão do conhecimento do próprio harness

Esta pasta foi escrita para ser, ao mesmo tempo, documentação para humanos e um **bundle
OKF válido** — registrável como wiki de projeto pela F3. Não é acaso: é o melhor teste
disponível da funcionalidade, feito com o acervo que a equipe mais consulta.

### O que já está satisfeito

| Exigência do OKF / da F3 | Como esta pasta atende |
|---|---|
| Frontmatter YAML com `type` obrigatório | toda página tem `type` |
| `title`, `description`, `tags`, `timestamp` recomendados | presentes em todas |
| `index.md` por diretório (*progressive disclosure*) | um em cada nível |
| `log.md` reservado para histórico | [log.md](../log.md) |
| Links internos Markdown = arestas do grafo | navegação relativa em todas as páginas |
| Nenhuma página órfã (alcançável desde a raiz) | cada índice linka todos os seus filhos |
| Wiki em subpasta do workspace | `docs/diataxis/` é subpasta do projeto |
| Sumário detectável (`OKF_ENTRY_CANDIDATES`) | `index.md` na raiz do bundle |

Basta registrar `docs/diataxis` como wiki do projeto para que as conversas passem a
consultá-la, com bloco 📚 Fontes citando caminhos relativos que existem e abrem no leitor
Markdown embutido.

### As duas convenções que precisam conviver

O `type` do OKF descreve a **natureza do conceito**; a categoria do Diátaxis descreve a
**necessidade do leitor**. São eixos diferentes, e não há conflito em carregar os dois: o
OKF permite chaves customizadas e manda os consumidores ignorarem o que não conhecem.
Adotou-se:

- `type`: `Tutorial`, `How-to Guide`, `Reference`, `Explanation`, `Index`, `Changelog`;
- `diataxis`: a mesma categoria em minúsculas, como chave explícita e estável para
  filtros e ferramentas;
- `audiencia`: chave customizada, presente onde a página serve a um público específico.

Manter `type` alinhado com a categoria Diátaxis é a escolha mais simples aqui, porque
nesta pasta o "conceito" de cada página *é* a sua função documental. Numa wiki de domínio
— normas, procedimentos, laudos — os dois eixos se separariam de vez, e aí `type` seguiria
o vocabulário do domínio e `diataxis` continuaria a marcar a função.

### A fricção real

Há uma incompatibilidade honesta, e é de **granularidade**, não de formato.

O OKF supõe *um arquivo, um conceito*: páginas atômicas, densas, altamente linkadas, boas
como unidade de recuperação para um agente. O Diátaxis produz isso naturalmente em
Referência e Explicação — cada página é um conceito fechado. Mas **um tutorial é o
oposto**: uma narrativa longa, sequencial, cheia de estado intermediário, cujo valor está
justamente em não ser fatiável. Recuperado fora de ordem, um passo de tutorial é ruído; um
agente que cite "passo 4 do tutorial" como fonte de uma afirmação está citando mal.

Três consequências práticas:

1. **A navegação agêntica deve priorizar `referencia/` e `explicacao/`.** Vale ajustar o
   texto de `buildOkfNavigationInstructions` (ou o `index.md` desta pasta, que é o que o
   agente lê primeiro) para dizer isso explicitamente. O `index.md` raiz já descreve a
   função de cada seção — o que é, por si, uma dica forte.
2. **Guias longos merecem ser quebrados por objetivo**, um arquivo por receita — que é
   também o que o Diátaxis recomenda por motivos humanos. Aqui as duas disciplinas
   convergem, e é por isso que os guias estão em ~24 arquivos curtos e não em seis
   arquivos grandes.
3. **Registrar `docs/` inteiro seria um erro.** A F3 permite (e a UI apenas sugere uma
   subpasta), mas as specs vizinhas não têm frontmatter, não formam grafo e responderiam a
   perguntas com decisões revogadas. Registre `docs/diataxis`. Se o histórico de decisões
   precisar ser consultável pelo agente algum dia, ele deve virar um **segundo bundle**,
   com `type: "Design Record"` e uma página de índice própria — separado, porque o agente
   precisa saber que ali fala o passado, não o produto atual.

### Verificação — e o que ela já revelou

A ferramenta `validar_wiki_okf` (exemplo em `docs/examples/tools/`) cobre exatamente as
regras acima: `index.md` na raiz, frontmatter delimitado, `type` obrigatório, chaves
recomendadas, links internos quebrados, páginas órfãs e títulos duplicados. Rodá-la sobre
esta pasta é o teste de regressão da estrutura:

> Valide a wiki em `pleiades-harness/docs/diataxis`.

Na criação desta pasta (64 arquivos), o modo `estrutura` fecha limpo: **0 erros, 0 avisos,
0 links quebrados, 0 páginas órfãs**. O modo `completo` acrescenta 14 avisos, e os dois
tipos de achado merecem registro porque não são defeitos desta pasta — são limites
conhecidos do validador diante de documentação técnica:

- **Menções a segredo, token, credencial e API key** disparam `secret_exfiltration` nas
  páginas que *documentam* o cofre de segredos e a conexão ao servidor. O scanner é
  heurístico e conservador por desenho; para um bundle de documentação, o modo
  `estrutura` é o apropriado, e o modo `completo` só faz sentido em acervos de origem
  não confiável — que é para o que ele foi feito.
- **Mostrar a sintaxe de wikilink literalmente** faz o validador tentar resolvê-la como
  link e reportar `broken_wikilink`, mesmo dentro de crases. É um falso positivo real:
  documentação sobre Obsidian precisa exibir a sintaxe do Obsidian. Vale considerar
  ignorar wikilinks dentro de trechos de código no validador.

O que essa distinção mostra é que os dois papéis do bundle — acervo confiável do time e
conteúdo a ser escaneado — não são o mesmo, e a escolha do modo de validação é a forma
de dizer qual deles se está exercendo.

## 6. Como continuar

O Diátaxis é explícito ao dizer que não se deve tratá-lo como um plano a executar de uma
vez: escolha uma página, avalie-a contra o critério da sua categoria, faça uma melhoria,
publique. O esqueleto desta pasta existe para tornar essa pergunta fácil — "de que tipo é
esta página?" já está respondida pelo diretório em que ela está.

A ordem sugerida segue o retorno por esforço: **Referência** primeiro (é o que mais falta
e o que menos envelhece), depois os **Guias** de trabalho cotidiano e conhecimento (a
dor imediata), depois a **Explicação** (em boa parte, destilação das specs existentes) e
por último os **Tutoriais**, que só valem a pena quando o produto para de mudar de forma
debaixo deles.
