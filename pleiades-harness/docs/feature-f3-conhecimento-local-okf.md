# F3 — Base de conhecimento local (OKF-first, embeddings como aceleração opcional)

**Status:** Proposta para detalhamento — **repensada sobre o padrão OKF**
**Data:** 2026-07-03
**Ordem de implementação:** 6 de 7
**Requisitos relacionados:** RF-010 (workspaces), RF-011 (menções), RF-016 (instruções), RF-017 (inferência)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`, `feature-f7-ferramentas.md`

**Referências externas:**
- [How the Open Knowledge Format can improve data sharing — Google Cloud Blog](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing)
- [Especificação e exemplos — GoogleCloudPlatform/knowledge-catalog (GitHub)](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
- [llm-wiki-okf — pacote Pi de wiki OKF para memória de projeto](https://pi.dev/packages/llm-wiki-okf)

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
3. **Validação estrutural (fase futura):** linter OKF (frontmatter, links quebrados,
   órfãos, `index.md` ausente). Útil, mas não imprescindível para o primeiro valor.
4. **Produção (o diferencial):** "Gerar wiki desta pasta" — agente de enriquecimento
   local que transforma uma pasta de documentos (PDF/DOCX/MD) em bundle OKF revisável.
5. **Fase opcional:** aceleração por embeddings locais para bundles grandes.

### Não objetivos
- Vetorização de todo o workspace (abandonado como abordagem primária).
- Sincronização/distribuição central de bundles (pós-MVP; PLEIADES Server).
- Editor visual de grafo (o visualizador HTML de referência do Google pode ser linkado;
  construir o nosso é fase futura).

### 3.1 User stories — como a gestão do conhecimento agrega valor

Estas stories descrevem a funcionalidade do ponto de vista de uso no **LeIA Hub
Pleiades**. A interface sugerida parte da tela atual: conversa no centro, lista de
projetos à esquerda e painel contextual do projeto à direita, hoje com abas
`Arquivos`, `Git`, `Dados`, `Skills` e `Tools`. A nova aba **Conhecimento** deve fazer
o usuário perceber a base como parte viva do projeto, não como uma configuração técnica.

#### US-01 — Criar uma wiki de trabalho dentro de um projeto

**Como** usuário que trabalha em uma pasta de projeto com códigos, documentos, dados ou
análises, **quero** criar ou registrar uma wiki de conhecimento dentro dessa pasta,
**para** que o assistente saiba onde estão os conceitos, decisões e referências que
devem orientar as conversas daquele projeto.

**Fluxo esperado**

1. O usuário abre um projeto no LeIA Hub e entra na aba **Conhecimento**.
2. Clica em **Adicionar wiki**.
3. Escolhe uma pasta dentro do workspace, por exemplo `docs/`, `docs/wiki/`,
   `conhecimento/`, `.llm-wiki/` ou `wiki/ambiental/`.
4. O aplicativo verifica se existe `index.md` na raiz.
5. A wiki aparece como card com nome, caminho, contagem aproximada de páginas e status
   `Não validada`.

**Critérios de aceite**

- Só é possível registrar, no MVP, uma wiki dentro da pasta do projeto.
- Se não houver `index.md`, o app explica o problema e oferece criar um esqueleto mínimo.
- O card da wiki mostra caminho relativo, data de registro e ações `Abrir` e `Remover`;
  `Validar` aparece quando a fase futura de linter existir.
- A wiki registrada fica ativa automaticamente nas conversas daquele projeto.

#### US-02 — Transformar uma pasta comum em wiki OKF

**Como** usuário que já tem uma pasta com PDFs, DOCX, Markdown, planilhas explicativas
ou normativos, **quero** pedir "Gerar wiki desta pasta", **para** converter um acervo
solto em uma estrutura consultável pelo assistente sem abandonar meus arquivos originais.

**Caso especial importante: vault Obsidian.** Um vault Obsidian já é uma wiki pessoal em
Markdown, com links internos, tags e organização própria. Nesse caso, o objetivo não deve
ser "converter" o vault para outro formato, mas **harmonizar** Obsidian e OKF para que a
mesma pasta continue funcionando no Obsidian e também seja útil no LeIA Hub.

Para isso, o harness deve tratar OKF como uma camada compatível e incremental:

- preservar nomes de arquivos, pastas, wikilinks `[[...]]`, tags e demais convenções do
  Obsidian sempre que possível;
- aceitar frontmatter YAML adicional quando ele não quebrar o uso no Obsidian;
- criar `index.md` e páginas de navegação sem exigir que todas as notas pessoais virem
  páginas OKF completas;
- quando for inadequado mexer no vault diretamente, gerar uma **wiki companheira**
  dentro do projeto, por exemplo `docs/wiki/casa/`, com páginas OKF que apontam para as
  notas originais como fonte;
- tratar vaults pessoais ou familiares como conteúdo sensível: consumo local por padrão,
  com aviso forte antes de qualquer modelo remoto.

**Fluxo esperado**

1. Na aba **Arquivos** ou **Conhecimento**, o usuário seleciona uma pasta de origem.
2. Clica em **Gerar wiki desta pasta**.
3. Se a pasta parecer um vault Obsidian, o app oferece dois modos: **usar o próprio
   vault como wiki compatível** ou **gerar uma wiki companheira** sem modificar o vault.
4. Escolhe a pasta de saída dentro do projeto quando houver geração de rascunho.
5. O Pi executa um job visível na conversa: extrai texto, propõe páginas conceituais,
   cria `index.md`, adiciona links internos e gera `log.md`.
6. A saída fica como **rascunho**, nunca como fonte oficial automática.
7. O usuário revisa o diff/Git e então registra a pasta como wiki do projeto.

**Critérios de aceite**

- Os arquivos originais são preservados como fontes brutas ou referenciados em `resource`.
- As páginas geradas têm frontmatter com `type`, `title`, `description`, `tags` e
  referência às fontes usadas.
- O app não substitui páginas existentes sem mostrar diff e pedir confirmação.
- O processo pode ser interrompido sem corromper uma wiki já registrada.
- Em vault Obsidian, o app não renomeia arquivos, não reestrutura pastas e não remove
  frontmatter, tags, links ou plugins metadata.
- O modo "wiki companheira" permite usar conhecimento do vault no Pleiades sem alterar a
  experiência cotidiana no Obsidian.

#### US-03 — Ingerir um novo documento na wiki existente

**Como** usuário que recebeu um documento novo relevante para o projeto, **quero**
adicioná-lo à wiki existente, **para** manter o conhecimento do projeto atualizado sem
reescrever tudo manualmente.

**Fluxo esperado**

1. O usuário arrasta ou seleciona um arquivo na pasta do projeto.
2. Escolhe **Adicionar à wiki** em uma ação de arquivo ou no card da wiki.
3. O agente copia ou referencia a fonte, gera ou atualiza páginas conceituais e propõe
   links cruzados.
4. O usuário revisa as mudanças antes de confirmar.
5. `log.md` registra a atualização com data e resumo.

**Critérios de aceite**

- A ingestão incremental cria mudanças pequenas e revisáveis.
- Quando o novo documento contradiz página existente, o app mostra a contradição e não
  resolve silenciosamente.
- Toda página factual mantém rastreabilidade até o documento de origem.
- Quando a fase futura de validação existir, a wiki é marcada como pendente após a
  atualização.

#### US-04 — Consultar conhecimento em uma conversa de projeto

**Como** usuário fazendo uma pergunta em uma conversa de projeto, **quero** que o
assistente consulte automaticamente a wiki ativa quando a pergunta depender do acervo,
**para** receber respostas fundamentadas sem precisar anexar os mesmos arquivos a cada
turno.

**Fluxo esperado**

1. O usuário pergunta normalmente: "Quais normas sustentam esta conclusão?" ou "Como
   decidimos modelar este dataset?".
2. O harness injeta instruções de navegação OKF no turno.
3. O agente começa pelo `index.md`, segue links relevantes e lê apenas os arquivos
   necessários.
4. A resposta inclui um bloco **Fontes** com os arquivos efetivamente lidos.

**Critérios de aceite**

- A resposta cita arquivos da wiki por caminho relativo.
- Se a wiki não contiver a resposta, o assistente declara a ausência em vez de inventar.
- O usuário consegue abrir cada fonte citada em um clique.
- Os tool calls mostram o caminho de navegação usado pelo agente.

#### US-05 — Usar uma wiki em conversa avulsa

**Como** usuário em uma conversa que não pertence a um projeto, **quero** poder anexar
temporariamente uma wiki aprovada, **para** usar conhecimento comum sem criar um projeto
artificial.

**Pré-requisito: cadastrar wiki global.** A existência de "wiki global" precisa de um
fluxo próprio, provavelmente em **Configurações → Conhecimento** ou em uma futura visão
global de conhecimento. Ali o usuário registra uma pasta OKF que não pertence a um
projeto específico, como "Normas comuns", "Casa e família" ou "Glossário institucional".
No contrato, isso corresponde a `project_id: null`.

**Fluxo de cadastro global**

1. O usuário abre a área global de **Conhecimento**.
2. Clica em **Adicionar wiki global**.
3. Escolhe uma pasta local ou um vault Obsidian aprovado explicitamente.
4. Define nome, perfil de sigilo padrão e se a wiki pode aparecer em conversas avulsas.
5. A wiki passa a existir no seletor de contexto de conversas avulsas e nas configurações
   de personas.

**Fluxo esperado**

1. Na conversa avulsa, o usuário abre o seletor de contexto.
2. Escolhe uma wiki global já cadastrada ou uma pasta aprovada explicitamente.
3. A conversa passa a mostrar um indicador de wiki ativa.
4. Ao encerrar a conversa, o vínculo temporário pode ser descartado.

**Critérios de aceite**

- No MVP, esta story pode ficar pós-fase 1 se bundles globais forem adiados.
- O app diferencia claramente wiki de projeto, wiki global e wiki temporária.
- Pastas externas exigem aprovação explícita e auditada.
- O usuário pode remover a wiki da conversa sem excluir os arquivos.
- A criação de wiki global não deve depender de haver um projeto aberto.

#### US-06 — Combinar wiki, persona e prompt reutilizável

**Como** usuário que realiza tarefas recorrentes, **quero** associar uma persona e um
template de prompt a uma wiki, **para** criar fluxos especializados como "perito
ambiental", "analista de dados fiscais" ou "revisor de conformidade" com conhecimento
sempre disponível.

**Fluxo esperado**

1. O usuário configura uma persona com `knowledge_bundle_ids`.
2. Em um projeto com wiki registrada, seleciona essa persona na conversa.
3. Usa um prompt reutilizável, por exemplo "verificar aderência do relatório às normas
   da wiki".
4. O agente aplica instruções da persona, parâmetros do prompt e navegação OKF no mesmo
   turno.

**Critérios de aceite**

- O teto de sigilo da persona e do projeto continua prevalecendo sobre qualquer wiki.
- A UI mostra quais personas e wikis estão ativas no turno.
- O bloco **Fontes** continua listando apenas arquivos realmente consultados.
- O usuário consegue reproduzir o fluxo em outro projeto que tenha wiki equivalente.

#### US-07 — Validar a saúde da wiki (fase futura)

**Prioridade:** futura. Esta story melhora confiança e manutenção, mas não é requisito
para o primeiro MVP de consumo de wiki.

**Como** usuário responsável por manter uma base confiável, **quero** validar a wiki,
**para** encontrar problemas estruturais antes que o assistente use informação
desorganizada ou incompleta.

**Fluxo esperado**

1. O usuário clica em **Validar** no card da wiki.
2. O linter OKF verifica frontmatter, `index.md`, links quebrados, órfãos e referências
   às fontes.
3. O card recebe selo `OK`, `Avisos` ou `Erros`.
4. O usuário abre uma lista de problemas com caminho do arquivo e sugestão de correção.

**Critérios de aceite**

- Erros estruturais não impedem remoção da wiki, mas podem impedir marcá-la como
  "validada".
- Links quebrados e ausência de `type` são detectados sem IA.
- A validação não altera arquivos; correções são ações separadas.
- Eventos de validação entram em `AuditEvent`.

#### US-08 — Responder com governança quando o modelo for remoto

**Como** usuário em um projeto com perfil de sigilo, **quero** ser avisado antes de usar
uma wiki com modelo remoto, **para** decidir conscientemente se trechos do acervo podem
sair da máquina.

**Fluxo esperado**

1. O usuário seleciona modelo externo em uma conversa com wiki ativa.
2. Antes do envio, o app informa que a resposta pode depender de leitura de arquivos da
   wiki e transmissão de trechos ao provedor.
3. O usuário confirma, troca para modelo local ou desativa a wiki naquele turno.

**Critérios de aceite**

- Em perfil `local_strict`, a transmissão externa é bloqueada.
- A confirmação cita quais wikis estão ativas, não precisa listar arquivos ainda não
  lidos.
- A decisão fica auditável.
- O comportamento é consistente com a política já existente de anexos e menções `@`.

#### US-09 — Usar a wiki como memória de arquitetura de software

**Como** desenvolvedor em um projeto de código, **quero** manter decisões, entidades,
serviços e padrões em uma wiki versionada junto ao repositório, **para** que o agente
responda perguntas de arquitetura com memória persistente e auditável entre sessões.

**Fluxo esperado**

1. O usuário inicializa uma wiki em `.llm-wiki/` ou `docs/wiki/`.
2. Adiciona documentos como `README.md`, ADRs, diagramas explicativos e notas de
   reunião.
3. O agente cria páginas em categorias como `notes/`, `entities/` e `concepts/`.
4. Em perguntas futuras, o agente consulta a wiki antes de abrir código aleatório.

**Critérios de aceite**

- A wiki é Git-friendly e pode ser revisada em pull request.
- Decisões arquiteturais citam fontes ou documentos originais.
- O agente respeita a disciplina "wiki primeiro" para perguntas de memória do projeto.
- Quando a wiki estiver silenciosa, o agente pode recorrer aos arquivos do projeto e
  sugerir registrar a descoberta.

#### US-10 — Usar a wiki como caderno de análise de dados

**Como** analista trabalhando com datasets, **quero** documentar significado de tabelas,
campos, filtros, hipóteses e achados em uma wiki do projeto, **para** que análises
posteriores reutilizem contexto validado em vez de redescobrir tudo a cada conversa.

**Fluxo esperado**

1. O usuário cria uma wiki no projeto de dados.
2. Para cada dataset importante, registra páginas como `datasets/arrecadacao_estado.md`,
   `concepts/receita_previdenciaria.md` e `notes/criterios_de_limpeza.md`.
3. Ao pedir uma análise, o agente consulta a wiki para entender campos, unidades,
   filtros e decisões anteriores.
4. Novos achados podem ser propostos como atualização da wiki.

**Critérios de aceite**

- A wiki complementa, mas não substitui, as ferramentas de dados da F4.
- Respostas analíticas distinguem fonte de dados, hipótese registrada e cálculo feito no
  turno.
- O bloco **Fontes** pode citar tanto páginas da wiki quanto arquivos/datasets usados.
- Atualizações de achados entram como rascunho revisável.

#### US-11 — Usar a wiki como base de normativos e procedimentos

**Como** usuário que consulta normas, manuais e procedimentos recorrentes, **quero** uma
wiki por domínio de conhecimento, **para** perguntar por requisitos, exceções e
procedimentos sem procurar manualmente em dezenas de PDFs.

**Fluxo esperado**

1. O usuário gera uma wiki a partir de uma pasta de normativos.
2. O agente cria páginas de conceitos, procedimentos e glossário, com links para os
   documentos originais.
3. Em uma conversa, o usuário pergunta "qual procedimento se aplica neste caso?".
4. A resposta cita as páginas e os documentos de origem consultados.

**Critérios de aceite**

- A wiki explicita vigência, versão e data quando essas informações existirem na fonte.
- O agente não mistura normas de domínios diferentes sem indicar a origem.
- Quando houver conflito ou documento desatualizado, a resposta destaca a incerteza.
- A validação futura consegue apontar páginas sem fonte ou sem metadados mínimos.

#### US-12 — Promover aprendizado do projeto para conhecimento persistente (fase futura)

**Prioridade:** futura. É uma boa evolução depois que o consumo e a ingestão básica
estiverem sólidos, porque envolve escrita assistida e revisão humana de alterações.

**Como** usuário após uma conversa produtiva, **quero** salvar uma conclusão, decisão ou
explicação na wiki, **para** que o aprendizado não fique perdido no histórico do chat.

**Fluxo esperado**

1. Em uma resposta do assistente, o usuário escolhe **Salvar na wiki**.
2. Seleciona wiki e tipo de página: decisão, conceito, procedimento, dataset, nota.
3. O app cria uma proposta de alteração com fonte apontando para a conversa e/ou arquivos
   usados.
4. O usuário revisa e confirma a gravação.

**Critérios de aceite**

- Nada é gravado sem revisão humana.
- A página criada inclui contexto suficiente para ser entendida fora da conversa.
- A conversa fica referenciada como fonte auxiliar, mas fatos devem preferir documentos
  canônicos quando existirem.
- A ação gera `AuditEvent` e atualização de `log.md`.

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
validateKnowledgeBundle(bundleId: string): Promise<KnowledgeBundle>;  // fase futura: roda o linter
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
- MVP: injeção apenas do `index.md` raiz + sugestão de usar modo agêntico para navegar a
  base completa quando a pergunta exigir aprofundamento.
- Pós-MVP: arquivos cujos `title`/`description`/`tags` (frontmatter) casem com a pergunta
  podem ser sugeridos como portas de entrada, com cuidado para não recriar RAG ingênuo.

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
- `AuditEvent`: registro/remoção de bundle, execução do enriquecimento, decisões de
  saída para modelo remoto e (por turno) contagem de arquivos de bundle lidos.
  Validação entra nos eventos quando a fase futura de linter existir.

## 9. Plano de implementação (fases)

0. **Spike de navegação (antes de tudo):** montar à mão um bundle OKF pequeno
   (ex.: 20 conceitos de legislação ambiental da aula) e testar também um vault Obsidian
   real em modo leitura/compatibilidade. Rodar com Pi + Qwen local e medir: acha a
   resposta? quantos passos? qualidade das citações? O vault continua bom no Obsidian?
   *(1–2 dias; decide calibragem das instruções de navegação.)*
1. **Fase 1 — consumo de wiki de projeto:** contrato + registro de bundles dentro do
   workspace + instruções de navegação + bloco "Fontes" + injeção de `index.md` no chat
   simples. `docs/` e `docs/wiki/` devem funcionar como caminhos naturais.
2. **Fase 2 — produção e Obsidian:** agente de enriquecimento local
   (pasta → rascunho de bundle), ingestão incremental e modo Obsidian compatível/wiki
   companheira.
3. **Fase 3 — wikis globais e composição:** cadastro de wiki global (`project_id: null`),
   uso em conversa avulsa e associação explícita com persona + prompt reutilizável.
4. **Fase futura — qualidade e manutenção:** linter OKF, selo de status, validação
   estrutural e "Salvar na wiki" a partir de uma conversa.
5. **Fase opcional — aceleração:** embeddings locais como localizador de entrada, se a
   métrica da fase 0/1 mostrar necessidade.

## 10. Critérios de aceite

- Registrar bundle no workspace → pergunta respondida com navegação visível (tool calls
  mostram `index.md` → conceitos) e bloco "Fontes" correto e clicável.
- Registrar bundle em `docs/` ou `docs/wiki/` funciona sem configuração especial.
- Pergunta cuja resposta não está na base → modelo declara ausência (não alucina), por
  força das instruções de navegação.
- Vault Obsidian pode ser usado em modo compatível ou como fonte para uma wiki
  companheira sem quebrar a experiência no Obsidian.
- Enriquecimento sobre pasta com 10 PDFs → rascunho OKF navegável, revisável via diff,
  com `resource` apontando os originais. *(Fase 2.)*
- Linter aponta link quebrado e frontmatter sem `type` em bundle defeituoso. *(Fase
  futura.)*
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
tools`). Um card por bundle com nome, caminho e contagem de conceitos. No MVP, as ações
principais são registrar/abrir/remover; selo de validação e ação validar ficam para fase
futura. O fluxo de registro reutiliza o padrão da aba "Dados" (seletor sobre a árvore do
workspace). A fase de produção adiciona o botão "Gerar wiki desta pasta".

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
registro/remoção, enriquecimento e decisões de saída não-local; validação entra depois,
quando o linter existir. `SecrecyProfile` + confirmação de saída não-local; boundary do
workspace imposto em `fs-workspace.ts` (`readMention` recusa fora da raiz).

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
completo é fase futura. Registrar é barato e reversível.

