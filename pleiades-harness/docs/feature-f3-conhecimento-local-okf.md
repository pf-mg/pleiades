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
