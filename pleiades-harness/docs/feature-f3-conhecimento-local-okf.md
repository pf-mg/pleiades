# F3 — Base de conhecimento local (OKF-first, embeddings como aceleração opcional)

**Status:** Proposta para detalhamento — **repensada sobre o padrão OKF**
**Data:** 2026-07-03
**Ordem de implementação:** 6 de 7
**Requisitos relacionados:** RF-010 (workspaces), RF-011 (menções), RF-016 (instruções), RF-017 (inferência)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`, `feature-f7-ferramentas.md`

**Referências externas:**
- [How the Open Knowledge Format can improve data sharing — Google Cloud Blog](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing)
- [Especificação e exemplos — GoogleCloudPlatform/knowledge-catalog (GitHub)](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)

---

## 1. Motivação e mudança de rumo

A proposta original era RAG clássico por embeddings. Foi **repensada** por dois motivos:

1. **RAG por embeddings só brilha em cenários específicos** — RAG agêntico (o modelo
   itera sobre os resultados) ou corpora cuja estrutura o indexador conhece
   profundamente. RAG "ingênuo" (chunk fixo + top-k) produz respostas tutti-frutti
   exatamente nos acervos que importam (legislação, laudos, manuais), além de trazer
   infraestrutura pesada (vetores, re-indexação, tuning de chunking).
2. **O Google lançou o OKF (Open Knowledge Format)**, padronizando a ideia de *LLM Wiki*
   de Andrej Karpathy: conhecimento como diretório de Markdown navegável por agentes.
   Karpathy: "LLMs não se entediam, não esquecem de atualizar uma referência cruzada e
   tocam 15 arquivos de uma vez" — LLMs tornam viável a manutenção de wikis que humanos
   abandonam.

**Insight central para o harness:** o Pi já é um motor agêntico com ferramentas de
leitura/navegação de arquivos. Consumir um bundle OKF é o que ele já sabe fazer —
**navegação agêntica é RAG agêntico com estrutura explícita**, sem vetor, sem índice,
sem infraestrutura. Embeddings viram camada de aceleração opcional, adicionada apenas
se/quando a navegação pura se mostrar insuficiente em acervos grandes.

## 2. O padrão OKF v0.1 (resumo do que interessa ao harness)

- **Bundle = diretório de arquivos Markdown.** Um arquivo = um conceito (tabela, norma,
  procedimento, runbook...); o caminho do arquivo é a identidade do conceito.
- **Frontmatter YAML** por arquivo: `type` (único obrigatório), e recomendados `title`,
  `description`, `resource` (URL canônica), `tags`, `timestamp` (ISO 8601). Chaves
  customizadas são permitidas; consumidores ignoram o que não conhecem.
- **Nomes reservados:** `index.md` (sumário do diretório — *progressive disclosure*) e
  `log.md` (histórico datado de mudanças).
- **Links Markdown internos = arestas dirigidas** → o bundle é um grafo de conhecimento
  navegável, mais rico que a hierarquia de pastas.
- **Padrão de consumo:** o agente começa no `index.md` raiz, lê o que precisa e segue
  links para aprofundar (progressive disclosure).
- **Formato, não plataforma:** só arquivos; versionável em Git; legível por humanos;
  independente de fornecedor. v0.1 é ponto de partida com evolução retrocompatível.

### Por que casa perfeitamente com o harness

| Propriedade OKF | Ativo existente no harness |
|---|---|
| Só arquivos Markdown | Workspaces + boundary enforcement + menções `@` |
| Consumo agêntico (ler/seguir links) | Pi embutido com tools de leitura |
| Versionável em Git | Integração Git por projeto (RF-010A) |
| Auditável (que arquivos foram lidos) | Tool calls visíveis + `AuditEvent` |
| Produzido por agente de enriquecimento | Pi pode **gerar** bundles localmente |
| Grafo navegável por humanos | Painel de arquivos existente |

## 3. Escopo

### Objetivos
1. **Registrar bundles OKF** por projeto (pasta no workspace ou pasta externa governada).
2. **Consumo:** turnos agênticos com instruções de navegação OKF + citação de fontes na
   resposta ("Fontes: arquivos lidos"). Chat simples recebe injeção do `index.md` raiz +
   conceitos relevantes.
3. **Validação:** linter OKF (frontmatter, links quebrados, órfãos, `index.md` ausente).
4. **Produção (o diferencial):** "Gerar wiki desta pasta" — agente de enriquecimento
   local que transforma uma pasta de documentos (PDF/DOCX/MD) em bundle OKF revisável.
5. **Fase opcional:** aceleração por embeddings locais para bundles grandes.

### Não objetivos
- Vetorização de todo o workspace (abandonado como abordagem primária).
- Sincronização/distribuição central de bundles (pós-MVP; PLEIADES Server).
- Editor visual de grafo (o visualizador HTML de referência do Google pode ser linkado;
  construir o nosso é fase futura).

## 4. Contratos e API (esboço)

```ts
export const KnowledgeBundle = z.object({
  bundle_id: z.string(),
  project_id: z.string().nullable(),   // null = bundle global (ex.: legislação comum)
  name: z.string(),
  root_path: z.string(),               // raiz do bundle (contém o index.md raiz)
  /** Bundle dentro do workspace ou pasta externa aprovada explicitamente. */
  location: z.enum(['workspace', 'external_approved']),
  doc_count: z.number().int().nonnegative().default(0),
  types_found: z.array(z.string()).default([]),     // valores de `type` encontrados
  validation: z.object({
    status: z.enum(['ok', 'warnings', 'errors', 'unvalidated']),
    issues: z.array(z.string()),
    validated_at: z.string().nullable(),
  }),
  registered_at: z.string(),
});