**D7. Bundles globais (`project_id: null`).**
O contrato prevê e agora há casos claros: normas comuns, glossário institucional e vaults
pessoais/familiares usados em conversas avulsas ou por personas. **Recomendo manter no
contrato desde o MVP**, mas deixar a UI de cadastro global para fase 3: uma área
**Configurações → Conhecimento** ou visão global equivalente, independente de projeto.

**D8. Parser de frontmatter — pacote e dependência.**
Não há dependência YAML no repo hoje. **Recomendo um pacote novo `packages/okf`** para
o parser de frontmatter e helpers de leitura OKF, puro e testável com vitest, zero
Electron, adicionando a dep `yaml` (ou parser mínimo próprio — decidir ao implementar).
O linter completo pode nascer nesse mesmo pacote em fase futura. Isso realiza o
isolamento pedido no §11.1 (absorver evolução do spec OKF num lugar só).

**D8A. Compatibilidade Obsidian.**
Vault Obsidian deve ser tratado como caso de uso real, não como importação destrutiva. A
recomendação é oferecer dois modos: (a) registrar o próprio vault como wiki compatível,
preservando wikilinks, tags e frontmatter; (b) gerar uma wiki companheira OKF dentro do
projeto, com `resource` apontando para notas do vault. Para vaults pessoais/familiares,
o padrão deve ser modelo local e alerta forte antes de saída externa.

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
3. **PR 3 — produção/Obsidian:** "Gerar wiki desta pasta", ingestão incremental e modo
   Obsidian compatível/wiki companheira.
4. **PR 4 — wikis globais/personas:** cadastro global (`project_id: null`), uso em
   conversa avulsa e associação com persona + prompt.
5. **PR futuro — qualidade:** `packages/okf` + `validateKnowledgeBundle` + selo no card
   + "Salvar na wiki". Embeddings vêm **somente se** o spike/uso real indicar.

Observação de dependência: nada de F3 fases 1–2 depende de F7 além do que já existe;
a ferramenta opcional `conhecimento_buscar` (§5.3) e a extração de PDF (fase 3) são os
únicos pontos de contato com F7.

### A.4 Pauta para amanhã

1. Bater o martelo em D1, D2 e D5 (as três que mudam escopo de UI/fase 1).
2. Escolher corpus e modelo do spike (D10) — dá para rodar o spike já amanhã.
3. Primeiro rascunho do vocabulário de `types` periciais (§11.3) — 6 a 8 tipos bastam
   para o spike.