listKnowledgeBundles(projectId?: string): Promise<KnowledgeBundle[]>;
registerKnowledgeBundle(input: { project_id: string | null; root_path: string; name: string }): Promise<KnowledgeBundle>;
removeKnowledgeBundle(bundleId: string): Promise<void>;
validateKnowledgeBundle(bundleId: string): Promise<KnowledgeBundle>;  // roda o linter
/** Dispara o agente de enriquecimento (fase 3): pasta de docs → rascunho de bundle. */
generateKnowledgeBundle(input: { project_id: string; source_path: string; output_path: string }): Promise<void>;
```

`Persona.knowledge_bundle_ids` (reservado no F1) passa a funcionar: persona com bundles
associados os tem sempre disponíveis nas conversas.

## 5. Consumo

### 5.1 Turno agêntico (caminho principal)
- Ao iniciar turno numa sessão com bundles ativos, o harness injeta instruções de
  navegação (via mecanismo de instruções do F1/RF-016):

  > Você tem acesso a base(s) de conhecimento no formato OKF em `<caminhos>`. Para
  > responder perguntas sobre esse conteúdo: comece pelo `index.md` da raiz, siga os
  > links relevantes, leia apenas o necessário (progressive disclosure). Cite sempre os
  > arquivos usados. Se a resposta não estiver na base, diga explicitamente.

- Bundles `external_approved` fora do workspace: o registro do bundle é a aprovação de
  leitura (escopo estendido explícito, coerente com RF-011); escrita continua bloqueada.
- **Fontes na UI:** ao fim do turno, o harness deriva dos tool calls a lista de arquivos
  do bundle efetivamente lidos e renderiza um bloco "📚 Fontes" na resposta (clicável —
  reusa o realce de arquivos citados já existente). Isso dá o rigor de citação que o
  trabalho pericial exige, **de graça** (é só telemetria dos tool calls).

### 5.2 Chat simples (sem Pi)
- Injeção do `index.md` raiz + arquivos cujos `title`/`description`/`tags` (frontmatter)
  casem com a pergunta (matching lexical simples no MVP). Honesto sobre o limite: para
  perguntas profundas, a UI sugere "usar modo agêntico para navegar a base completa".

### 5.3 Ferramenta opcional (F7)
- `conhecimento_buscar { termo }`: grep estruturado sobre o bundle (frontmatter + corpo),
  retornando caminhos + trechos. Atalho que economiza passos de navegação em bundles
  grandes; construída como ferramenta do sistema sobre o motor F7.

## 6. Produção — agente de enriquecimento local (fase 3, o "killer feature")

Espelha o *enrichment agent* de referência do Google, porém local e pericial:

1. Usuário aponta uma pasta de origem (PDFs de legislação, laudos-modelo, manuais).
2. Job agêntico (Pi) com prompt de enriquecimento: para cada documento, extrair texto
   (ferramenta OCR/extração do F7 quando preciso), produzir um arquivo-conceito OKF
   (frontmatter `type`, `title`, `description`, `tags`, `resource` apontando o original)
   e manter `index.md` por diretório; segunda passada cria links cruzados entre conceitos.
3. Saída em pasta **de rascunho** no workspace; o usuário revisa via diff/Git antes de
   registrar como bundle oficial (nada vira "verdade" sem revisão humana — princípio
   pericial).
4. Atualização incremental: re-rodar sobre documentos novos/alterados; `log.md` registra
   as mudanças (convenção OKF).

Este job é longo → executa como turno agêntico com progresso visível (§12A.4) e, quando
o F6 existir, torna-se uma **automação** ("ao cair documento novo na pasta, atualizar a
wiki").

## 7. Fase opcional — aceleração por embeddings

Adicionar **somente se** a navegação agêntica se mostrar lenta/custosa em bundles
grandes (medir na prática — ver §9 fase 0):

- Indexar apenas `title + description + tags + primeiros N tokens` de cada conceito
  (não o corpo inteiro — o corpo é lido agenticamente depois).
- Embeddings via Ollama (modelos de embedding já são detectados pelo harness hoje;
  apenas filtrados do chat) em SQLite + `sqlite-vec`, sob `~/.pleiades/index/`.
- Uso: "localizador de porta de entrada" — a busca vetorial sugere por onde começar a
  navegação; a leitura continua agêntica e citável. Nunca cola chunks diretamente na
  resposta.
- Governança: em perfil `local_strict`, embeddings exclusivamente locais (nunca rota
  externa para indexação).

## 8. Governança e segurança

- Leitura restrita a workspace + bundles `external_approved` (aprovação explícita e
  auditada no registro).
- Rota não local + bundle ativo: a confirmação padrão de saída de conteúdo lista que
  trechos da base podem ser enviados ao provedor.
- `AuditEvent`: registro/remoção/validação de bundle, execução do enriquecimento,
  e (por turno) contagem de arquivos de bundle lidos.

## 9. Plano de implementação (fases)

0. **Spike de validação (antes de tudo):** montar à mão um bundle OKF pequeno
   (ex.: 20 conceitos de legislação ambiental da aula), rodar com Pi + Qwen local e
   medir: acha a resposta? quantos passos? qualidade das citações? Comparar
   informalmente com colar os documentos no contexto. *(1–2 dias; decide calibragem das
   instruções de navegação.)*
1. **Fase 1 — consumo:** contrato + registro de bundles + instruções de navegação +
   bloco "Fontes" + injeção de `index.md` no chat simples.
2. **Fase 2 — validação:** linter OKF (determinístico, sem IA) + selo de status no card
   do bundle.
3. **Fase 3 — produção:** agente de enriquecimento local (pasta → rascunho de bundle) +
   fluxo de revisão via diff/Git.
4. **Fase 4 — aceleração (condicional):** embeddings locais como localizador de entrada,
   se a métrica da fase 0/1 mostrar necessidade.

## 10. Critérios de aceite

- Registrar bundle no workspace → pergunta respondida com navegação visível (tool calls
  mostram `index.md` → conceitos) e bloco "Fontes" correto e clicável.
- Pergunta cuja resposta não está na base → modelo declara ausência (não alucina), por
  força das instruções de navegação.
- Linter aponta link quebrado e frontmatter sem `type` em bundle defeituoso.
- Enriquecimento sobre pasta com 10 PDFs → rascunho OKF navegável, revisável via diff,
  com `resource` apontando os originais.
- Tudo funcional 100% offline com modelo local.

## 11. Questões em aberto (para o detalhamento)

1. **Maturidade do OKF:** v0.1 é ponto de partida explícito — acompanhar a evolução do
   spec (repo do Google) e isolar nosso parser de frontmatter para absorver mudanças.
2. Bundles compartilhados institucionalmente: pasta de rede (`external_approved`) basta
   no MVP? Distribuição via PLEIADES Server fica para quando skills centrais chegarem?
3. `types` periciais recomendados: definir vocabulário sugerido (Norma, Procedimento,
   Modelo de Laudo, Jurisprudência, Glossário...) como *convenção* nossa sobre o OKF
   (o spec não impõe tipos).
4. Extração de PDF para o enriquecimento: biblioteca JS pura (`pdfjs-dist`) vs ferramenta
   F7 em Python (PyMuPDF, melhor qualidade) — proposta: F7/Python com fallback JS.
5. Tamanho-alvo de bundle para o MVP (até ~500 conceitos?) e ponto de corte que dispara
   a fase 4 (embeddings).
6. O visualizador HTML de referência do Google (arquivo único, client-side) pode ser
   embutido como visualização do bundle? Verificar licença.

---

## Apêndice A — Análise de implementação no aplicativo (sessão de planejamento, 2026-07-06)

*Resultado da exploração do código atual do harness para ancorar F3 no que já existe.
Serve de pauta para a continuação da discussão.*

### A.0 Em palavras simples — o que é esta funcionalidade e como ela seria usada

*Esta seção explica a mesma coisa que as seções seguintes, mas do ponto de vista de quem
usa o aplicativo, sem jargão. Se algo aqui não fizer sentido, é sinal de que a
funcionalidade precisa ser repensada — o resto do apêndice é só engenharia.*

**O problema que ela resolve.** Um perito acumula material de referência ao longo dos
anos: legislação, normas técnicas, modelos de laudo, procedimentos, jurisprudência. Hoje,
para o assistente usar esse material numa conversa, é preciso anexar os arquivos um a um,
a cada pergunta — e o assistente não tem como saber o que existe no acervo nem onde
procurar. A ideia do F3 é transformar esse acervo numa **apostila organizada que o
assistente sabe consultar sozinho**.

**O formato da apostila.** A apostila é simplesmente uma pasta de arquivos de texto no
computador do perito, organizada segundo uma convenção simples (um padrão aberto recém-
publicado pelo Google, chamado OKF): cada arquivo trata de um assunto só (uma norma, um
procedimento, um conceito), cada pasta tem um arquivo de sumário chamado `index.md`
dizendo o que há ali dentro, e os arquivos apontam uns para os outros por links — como
uma pequena Wikipédia particular. Nada disso exige programa especial: são arquivos
comuns, legíveis por qualquer pessoa, que podem ser guardados, copiados e versionados
como qualquer documento.

**Como o assistente usa a apostila.** Aqui está a diferença em relação ao que se faz
normalmente com "busca inteligente" em documentos. Em vez de picar todos os documentos em
pedacinhos e tentar adivinhar quais pedaços são relevantes (a abordagem comum, que
costuma misturar trechos de origens diferentes e produzir respostas confusas), o
assistente faz o que uma pessoa faria com uma apostila bem organizada: **abre o sumário,
vê quais capítulos interessam, abre só esses capítulos e segue as referências cruzadas
quando precisa aprofundar**. Ele lê de verdade os textos que consulta, e só os que
consulta. O aplicativo já tem tudo o que o assistente precisa para fazer isso — a
capacidade de abrir e ler arquivos da pasta do projeto já existe e funciona hoje; o que o
F3 acrescenta é ensiná-lo *quando* e *como* consultar a apostila.

**O que o perito veria na tela, passo a passo:**

1. **Cadastrar a apostila.** No painel lateral do projeto, junto às abas que já existem
   (Arquivos, Git, Dados...), surge uma aba nova, **"Conhecimento"**. Nela o perito
   aponta a pasta da apostila e dá um nome ("Legislação Ambiental", por exemplo). O
   aplicativo confere se a pasta tem o sumário na raiz e passa a exibi-la como um
   cartão nessa aba.
2. **Conversar normalmente.** Daí em diante, nas conversas daquele projeto, o assistente
   sabe que a apostila existe e recebe uma orientação fixa: "para perguntas sobre esse
   conteúdo, comece pelo sumário, siga os links, leia só o necessário, cite os arquivos
   que usar — e se a resposta não estiver lá, diga que não está". O perito não precisa
   anexar nada nem fazer nada de diferente: só perguntar.
3. **Ver a consulta acontecendo.** Enquanto o assistente trabalha, o perito vê na
   conversa os passos dele — "abrindo o sumário", "lendo o arquivo tal" — do mesmo jeito
   que já vê os passos de outras tarefas do aplicativo. Não é caixa-preta.
4. **Conferir as fontes.** Ao final da resposta aparece um bloco **"📚 Fontes"** listando
   exatamente os arquivos da apostila que o assistente leu para responder, com link
   clicável para abrir cada um. Para trabalho pericial isso é essencial: a resposta vem
   com rastro verificável, e o perito confere a fonte em um clique.
5. **(Mais adiante) Verificar a saúde da apostila.** Um botão "Validar" avisa sobre
   problemas comuns: links que apontam para arquivos que não existem, arquivos soltos que
   nenhum sumário menciona, cabeçalhos incompletos. É um revisor automático de
   organização — não de conteúdo.
6. **(Mais adiante ainda, o recurso mais valioso) Gerar a apostila automaticamente.**
   O perito aponta uma pasta cheia de PDFs e documentos acumulados e pede "gerar wiki
   desta pasta". O assistente lê documento por documento e monta um **rascunho** de
   apostila: um arquivo-resumo por assunto, sumários, links cruzados, cada resumo
   apontando para o documento original. O perito revisa o rascunho antes de adotá-lo —
   nada vira referência oficial sem passar pelos olhos dele. Depois, quando chegarem
   documentos novos, dá para atualizar a apostila em vez de refazê-la.

**O que fica garantido em qualquer cenário:**

- **Tudo funciona sem internet**, com modelo de IA rodando na própria máquina — nenhum
  conteúdo do acervo precisa sair do computador.
- Se o projeto usa um modelo remoto, o aplicativo **avisa antes** que trechos da apostila
  podem ser enviados ao provedor externo, como já faz com os demais conteúdos.
- O assistente só enxerga o que foi cadastrado; toda consulta fica registrada e visível.
- Se a resposta não está na apostila, o assistente deve **dizer isso** em vez de
  inventar — e o teste de aceitação da funcionalidade cobra exatamente esse
  comportamento.

**Em uma frase:** o F3 dá ao perito uma estante de apostilas organizadas que o assistente
consulta como um estagiário meticuloso — abrindo o sumário, lendo só o que interessa e
mostrando de onde tirou cada afirmação.

### A.1 Como funcionaria no app — walkthrough sobre a arquitetura atual

**Registro e gestão (UI).** Nova aba **"Conhecimento"** no painel de contexto do projeto,
ao lado das existentes (`ContextPanel.tsx` hoje tem `arquivos | git | dados | skills |
tools`). Um card por bundle com nome, caminho, contagem de conceitos, selo de validação
(fase 2) e ações registrar/validar/remover. O fluxo de registro reutiliza o padrão da aba
"Dados" (seletor sobre a árvore do workspace). Fase 3 adiciona o botão "Gerar wiki desta
pasta".

**Persistência.** Contrato `KnowledgeBundle` em `packages/contracts/src/index.ts` (o
esboço do §4 já está no formato da casa), métodos novos na interface `Backend`
(`apps/desktop/src/shared/backend.ts`), armazenamento no json-store como personas e
rotinas, e espelhamento no mock backend para o preview web. `Persona.knowledge_bundle_ids`
já existe (contracts, linha ~662) esperando por isto.

**Consumo agêntico — a boa notícia central.** O Pi já roda com `cwd` = raiz do projeto
(`piHarness.ts:188`) e tem ferramentas nativas de leitura/navegação. **Um bundle dentro
do workspace já é navegável hoje sem nenhum código novo** — o que falta é só (a) as
instruções de navegação e (b) o bloco Fontes. A injeção de instruções usa o mecanismo
existente: `--append-system-prompt` a cada turno (`piHarness.ts:434`), o mesmo caminho de
personas e dos extras de F4. Quando a sessão tem bundles ativos, o harness anexa o texto
de navegação do §5.1 com os caminhos relativos dos bundles.

**Bloco "Fontes".** Os eventos `tool_call_start` do Pi chegam ao main process com
`tool_name` + `arguments_payload` (`piHarness.ts:935-941`). O harness pode acumular, por
turno, os caminhos passados às ferramentas de leitura que caiam sob o `root_path` de um
bundle ativo, e no fim do turno persistir a lista na mensagem (campo novo em
`ChatMessage`, ex.: `bundle_sources: string[]`) e renderizar o bloco 📚 clicável — a UI
já tem realce de arquivos citados para reusar. É de fato "telemetria de graça", como o
§5.1 previu, com uma ressalva importante (ver D4).

**Chat simples.** `buildTurns()` (`realBackend.ts:163`) já monta o system prompt com
instruções globais/do projeto/persona e injeta menções `@`. Injetar o `index.md` raiz ali
é trivial; o matching lexical por frontmatter é um passo a mais (ver D5).

**Governança.** Tudo já modelado: `AuditEvent` (contracts ~594) para
registro/validação/remoção; `SecrecyProfile` + confirmação de saída não-local;
boundary do workspace imposto em `fs-workspace.ts` (`readMention` recusa fora da raiz).

### A.2 Decisões a tomar (com recomendação)

**D1. Quais bundles ficam ativos numa sessão?**
Opções: (a) todos os bundles do projeto, automático; (b) opt-in por sessão (toggle);
(c) somente via persona (`knowledge_bundle_ids`).
**Recomendo (a) como padrão** — bundle registrado no projeto = conhecimento do projeto —
com persona podendo *adicionar* bundles (futuros globais). Toggle por sessão só se a
prática mostrar necessidade. Menos um conceito de UI para explicar.

**D2. `external_approved` entra no MVP?**
O boundary atual (`fs-workspace.ts`) recusa qualquer leitura fora do workspace, e não
verificamos como o Pi (trust/permissions) trata leitura de caminho absoluto fora do
`cwd`. **Recomendo adiar: fase 1 só bundles dentro do workspace.** O spike da fase 0 pode
incluir um teste rápido de leitura externa pelo Pi para informar a fase seguinte.
(Alternativa a investigar se necessário: symlink governado dentro do workspace.)

**D3. Onde vive o registro de bundles?**
(a) json-store global do app (como personas/rotinas) vs (b) arquivo versionável no
projeto (ex.: `.pleiades/knowledge.json`), que viajaria com o Git para outros peritos.
**Recomendo (a) no MVP** pela consistência com todo o resto; (b) é a semente da
distribuição institucional (§11.2) e pode vir depois — desde que `doc_count`,
`types_found` e `validation` sejam sempre **derivados** (recomputados), nunca fonte de
verdade, a migração é barata.

**D4. "Fontes" é best-effort — aceitamos?**
A derivação só enxerga ferramentas estruturadas de leitura; se o modelo ler via
`bash cat`, o arquivo escapa da lista. Mitigação: a instrução de navegação manda usar a
ferramenta de leitura (e proíbe `bash` para isso), padrão que já usamos com sucesso nas
personas F4. **Recomendo aceitar best-effort no MVP** e medir a taxa de captura no spike.

**D5. Chat simples com matching lexical no MVP?**
O matching por `title/description/tags` é exatamente o tipo de heurística que produz
resposta tutti-frutti — o que a mudança para OKF quis evitar. **Recomendo na fase 1
injetar apenas o `index.md` raiz + a sugestão de usar modo agêntico**; matching lexical
só se houver demanda real.

**D6. Requisitos no ato do registro.**
**Recomendo validação mínima síncrona** (pasta dentro do workspace + `index.md` presente
na raiz → erro claro se ausente) com `validation.status = 'unvalidated'`; o linter
completo é a fase 2. Registrar é barato e reversível.

**D7. Bundles globais (`project_id: null`).**
O contrato prevê, mas não há UI óbvia (a aba Conhecimento é por projeto) nem caso de uso
imediato. **Recomendo manter no contrato e adiar a UI** até o primeiro bundle
compartilhado real (ex.: legislação comum).

**D8. Parser de frontmatter/linter — pacote e dependência.**
Não há dependência YAML no repo hoje. **Recomendo um pacote novo `packages/okf`**
(parser de frontmatter + linter, puro e testável com vitest, zero Electron), adicionando
a dep `yaml` (ou parser mínimo próprio — decidir ao implementar). Isso realiza o
isolamento pedido no §11.1 (absorver evolução do spec OKF num lugar só).

**D9. Enriquecimento (fase 3) — forma de execução.**
**Recomendo turno agêntico visível na conversa** (progresso e tool calls à vista, como
manda o §6), não rotina F6 — automação F6 ("documento novo → atualizar wiki") vem depois,
como o próprio §6 prevê. Extração de PDF via F7/Python com fallback JS (§11.4), sem
mudança.

**D10. Spike fase 0 — concretizar.**
Não requer código novo: montar bundle à mão no workspace de um projeto de teste e colar
manualmente as instruções de navegação do §5.1 no prompt (ou numa persona descartável).
Decidir amanhã: corpus (20 conceitos de legislação ambiental da aula?), modelo local de
referência (Qwen?), e as 3 métricas (acha? nº de passos? qualidade da citação?).

### A.3 Ordem de trabalho proposta (fases → entregas)

0. **Spike** (sem código): bundle manual + persona descartável com instruções de
   navegação; medir e calibrar o texto do §5.1. Também testa leitura externa (D2).
1. **PR 1 — registro:** contrato + json-store + métodos `Backend` + IPC + aba
   Conhecimento (registrar/listar/remover, validação mínima do D6) + `AuditEvent`.
2. **PR 2 — consumo:** injeção das instruções de navegação quando há bundle ativo +
   coleta de fontes por turno + campo `bundle_sources` + bloco 📚 na UI.
3. **PR 3 — linter:** `packages/okf` + `validateKnowledgeBundle` + selo no card.
4. **PR 4+ — enriquecimento** (fase 3), depois embeddings **somente se** o spike/uso
   real indicar (fase 4).

Observação de dependência: nada de F3 fases 1–2 depende de F7 além do que já existe;
a ferramenta opcional `conhecimento_buscar` (§5.3) e a extração de PDF (fase 3) são os
únicos pontos de contato com F7.

### A.4 Pauta para amanhã

1. Bater o martelo em D1, D2 e D5 (as três que mudam escopo de UI/fase 1).
2. Escolher corpus e modelo do spike (D10) — dá para rodar o spike já amanhã.
3. Primeiro rascunho do vocabulário de `types` periciais (§11.3) — 6 a 8 tipos bastam
   para o spike.
