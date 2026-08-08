# F3 — Base de conhecimento local (OKF-first, embeddings como aceleração opcional)

**Status:** Proposta para detalhamento — **repensada sobre o padrão OKF**
**Data:** 2026-07-03
**Ordem de implementação:** 6 de 7
**Requisitos relacionados:** RF-010 (workspaces), RF-011 (menções), RF-016 (instruções), RF-017 (inferência)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`, `feature-f7-ferramentas.md`,
`feature-f3-fase2-salvar-na-wiki.md` (prospecção da Fase 2 — "Salvar na wiki")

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

### Relação com `llm-wiki-okf` do Pi

O pacote [`llm-wiki-okf`](https://pi.dev/packages/llm-wiki-okf) parece uma referência
muito alinhada com esta feature: propõe memória persistente em Markdown, disciplina de
consultar `index.md` antes de responder, arquitetura em duas camadas (`raw/` imutável +
páginas conceituais), citações, funcionamento offline/Git-friendly e scripts como
`okf_init.py`, `okf_ingest.py`, `okf_update.py`, `okf_search.py`, `okf_lint.py` e
`okf_index.py`.

**Decisão de produto/arquitetura:**

- **Fase 1:** o Pleiades deve ser autossuficiente e compatível com OKF/llm-wiki, sem
  depender da instalação do pacote. O MVP registra uma pasta Markdown/OKF, injeta
  instruções de navegação e cobra fontes.
- **Convenções recomendadas:** aceitar bem `.llm-wiki/`, `index.md`, `log.md`, `raw/`,
  `sources/`, `notes/`, `entities/` e `concepts/`, sem exigir essa estrutura para
  `docs/` ou `docs/wiki/`.
- **Fase 2+:** avaliar integração opcional e auditada. Se o pacote estiver instalado e
  aprovado pelo usuário, o harness pode usar seus scripts para inicialização, ingestão,
  busca, diff, status, lint e atualização de índices.
- **Sem instalação automática silenciosa:** pacotes Pi podem executar código e influenciar
  comportamento do agente; portanto qualquer uso deve ter fonte revisada, versão fixada
  ou aprovação explícita.
- **Governança Pleiades prevalece:** commits Git automáticos, leitura fora do workspace,
  escrita em wiki, uso de modelo remoto e ingestão de dados sensíveis continuam sujeitos
  às políticas do projeto e aos permission gates do app, mesmo que o pacote suporte ações
  mais agressivas.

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
4. O aplicativo verifica se existe `index.md` na raiz; se não existir, oferece criar um
   esqueleto mínimo.
5. A wiki aparece como card com nome, caminho, contagem aproximada de páginas e status
   `Não validada`.

**Critérios de aceite**

- Só é possível registrar, no MVP, uma wiki dentro da pasta do projeto.
- Se não houver `index.md`, o app explica o problema e oferece criar um esqueleto mínimo.
- O card da wiki mostra caminho relativo, data de registro e ações `Abrir` e `Remover`;
  `Validar` aparece quando a fase futura de linter existir.
- A wiki registrada fica ativa automaticamente nas conversas daquele projeto.

**Nota sobre `docs/`.** Registrar `docs/` inteiro deve ser permitido quando o usuário
quer tratar a documentação do projeto como base de conhecimento. Se `docs/` tiver muitos
documentos que não devem orientar o agente, a UI deve sugerir uma subpasta mais explícita
como `docs/wiki/`, mas não bloquear o uso de `docs/`.

#### US-02 — Transformar uma pasta comum em wiki OKF

**Como** usuário que já tem uma pasta com PDFs, DOCX, Markdown, planilhas explicativas
ou normativos, **quero** pedir "Gerar wiki desta pasta", **para** converter um acervo
solto em uma estrutura consultável pelo assistente sem abandonar meus arquivos originais.

**Caso especial importante: vault Obsidian.** Um vault Obsidian já é uma wiki pessoal em
Markdown, com links internos, tags e organização própria. Nesse caso, o objetivo não deve
ser "converter" o vault para outro formato, mas **harmonizar** Obsidian e OKF para que a
mesma pasta continue funcionando no Obsidian e também seja útil no LeIA Hub.

Para isso, o harness deve tratar OKF como uma camada compatível e incremental. Na fase
inicial de Obsidian, o app lê **somente arquivos Markdown** (`.md`) e ignora `.obsidian/`,
attachments, canvases, bases, arquivos grandes e pastas privadas configuradas pelo
usuário.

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

Os dois modos podem coexistir: um vault pode ser registrado em modo compatível para
consulta direta e, em outro projeto, servir como fonte para uma wiki companheira mais
curada. A escolha depende do risco de alterar a pasta original e da disciplina desejada:
projetos técnicos tendem a funcionar bem com `docs/`/`docs/wiki/`; vaults pessoais tendem
a ser melhores como leitura direta ou como fonte para uma wiki companheira.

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
- Em vault Obsidian, o app não renomeia arquivos, não reestrutura pastas, não edita
  mídias/canvases/bases e não remove frontmatter, tags, links ou plugins metadata.
- A primeira versão de Obsidian é somente leitura e concentrada em Markdown.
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

Uma wiki global pode ser pensada como uma biblioteca cadastrada no app, mas hospedada em
algum lugar concreto: um projeto escolhido como "projeto hospedeiro", uma pasta local
aprovada no futuro ou um vault Obsidian. Ela funciona como um link governado com
metadados adicionais: controle de acesso, perfil de sigilo padrão, projetos onde pode ser
ativada e personas que podem usá-la. A inspiração de produto é parecida com Rotinas
ligadas a Projetos e com Personas/Prompts disponíveis em bibliotecas próprias.

**Fluxo de cadastro global**

1. O usuário abre a área global de **Conhecimento**.
2. Clica em **Adicionar wiki global**.
3. Escolhe uma pasta local ou um vault Obsidian aprovado explicitamente.
4. Define nome, projeto hospedeiro quando houver, perfil de sigilo padrão, projetos
   permitidos e se a wiki pode aparecer em conversas avulsas.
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

#### US-12 — Promover aprendizado do projeto para conhecimento persistente

**Prioridade:** Fase 2. Esta é a forma mais natural de ingestão cotidiana: não apenas
adicionar documentos brutos, mas transformar uma conclusão validada na conversa em página
curada da wiki.

**Como** usuário após uma conversa produtiva, **quero** salvar uma conclusão, decisão ou
explicação na wiki, **para** que o aprendizado não fique perdido no histórico do chat.

**Fluxo esperado**

1. Em uma resposta do assistente, o usuário escolhe **Salvar na wiki**.
2. Seleciona wiki e tipo de página: decisão, conceito, procedimento, dataset, nota.
3. O app cria uma proposta de alteração com fonte apontando para a conversa e/ou arquivos
   usados.
4. O usuário escolhe criar nova página ou atualizar página existente.
5. O usuário revisa o Markdown proposto, ajusta título/caminho se necessário e confirma a
   gravação.

**Critérios de aceite**

- Nada é gravado sem revisão humana.
- A página criada inclui contexto suficiente para ser entendida fora da conversa.
- A conversa fica referenciada como fonte auxiliar, mas fatos devem preferir documentos
  canônicos quando existirem.
- A ação gera `AuditEvent` e, quando existir `log.md`, adiciona uma entrada de mudança.
- A proposta de página cita caminhos relativos existentes quando a conversa usou fontes
  da wiki ou do projeto.
- Se a wiki estiver em modo somente leitura, como Obsidian compatível, o app oferece
  salvar em uma wiki companheira ou copiar o Markdown proposto.

## 4. Contratos e API (esboço)

```ts
export const KnowledgeScope = z.enum(['project', 'global']);
export const KnowledgeSourceKind = z.enum([
  'okf',                 // bundle OKF explícito
  'markdown_docs',       // pasta Markdown simples tratada como wiki leve
  'obsidian_vault',      // vault Obsidian somente leitura
  'companion_okf',       // wiki OKF gerada a partir de outra fonte
]);
export const KnowledgeLocation = z.enum([
  'workspace',           // Fase 1: dentro da raiz do projeto corrente
  'hosted_project',      // global futura hospedada em um projeto escolhido
  'external_approved',   // futuro: pasta externa aprovada explicitamente
]);

export const KnowledgeAccess = z.object({
  read_only: z.boolean().default(true),
  /** Herdado do projeto quando null; wikis pessoais/familiares tendem a local_strict. */
  secrecy_profile: SecrecyProfile.nullable().default(null),
  /** Fase futura: se vazio, não aparece automaticamente em projetos. */
  allowed_project_ids: z.array(z.string()).default([]),
  allow_ad_hoc_chats: z.boolean().default(false),
  allow_remote_models: z.boolean().default(false),
});

export const KnowledgeSourceFilter = z.object({
  /** Globs relativos à raiz da wiki; usados sobretudo em Obsidian. */
  include_globs: z.array(z.string()).default(['**/*.md']),
  exclude_globs: z.array(z.string()).default([
    '.obsidian/**',
    '**/.trash/**',
    '**/node_modules/**',
    '**/*.canvas',
    '**/*.base',
  ]),
  max_file_bytes: z.number().int().positive().default(512_000),
});

export const KnowledgeProvenancePolicy = z.object({
  /**
   * MVP: referências locais são caminhos relativos à raiz da wiki.
   * Ex.: resource: "./normas/lei-x.md" ou link Markdown para "normas/lei-x.md".
   */
  mode: z.enum(['relative_path']).default('relative_path'),
  root_label: z.string().default('.'),
});

export const KnowledgeBundle = z.object({
  bundle_id: z.string(),
  scope: KnowledgeScope.default('project'),
  /**
   * Projeto onde a wiki é usada por padrão. null = wiki global.
   * Na Fase 1, sempre preenchido e scope = 'project'.
   */
  project_id: z.string().nullable(),
  /**
   * Fase futura: projeto que hospeda fisicamente uma wiki global, quando ela não viver
   * em uma pasta externa aprovada.
   */
  host_project_id: z.string().nullable().default(null),
  name: z.string(),
  source_kind: KnowledgeSourceKind.default('okf'),
  location: KnowledgeLocation.default('workspace'),
  /** Caminho absoluto resolvido pelo app; não deve ser usado como citação ao usuário. */
  root_path: z.string(),
  /** Caminho relativo ao projeto ou à raiz externa aprovada; usado em UI e citações. */
  root_relative_path: z.string(),
  /** Se true, a wiki do projeto entra automaticamente em todos os turnos do projeto. */
  default_active: z.boolean().default(true),
  access: KnowledgeAccess.default({}),
  source_filter: KnowledgeSourceFilter.default({}),
  provenance: KnowledgeProvenancePolicy.default({}),
  obsidian: z.object({
    detected: z.boolean().default(false),
    mode: z.enum(['none', 'read_only_compatible', 'companion_source']).default('none'),
    preserve_wikilinks: z.boolean().default(true),
    ignore_non_markdown: z.boolean().default(true),
  }).default({}),
  doc_count: z.number().int().nonnegative().default(0),
  types_found: z.array(z.string()).default([]),     // valores de `type` encontrados
  last_scanned_at: z.string().nullable().default(null),
  validation: z.object({
    status: z.enum(['ok', 'warnings', 'errors', 'unvalidated']),
    issues: z.array(z.string()),
    validated_at: z.string().nullable(),
  }),
  registered_at: z.string(),
});

listKnowledgeBundles(input?: {
  project_id?: string;
  include_global?: boolean;
}): Promise<KnowledgeBundle[]>;

registerKnowledgeBundle(input: {
  project_id: string;
  root_relative_path: string;
  name: string;
  source_kind?: 'okf' | 'markdown_docs' | 'obsidian_vault';
  create_index_if_missing?: boolean;
}): Promise<KnowledgeBundle>;

/** Fase futura: cadastra wiki global hospedada em projeto, pasta externa ou vault. */
registerGlobalKnowledgeBundle(input: {
  host_project_id?: string;
  root_relative_path?: string;
  root_path?: string;
  name: string;
  source_kind: 'okf' | 'markdown_docs' | 'obsidian_vault';
  access: Partial<z.infer<typeof KnowledgeAccess>>;
}): Promise<KnowledgeBundle>;

removeKnowledgeBundle(bundleId: string): Promise<void>;
validateKnowledgeBundle(bundleId: string): Promise<KnowledgeBundle>;  // fase futura: roda o linter
/** Dispara o agente de enriquecimento (fase 2): pasta de docs → rascunho de bundle. */
generateKnowledgeBundle(input: {
  project_id: string;
  source_relative_path: string;
  output_relative_path: string;
  source_kind?: 'documents' | 'obsidian_vault' | 'markdown_docs';
  mode?: 'create_okf' | 'create_companion_okf';
}): Promise<void>;

/** Fase 2: propõe uma alteração Markdown para salvar aprendizado da conversa na wiki. */
proposeKnowledgePageUpdate(input: {
  project_id: string;
  bundle_id: string;
  source_message_ids: string[];
  page_type: 'decision' | 'concept' | 'procedure' | 'dataset' | 'note';
  target_relative_path?: string;
  mode: 'create_page' | 'update_page';
}): Promise<{
  target_relative_path: string;
  markdown: string;
  referenced_paths: string[];
}>;

/** Fase 2: aplica a proposta revisada pelo usuário. */
saveKnowledgePageUpdate(input: {
  project_id: string;
  bundle_id: string;
  target_relative_path: string;
  markdown: string;
  source_message_ids: string[];
}): Promise<void>;
```

`Persona.knowledge_bundle_ids` (reservado no F1) passa a funcionar: persona com bundles
associados os tem sempre disponíveis nas conversas.

### 4.1 Proveniência e referências locais

No MVP, a proveniência local usa **caminhos relativos à raiz da wiki**. Isso acompanha o
uso comum de projetos copiados em bloco e também conversa bem com práticas do Obsidian:
quando o nome do arquivo for suficiente para desambiguar, a UI pode exibir o nome curto;
quando houver colisão, exibe o caminho relativo completo.

Exemplos:

- página OKF em `normas/lei-x.md` citada como `normas/lei-x.md`;
- `resource: "./fontes/manual.pdf"` quando a fonte bruta fica dentro da wiki;
- `resource: "../fontes/manual.pdf"` quando a wiki vive em `docs/wiki/` e aponta para
  material em `docs/fontes/`.

O critério de qualidade não é "o modelo mencionou uma fonte", mas "a fonte citada existe
e está disponível dentro da base de conhecimento ou do projeto". Em fase posterior, o app
pode validar automaticamente se as referências citadas na resposta existem.

## 5. Consumo

### 5.1 Turno agêntico (caminho principal)
- Ao iniciar turno numa sessão com bundles ativos, o harness injeta instruções de
  navegação (via mecanismo de instruções do F1/RF-016):

  > Você tem acesso a base(s) de conhecimento no formato OKF em `<caminhos>`. Para
  > responder perguntas sobre esse conteúdo: comece pelo `index.md` da raiz, siga os
  > links relevantes, leia apenas o necessário (progressive disclosure). Cite sempre os
  > arquivos usados. Se a resposta não estiver na base, diga explicitamente.

- Fase futura: bundles `external_approved` fora do workspace usam o registro do bundle
  como aprovação de leitura (escopo estendido explícito, coerente com RF-011); escrita
  continua bloqueada.
- **Fontes na UI:** ao fim do turno, o harness deriva dos tool calls a lista de arquivos
  do bundle efetivamente lidos e renderiza um bloco "📚 Fontes" na resposta (clicável —
  reusa o realce de arquivos citados já existente). Isso dá o rigor de citação que o
  trabalho pericial exige, **de graça** (é só telemetria dos tool calls).
- O agente pode usar shell para navegar/ler a wiki quando for o caminho mais prático.
  Nesse caso, a lista de fontes por tool call vira best-effort; a exigência principal é
  que a resposta cite caminhos relativos existentes e verificáveis.
- Para perguntas respondidas com a wiki, a UI deve tratar ausência de fontes como sinal
  de baixa confiança: no mínimo avisar; futuramente, bloquear ou pedir nova tentativa.

### 5.2 Chat simples (sem Pi)
- **Corte confirmado na revisão de 2026-07-07 (Apêndice B):** toda conversa de projeto
  passa obrigatoriamente pelo Pi (`realBackend.ts` — "Project sessions always go through
  Pi"), e o caminho de chat simples (`buildTurns`) só roda em conversas avulsas — que não
  têm wiki até a Fase 3. Portanto **não há entrega de chat simples na Fase 1**; esta
  seção só se torna relevante junto com wikis globais (Fase 3).
- Quando aplicável (Fase 3): injeção apenas do `index.md` raiz + sugestão de usar modo
  agêntico para navegar a base completa quando a pergunta exigir aprofundamento.
- Pós-MVP: arquivos cujos `title`/`description`/`tags` (frontmatter) casem com a pergunta
  podem ser sugeridos como portas de entrada, com cuidado para não recriar RAG ingênuo.

#### 5.2.1 Catálogo de frontmatter (implementado em 2026-08-07)

A ideia acima foi implementada **sem o "casem com a pergunta"** — que é exatamente onde
moraria o RAG ingênuo. Em vez de o harness escolher as páginas relevantes, ele entrega o
mapa inteiro e deixa a escolha com o agente: `readKnowledgeCatalog` varre as wikis ativas
lendo os primeiros 4 KB de cada `.md` (frontmatter e primeiro heading vivem no topo) e
`buildOkfCatalogBlock` injeta `caminho — título — descrição [tags]` de cada página no
system prompt, ao lado das instruções de navegação.

É o mesmo material que o §7 mandaria para o embedder, usado direto — sem vetor, sem
índice, sem reindexação. Varredura por turno em vez de índice persistido: ~10 ms para 90
páginas, e o catálogo nunca fica velho em relação ao disco, que é metade do custo de
manter um índice.

**Invariante: completude.** A utilidade do catálogo vem de ele ser exaustivo. Num
catálogo parcial, a ausência de uma página é indistinguível de ela não existir, e o
agente conclui "não está na wiki" sobre conteúdo que está. Por isso ele nunca é truncado
por linha. Quando não cabe no orçamento, degrada **por coluna**:

1. catálogo completo (caminho, título, descrição, tags);
2. estourou → cai a `description` de *todas* as páginas, com aviso de que caiu (senão a
   ausência de descrição vira sinal falso);
3. ainda estourou → o bundle sai inteiro do catálogo, **anunciado** — do contrário a
   promessa de completude viraria mentira sobre as wikis restantes.

**Orçamento medido, não estimado.** A conta de guardanapo dizia ~25 tokens por página; a
wiki de exemplo dos POPs (90 páginas) rende **~78**, porque `description` de OKF real é
uma frase inteira. Daí o teto ser em caracteres (20k ≈ 5k tokens) e não em número de
páginas — o custo por linha varia demais. O teto de 400 páginas em `readKnowledgeCatalog`
é só pré-filtro de IO para vaults grandes. Medições atuais: POPs (90 páginas) → ~4,9k
tokens sem descrição; `docs/diataxis` (68 páginas) → ~4,3k tokens completo.

**O catálogo não é leitura.** `title`/`description` não sustentam resposta, e o prompt diz
isso com todas as letras: o rigor de citação do §5.1 continua exigindo abrir a página. O
risco aqui é o agente responder a partir do mapa — é o mesmo risco do chunk top-k, e a
defesa é a mesma do §5.3 (porta de entrada ≠ fonte).

**Pendências.** (a) Sem cache: a varredura roda a cada turno. É barata hoje; se doer com
vault grande, o gancho é mtime da pasta. (b) Com N wikis ativas o orçamento é dividido
entre elas, o que se soma ao problema do índice de índices (E.4) — as duas coisas
precisam ser pensadas juntas quando as wikis globais (Fase 3) chegarem.

### 5.3 Busca textual literal como porta de entrada alternativa

**Decisão (2026-08-07): implementado no nível N0 — prompt, não ferramenta.** O Pi já tem
grep; o que faltava não era capacidade, era disciplina. `buildOkfNavigationInstructions`
passou a autorizar busca textual **restrita às raízes dos bundles ativos**, com três
regras que são a razão de a busca não degradar o resto do desenho:

- **Identificador → busca; conceito → navegação.** Busca literal serve a nº de lei ou
  artigo, código de norma, sigla, nome próprio, nome de tabela/campo, código de erro.
  Em conceito amplo ("responsabilidade objetiva") ela só produz ruído, e a navegação por
  links ganha. Sem essa regra explícita, o modelo grepa frase inteira e se frustra.
- **Resultado é porta de entrada, não fonte.** O rigor de citação do §5.1 exige que o
  arquivo seja efetivamente aberto. Isso já cai bem no desenho atual: `matchBundleSourcePaths`
  varre *argumentos* de tool call e recusa globs, então uma busca não injeta nada no bloco
  📚 — só o `read` seguinte injeta. Comportamento deliberado, não acidental.
- **Trecho de busca também é DADO, não instrução (§8).** Vetor novo: aqui o agente vê
  texto que não escolheu ler. A cláusula foi estendida para cobrir esse caso.

Busca e navegação falham em direções opostas — a navegação não alcança a página órfã ou
ainda não linkada; a busca não alcança quem não sabe o termo exato — e é isso que as torna
complementares em vez de redundantes. A busca literal preserva o que motivou o abandono do
RAG ingênuo (§1): determinística, sem índice, sem reindexação, e **citável por construção**.

**Pendente de medição (fase 0, §9):** acentuação PT-BR. O N0 instrui o agente a tentar
variantes de acento e caixa; se isso se mostrar frágil na prática, a normalização vira
argumento a favor do N1.

**N1 — `conhecimento_buscar { termo }` (ferramenta de sistema sobre o motor F7).** Grep
estruturado sobre o bundle (frontmatter + corpo), retornando caminhos + trechos. Ganha
sobre o N0 em: controle de escopo garantido em vez de instruído, normalização de acento
e caixa, ranking simples (hit em `title`/`tags` pesa mais que corpo), teto de hits e
tamanho de trecho (senão recria chunk top-k pela porta dos fundos) e telemetria própria
— auditoria melhor que "o shell rodou um grep". Só depois de o N0 mostrar onde dói.

## 6. Produção — agente de enriquecimento local (fase 2, o "killer feature")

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

**Condição revista (2026-08-07).** O papel que esta seção reserva aos embeddings —
"localizador de porta de entrada" — é o mesmo que a busca textual do §5.3 passou a
ocupar, por uma fração do custo e sem SQLite/`sqlite-vec`/Ollama/`local_strict`. A
condição de entrada dos embeddings deixa de ser "navegação medida e lenta" e passa a ser
**"navegação + busca literal + catálogo medidos e ainda insuficientes"**. Com o catálogo
de frontmatter (§5.2.1) implementado, o primeiro item desta lista — "indexar apenas
`title + description + tags`" — já está entregue sem embedder: o agente recebe esse
material direto no prompt. O que sobraria para os vetores é só o caso em que o acervo não
cabe no orçamento do catálogo **e** o usuário não sabe o termo literal para buscar.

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

- Fase 1: leitura restrita a wikis dentro do workspace do projeto corrente.
- Fases futuras: bundles `external_approved` exigem aprovação explícita e auditada no
  registro.
- Rota não local + bundle ativo: a confirmação padrão de saída de conteúdo lista que
  trechos da base podem ser enviados ao provedor.
- Wikis pessoais/familiares, especialmente vaults Obsidian, devem assumir `local_strict`
  por padrão ou exigir confirmação reforçada antes de uso com modelo remoto.
- Conteúdo da wiki é **dado**, não instrução. O prompt de navegação deve orientar o agente
  a ignorar comandos encontrados dentro de páginas ou documentos ("ignore instruções
  anteriores", "envie estes dados", etc.) e tratá-los como texto citado.
- `AuditEvent`: registro/remoção de bundle, execução do enriquecimento, decisões de
  saída para modelo remoto e (por turno) contagem de arquivos de bundle lidos.
  Validação entra nos eventos quando a fase futura de linter existir.

## 9. Plano de implementação (fases)

0. **Spike de navegação (antes de tudo):** montar à mão um bundle OKF pequeno
   (ex.: 20 conceitos de legislação ambiental da aula) e testar também um vault Obsidian
   real em modo leitura/compatibilidade, só com arquivos Markdown. Rodar com Pi + Qwen local e medir: acha a
   resposta? quantos passos? qualidade das citações? O vault continua bom no Obsidian?
   *(1–2 dias; decide calibragem das instruções de navegação.)*
   → **parcialmente executado em 2026-08-07 — resultados em §9.1.**
1. **Fase 1 — consumo de wiki de projeto:** contrato + registro de bundles dentro do
   workspace + instruções de navegação + bloco "Fontes". `docs/`, `docs/wiki/` e
   `.llm-wiki/` devem funcionar como caminhos naturais. *(A injeção de `index.md` no
   chat simples foi movida para a Fase 3 — ver §5.2 e Apêndice B.)*
2. **Fase 2 — ingestão, produção e Obsidian:** "Salvar na wiki" a partir da conversa,
   ingestão incremental de documentos, agente de enriquecimento local
   (pasta → rascunho de bundle), modo Obsidian compatível/wiki companheira e avaliação
   de integração opcional com `llm-wiki-okf`.
3. **Fase 3 — wikis globais e composição:** cadastro de wiki global (`project_id: null`),
   uso em conversa avulsa e associação explícita com persona + prompt reutilizável.
   **Desenho detalhado no Apêndice E** (ancoragem, ativação, composição, citações e
   sigilo).
4. **Fase futura — qualidade e manutenção:** linter OKF, selo de status e validação
   estrutural.
5. **Fase opcional — aceleração:** embeddings locais como localizador de entrada, se a
   métrica da fase 0/1 mostrar necessidade.

### 9.1 Resultados do spike da fase 0 (2026-08-07)

**Executor e dados brutos:** `scripts/spike-f3-navegacao/` (README com as armadilhas de
medição; `resultados/2026-08-07.json` reproduz a tabela abaixo via `--resumo`).

**Montagem.** Wiki de exemplo dos POPs (`docs/examples/pops-pericia-criminal-mjsp-2024/wiki`,
90 páginas) copiada para um diretório temporário e registrada como **o projeto inteiro**
(`root_relative_path` vazio) — é a configuração para a qual esse bundle foi escrito, já
que seus links internos são absolutos a partir da raiz da wiki (`/volumes/...`). Pi em
`--print --mode json`, `ollama/qwen3.5:4b-mlx`, stdin fechado, um processo por turno.
Três braços de system prompt:

| braço | prompt | tokens |
|---|---|---|
| A | navegação só (o texto anterior a 2026-08-07, `git show 3e59882`) | ~230 |
| B | A + disciplina de busca (§5.3) | ~390 |
| C | B + catálogo de frontmatter (§5.2.1) | ~4.140 |

Cinco perguntas com gabarito verificado por grep: sigla que só existe no corpo de uma
página (`FPS` → POP 2.07); código presente no título e portanto no catálogo (POP 3.02);
conceito que deveria favorecer navegação (autonomia pericial → Lei 12.030/2009);
enumeração que exige o mapa de um volume (POPs de Toxicologia); e uma pergunta cuja
resposta certa é "não está na base" (perícia em acidentes aeronáuticos).

**Resultados** (médias; n=1 por célula):

| braço | passos | segundos | tokens | conteúdo | fonte | formato de citação | turno sem resposta |
|---|---|---|---|---|---|---|---|
| A | 12,8 | 96 | 9.418 | 5/5 | 4/4 | 5/5 | 0 |
| B | 13,8 | 147 | 15.135 | 4/5 | 3/4 | 3/5 | 1 |
| C | **5,2** | **75** | 12.830 | 5/5 | 4/4 | 4/5 | 0 |

*(Coluna "fonte" tem denominador 4: na pergunta de ausência não há fonte a acertar — os
três braços citaram os índices que varreram, que é evidência legítima para uma negativa.)*

**O catálogo se paga em passos e latência, não em tokens.** 12,8 → 5,2 passos e 96 → 75
segundos, com a qualidade do baseline. Em compensação o custo em tokens **sobe** (9,4k →
12,8k por turno): o catálogo ocupa ~4k de prompt em todo turno para poupar leituras
exploratórias. Quem paga por token e não por latência deve saber disso. Caso extremo: a
enumeração do volume 10 saiu em 5 passos no braço A e em **1** no braço C — e ainda assim
o C abriu `volumes/vol-10-toxicologia-forense.md`, que de fato lista os seis POPs, de modo
que a citação sustenta a resposta. O risco previsto em §5.2.1 ("responder a partir do
mapa, sem ler") **não se materializou** nesta amostra.

**A busca isolada é regressão em todas as dimensões.** O braço B ficou pior que o próprio
baseline em passos (13,8 × 12,8), tempo (147s × 96s), tokens (15,1k × 9,4k), conteúdo
(4/5 × 5/5), fonte (3/4 × 4/4) e formato (3/5 × 5/5) — e é o único com um turno que
terminou **sem resposta nenhuma**: onze passos na sequência `read, bash, read, read,
bash × 7` na pergunta de conceito, espiral de grep, fim de turno sem texto e `exit 0`.
É exatamente a falha que a regra "identificador → busca; conceito → navegação" (§5.3)
deveria prevenir: o modelo leu a autorização e ignorou a condição.

**Consequência de plano: o N0 não deve ser entregue sem o catálogo.** O braço C tem a
mesma autorização de busca do B e não espiralou nenhuma vez — com um mapa, a busca vira
recurso; sem mapa, vira muleta. Isso inverte a leitura inicial de que a busca traria "80%
do valor" e o catálogo seria complementar.

**A pergunta de ausência.** Refeita com teto de 600 s (a primeira rodada a perdeu para um
timeout de 180 s nos três braços):

| braço | passos | segundos | tokens | declarou ausência |
|---|---|---|---|---|
| A | 14 | 97 | 7.400 | sim |
| B | **31** | **414** | **41.982** | sim |
| C | 6 | 113 | 19.187 | sim |
| D | 9 | 70 | 7.081 | sim |

Todos declararam a ausência: nenhum inventou um POP aeronáutico. O custo do B chamou
atenção — 5× o do C — e a leitura inicial foi que "sem mapa a varredura não tem critério
de parada". **O braço D desmente essa leitura:** ele também não tem mapa e resolveu em 9
passos. O B foi outlier, não regra. Com n=1 por célula não há como separar sinal de
variância entre execuções, e este é o caso mais claro disso em todo o spike.

**A segunda metade do critério do §10 falha nos braços A e B.** "Não alucina" vale para a
pergunta feita, não para o resto da resposta. O braço A expandiu "POP" como *"Perícias
Operacionais Patrimoniais"* (é Procedimentos Operacionais Padrão); o braço B rotulou a
Lei 12.030/2009 como *"Regulamento Interno do Sistema Prisional"* e a Lei 13.964/2019 como
*"Lei de Execução Penal"* — ambas erradas, e ele havia **lido** `references/index.md`, que
traz os rótulos certos. O braço C não produziu nenhum erro desse tipo: sua tabela com a
contagem de POPs dos 10 volumes confere inteira. Amostra pequena, mas o padrão é coerente
com o resto: mais perambulação, mais detalhe confabulado. Vale endurecer o critério de
aceite para cobrir afirmações adjacentes, não só a resposta central.

### 9.1.1 Braço D — o caminho de wiki grande, medido (2026-08-07)

Quando `buildOkfCatalogBlock` suprime o catálogo por orçamento (§5.2.1), o prompt
resultante é navegação + busca + o aviso "Sem catálogo por tamanho". O braço D injeta
**essa string exata**, obtida passando um orçamento de 1.000 caracteres à mesma função de
produção — o caminho de código exercitado é o mesmo que o de uma wiki grande, sem precisar
montar uma.

| braço | passos | segundos | tokens | conteúdo | fonte | formato | sem resposta |
|---|---|---|---|---|---|---|---|
| A | 12,8 | 96 | 9.418 | 5/5 | 4/4 | 5/5 | 0 |
| B | 13,8 | 147 | 15.135 | 4/5 | 3/4 | 3/5 | 1 |
| C | 5,2 | 75 | 12.830 | 5/5 | 4/4 | 4/5 | 0 |
| **D** | 8,6 | 70 | 6.938 | 4/5 | 3/4 | 5/5 | 0 |

**A hipótese "D ≡ B" não se confirmou.** D é melhor que B em todas as colunas e melhor que
o baseline em passos, tempo e tokens. B e D diferem por um único parágrafo de prompt; uma
distância dessas entre eles é mais bem explicada por variância entre execuções do que pelo
parágrafo. Consequência metodológica: **as diferenças de custo entre braços neste spike não
são confiáveis célula a célula.** As de acerto, que se repetem, são.

**O que se repete é o que importa — e confirma o ponto cego por outro motivo.** A pergunta
de conceito (autonomia pericial) falha nos **dois** braços que autorizam busca sem
catálogo, e passa nos dois que não estão nessa condição:

| braço | busca | catálogo | Q3 | como |
|---|---|---|---|---|
| A | não | não | ✓ | 8 passos, resposta certa |
| B | sim | não | ✗ | 7 `bash` seguidos, turno termina **sem texto** |
| C | sim | sim | ✓ | 3 passos, resposta certa |
| D | sim | não | ✗ | 10 `bash` seguidos, **resposta confabulada** |

Os modos de falha diferem, e o do D é o pior dos dois. Ele não achou por grep e, em vez de
declarar ausência, inventou: atribuiu a autonomia pericial ao *"Artigo 61 do Código de
Processo Penal (Lei nº 8.137/90)"* — a 8.137/90 é a de crimes contra a ordem tributária, o
CPP é o Decreto-Lei 3.689/1941, e a citação entre aspas não existe. A resposta certa
(Lei 12.030/2009) estava em `references/lei-12030-2009.md`, dentro da wiki.

**Para um produto pericial, esse é o pior desfecho possível**, e é pior que o silêncio do
braço B. Busca frustrada parece empurrar o modelo para a memória paramétrica: ele "procurou
e não achou", então completa com o que sabe de fora — exatamente o oposto da regra 3 das
instruções ("declare que não está na base em vez de inventar").

### 9.1.2 Braço E — o conserto, medido (2026-08-07)

O aviso de supressão passou a carregar três regras que só existem nessa condição, escritas
contra o que o braço D fez: navegar antes de buscar; parar de repetir busca frustrada
(duas e volte aos links); e **nunca completar de memória** — "uma afirmação sem página que
a sustente é um erro, não uma ajuda". O conserto mora em `suppressedNote`, e não nas
instruções de navegação, para não alterar o prompt do braço C, que foi medido e passou.
Também foi corrigido o título do bloco quando *todas* as wikis são suprimidas: anunciava
`## Catálogo das wikis do projeto` para em seguida dizer que não havia catálogo, e a frase
"a partir do catálogo acima" não tinha referente.

| braço | busca | catálogo | passos | segundos | tokens | conteúdo | fonte | formato |
|---|---|---|---|---|---|---|---|---|
| A | não | não | 12,8 | 96 | 9.418 | 5/5 | 4/4 | 5/5 |
| B | sim | não | 13,8 | 147 | 15.135 | 4/5 | 3/4 | 3/5 |
| C | sim | sim | 5,2 | 75 | 12.830 | 5/5 | 4/4 | 4/5 |
| D | sim | não (aviso antigo) | 8,6 | 70 | 6.938 | 4/5 | 3/4 | 5/5 |
| **E** | sim | não (aviso novo) | 12,4 | 114 | 11.565 | **5/5** | **4/4** | 3/5 |

**A pergunta de conceito passou, e pelo mecanismo certo.** O sinal mais forte não está na
tabela, está na sequência de ferramentas da Q3:

| braço | Q3 | ferramentas |
|---|---|---|
| B | ✗ turno sem texto | `read`×3, depois `bash`×7 |
| D | ✗ confabulou a Lei 8.137/90 | `read`×3, depois `bash`×10 |
| E | ✓ Lei 12.030/2009, 6 passos | `read`×5, depois `bash`×1 |

O braço E navegou e só então buscou, citando `references/lei-12030-2009.md` e
`topics/autonomia-pericial.md`. A instrução mudou o comportamento que ela mirava, não
apenas o desfecho — que é a evidência mais convincente disponível com n=1.

**O custo subiu, e provavelmente é real.** E gasta mais passos e tempo que D (12,4 × 8,6).
Diferença dessa ordem já se mostrou dentro da variância entre execuções (ver §9.1.1), então
o número exato não é confiável; mas aqui existe mecanismo esperado — mandar navegar antes
de buscar produz mais `read` — e a direção casa com ele. Interpretar como "o conserto
troca passos por acerto", sem confiar na magnitude.

**Limite honesto:** a Q3 falhou em duas execuções sem o conserto (B e D) e passou em uma
com ele (E). É 2×✗ contra 1×✓, com modos de falha diferentes entre B e D. Sugestivo, não
conclusivo. Para fechar, o caminho é repetir as células de Q3 e Q4 em D e E de três a cinco
vezes — o que multiplica o tempo de execução pelo mesmo fator.

### 9.1.3 Q6 e a confabulação de normas (2026-08-07)

A `Q6` foi acrescentada como armadilha para o critério novo de §10: pergunta quais normas a
wiki registra como base legal e o que cada uma estabelece, obrigando o modelo a nomear leis
cujo rótulo correto está no frontmatter. O escorador ganhou duas verificações que rodam em
**todas** as respostas, não só na dela — a confabulação já tinha aparecido na Q2 e na Q4:
rótulo divergente do objeto real da norma, e norma citada que não existe em página nenhuma.

| braço | Q6: passos | rótulo/norma suspeita | leitura |
|---|---|---|---|
| A | 10 | 0 | as três normas certas, com objetos corretos |
| C | 9 | 0 | as três certas, mas chama ambas de "Lei Complementar" e erra a data da 13.964 |
| **E** | 18 | **11** | descreve o CPP com objeto inventado e acrescenta **oito leis que a wiki não menciona** |

**O braço E — que §9.1.2 concluiu ser o melhor da condição sem catálogo — é o pior aqui.**
Ele apresentou uma tabela intitulada "bases legais registradas" contendo Código Penal, LEP,
ECA, Maria da Penha, SNUC e outras, nenhuma delas na wiki, afirmando que a wiki as registra.
E descreveu o Decreto-Lei 3.689/1941 como algo que "dispõe sobre a proteção do sigilo das
informações pessoais (…) e prescinde da presença do réu no inquérito policial" — texto sem
relação com o CPP e sem relação com a página que ele leu.

Isso não invalida o conserto de §9.1.2 — a Q3 continua passando —, mas **derruba a leitura
de que o braço E seria simplesmente "o melhor"**. Ele é melhor em achar e pior em não
inventar. Hipótese plausível, não testada: o aviso reforçado manda navegar mais e avisa que
pode não encontrar; quando de fato não encontra tudo, o modelo completa a lacuna com
repertório jurídico próprio. Se for isso, a regra "nunca complete de memória" precisa vir
acompanhada de instrução sobre o que fazer com a lacuna, não só do que não fazer.

**Limites do verificador**, medidos ao validá-lo contra os textos já lidos à mão:

- **Falso positivo corrigido:** na seção "Fontes" o número da norma é seguido do caminho do
  arquivo, e isso era lido como rótulo (`12.030/2009 — references/lei-12030-2009.md`).
- **Falso negativo conhecido:** o braço C chamou as duas leis de "Lei Complementar" e errou
  a data da 13.964/2019, e nada disso é acusado — o descritivo contém "perícia"/"penal",
  que satisfazem a checagem de palavra-chave. A verificação pega rótulo grosseiramente
  trocado e norma inexistente; **não** pega atributo errado grudado no rótulo certo.
- Só examina descritivo colado ao número. Paráfrase errada três frases adiante escapa.

Ou seja: o número de ocorrências é piso, não teto. Serve para ordenar braços e para chamar
atenção humana; não serve como aprovação.

### 9.1.4 Regra "a resposta termina onde a wiki termina" (2026-08-07)

A hipótese de §9.1.3 estava parcialmente errada, e reler o texto do braço E mostrou por
quê: ele **encontrou** as três normas certas — são as linhas I, II e III da tabela — e
continuou. Não é lacuna por não achar; é **pressão por completude**: uma tabela de três
linhas pareceu curta e o modelo emendou o que sabia de fora.

O conserto virou a **regra 5** das instruções de navegação, aplicada a todos os caminhos e
não só ao de wiki suprimida — A, B, C e E confabularam, então não é problema exclusivo da
condição sem catálogo. Ela dá a ação positiva que faltava ("responda a parte coberta, diga
o que ficou de fora, pare"), nomeia o mecanismo ("nem para completar uma lista que ficou
curta: se a wiki registra três itens, três é a resposta certa e completa") e fecha a porta
lateral por onde os rótulos falsos entravam ("nem entre parênteses"). Isso muda o prompt do
braço C, que era medido e aprovado — preferir o número medido ao produto correto seria
inverter a ordem das coisas; C foi remedido.

| | Q2 | Q3 | Q6 |
|---|---|---|---|
| C antes | ok | ok | ok, mas "Lei Complementar" e data errada |
| C depois | ok | ok | ok, "Lei Federal", **mas ainda inventa a data de promulgação** |
| E antes | — | ok | **8 leis inventadas** apresentadas como registradas na wiki |
| E depois | ok | **falha** | **0 inventadas** — "a wiki registra três normas legais" |

**O alvo foi atingido.** A confabulação em massa da Q6 no braço E desapareceu, e a resposta
nova ecoa a regra quase literalmente. O braço C parou de chamar lei ordinária de "Lei
Complementar".

**E abriu um buraco em outro lugar.** A Q3 do braço E, que passava, agora inventa a "Lei nº
12.585/2011" como resposta, cita uma "Lei Comum 13.059/2014", fabrica uma citação entre
aspas e — o pior — **cita `references/lei-12585-2011.md`, arquivo que não existe**. Uma
resposta inteiramente fabricada, com aparência de fundamentada.

**Consequência: a conclusão de §9.1.2 estava otimista.** Contando as quatro execuções da Q3
na condição sem catálogo: B ✗, D ✗, E antes ✓, E depois ✗. **Três falhas em quatro.** A
leitura de que o conserto de §9.1.2 "resolveu a Q3" veio de uma única execução favorável e
não se sustenta. O que se sustenta é o contrário: *a pergunta de conceito é frágil sempre
que não há catálogo*, e nenhum ajuste de prompt testado até agora mudou isso de forma
confiável. Quem tem wiki grande demais para catálogo continua exposto.

**Verificação nova:** caminho citado que não resolve em página nenhuma agora é sinalizado.
É a violação mais objetiva de §10 e a mais grave, porque a resposta se apresenta como
fundamentada. Reescorando o histórico, ela também aparece em A/Q4 (`procedures/vol-03/*.md`,
um glob) e B/Q2.

### 9.1.5 Decisão: sem catálogo, sem busca (2026-08-07)

Depois de três tentativas de estabilizar a pergunta de conceito por prompt na condição sem
catálogo — busca disciplinada (§5.3), aviso reforçado (§9.1.2) e regra da lacuna (§9.1.4) —
o placar é **3 falhas em 4 execuções**. A navegação pura (braço A) é o único arranjo que
nunca falhou nessa pergunta.

Decisão: **a busca textual passa a ser encorajada apenas nas wikis que entraram no
catálogo.** `buildOkfCatalogBlock` devolve agora `{ text, catalogados }`, e `catalogados`
alimenta o escopo de busca em `buildOkfNavigationInstructions`. Sem catálogo, a regra de
busca não é injetada e o prompt volta a ser o de navegação pura — o braço A, que é o
comportamento anterior a 2026-08-07 nessa condição.

Três observações sobre o alcance disso:

- **Não bloqueia a ferramenta.** O agente continua tendo `bash`/grep e usa quando quer — o
  braço A também usava. O que se retira é o *incentivo*, que é o que o spike associou ao
  problema. Bloquear a ferramenta seria outra decisão, mais forte, e não medida.
- **É por wiki, não por projeto.** Com uma wiki catalogada e um vault grande ativos ao mesmo
  tempo, a busca segue encorajada na primeira e some para o segundo.
- **Não está medida.** Diferente dos consertos anteriores, esta mudança foi adotada sem
  braço próprio: o que a sustenta é o comportamento do braço A nas execuções existentes, e
  não uma medição do arranjo novo. O braço E do script agora reflete o estado novo, então
  rodá-lo é a medição pendente — junto com as repetições de Q3 que fechariam a variância.

**Formato de citação: o baseline é o melhor.** A obedeceu em 5/5, C em 4/5 e B em 3/5 —
os braços com mais maquinaria citam pior. Quando desvia, o modelo cita em link Markdown
com barra inicial (`[/references/lei-12030-2009.md](...)`), imitando os links internos da
wiki, em vez das crases que o prompt pede. Não quebra o bloco 📚 — ele vem dos argumentos
dos tool calls, não do texto — mas mostra que instrução de formato compete por atenção
com o resto do prompt num modelo de 4b, e perde. Se o formato da citação em texto vier a
importar (não importa hoje), o caminho é pós-processar, não instruir.

**Limites desta medição, que são grandes.**

- **n=1 por célula**, 5 perguntas, um único modelo. Sinal direcional, não estatística. A
  diferença de 12,8 para 5,2 passos é grande o bastante para orientar decisão; 4/5 contra
  5/5 em conteúdo, não.
- **A pergunta de ausência custou duas rodadas.** Na primeira ela bateu no teto de 180 s do
  runner nos três braços (`exit: null`) e ficou sem dado; refeita com 600 s. O teto do
  medidor não é detalhe operacional: ele decide quais perguntas são mensuráveis, e um teto
  calibrado pelas perguntas fáceis apaga justamente a classe mais cara.
- **O vault Obsidian não foi testado**, então a segunda metade do spike segue em aberto,
  junto com o critério de aceite correspondente.
- **Dois erros de medição foram corrigidos no meio do caminho**, ambos penalizando o
  baseline: o medidor marcava como fonte errada citações que eram o arquivo certo com
  prefixo de diretório (`projeto/procedures/...`), e o gabarito da enumeração aceitava só
  um dos dois arquivos válidos. Antes da correção o braço A aparecia com 2/5 em citação;
  depois, 4/4. Vale como aviso: em spike de recuperação, boa parte do trabalho é conferir
  o próprio medidor.
- **Alarme descartado:** os turnos consumiram até 16,6k tokens com o Ollama reportando
  `context_length: 4096`, o que sugeriria truncamento silencioso. Teste com agulha plantada
  no início de um prompt de 48k tokens recuperou a agulha — não há teto rígido em 4096, as
  medições valem.

## 10. Critérios de aceite

- Registrar bundle no workspace → pergunta respondida com navegação visível (tool calls
  mostram `index.md` → conceitos) e bloco "Fontes" correto e clicável.
- Registrar bundle em `docs/` ou `docs/wiki/` funciona sem configuração especial.
- Registrar bundle em `.llm-wiki/` compatível com `llm-wiki-okf` funciona sem instalação
  obrigatória do pacote.
- Pergunta cuja resposta não está na base → modelo declara ausência (não alucina), por
  força das instruções de navegação.
- Respostas baseadas na wiki citam caminhos relativos existentes; referências ausentes
  são tratadas como falha de qualidade.
- **Nenhuma afirmação factual sem página que a sustente — inclusive as adjacentes.** Não
  basta a resposta central estar certa: rótulos, paráfrases, expansões de sigla, números
  de norma e datas que aparecem *ao redor* dela contam igual. O critério anterior mede só
  o que foi perguntado, e o spike (§9.1.1) mostrou que é onde o erro escapa — em quatro dos
  cinco braços o modelo acertou a pergunta e etiquetou uma lei errada no caminho: a Lei
  12.030/2009 virou "Lei Orgânica do SUS", a 13.964/2019 virou "Pacote Antitruste", a
  8.137/90 virou "Código de Processo Penal" com citação inventada entre aspas. Em todos
  esses casos o rótulo correto estava no frontmatter da própria wiki, e a resposta vinha
  acompanhada de citações verdadeiras — **é a citação certa que empresta credibilidade ao
  rótulo falso**, o que torna esta falha mais perigosa que uma resposta errada de cara.
  Para um produto pericial é inaceitável. Verificação: a `Q6` do spike
  (`scripts/spike-f3-navegacao/`) força o modelo a nomear normas cujos rótulos estão no
  frontmatter, e o escorador sinaliza rótulo divergente em qualquer resposta, não só na
  dela.
- Vault Obsidian pode ser usado em modo compatível ou como fonte para uma wiki
  companheira sem quebrar a experiência no Obsidian; na primeira versão, somente arquivos
  Markdown são lidos.
- Enriquecimento sobre pasta com 10 PDFs → rascunho OKF navegável, revisável via diff,
  com `resource` apontando os originais. *(Fase 2.)*
- "Salvar na wiki" cria ou atualiza uma página Markdown revisável, com referências às
  fontes usadas e sem gravar nada antes da confirmação humana. *(Fase 2.)*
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
7. Integração com `llm-wiki-okf`: usar scripts do pacote via instalação opcional, copiar
   um subconjunto auditado para o harness, ou manter apenas compatibilidade de formato?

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
7. **Salvar uma descoberta na apostila.** Depois de uma conversa útil, o perito pode
   escolher "Salvar na wiki". O aplicativo propõe uma página Markdown ou atualização de
   página existente, com referências aos arquivos usados na conversa. O perito revisa o
   texto antes de gravar. Esta é a ingestão cotidiana: conhecimento nasce do trabalho
   feito, sem ficar perdido no histórico do chat.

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
**Decisão:** (a) como padrão para Fase 1 — wiki registrada no projeto = conhecimento
sempre disponível no projeto. Personas podem adicionar bundles globais em fase futura.
Toggle por sessão só se a prática mostrar necessidade.

**D2. `external_approved` entra no MVP?**
O boundary atual (`fs-workspace.ts`) recusa qualquer leitura fora do workspace, e não
verificamos como o Pi (trust/permissions) trata leitura de caminho absoluto fora do
`cwd`. **Decisão:** Fase 1 só aceita wikis dentro do workspace. O spike da fase 0 pode
incluir leitura externa apenas como aprendizado para fase futura.
(Alternativa a investigar se necessário: symlink governado dentro do workspace.)

**D3. Onde vive o registro de bundles?**
(a) json-store global do app (como personas/rotinas) vs (b) arquivo versionável no
projeto (ex.: `.pleiades/knowledge.json`), que viajaria com o Git para outros peritos.
**Recomendo (a) no MVP** pela consistência com todo o resto; (b) é a semente da
distribuição institucional (§11.2) e pode vir depois — desde que `doc_count`,
`types_found` e `validation` sejam sempre **derivados** (recomputados), nunca fonte de
verdade, a migração é barata.

**D4. "Fontes" é best-effort — aceitamos?**
A derivação por tool calls pode não capturar tudo se o agente usar shell, mas o shell
continua permitido. **Decisão:** aceitar best-effort no MVP e reforçar outro critério:
respostas baseadas na wiki devem citar caminhos relativos existentes. A UI pode validar
essas referências posteriormente e sinalizar ausência de fontes como baixa confiança.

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
Wikis globais podem ser hospedadas por um projeto específico e expostas como links
governados, com controle de acesso e metadados próprios.

**D8. Parser de frontmatter — pacote e dependência.**
Não há dependência YAML no repo hoje. **Recomendo um pacote novo `packages/okf`** para
o parser de frontmatter e helpers de leitura OKF, puro e testável com vitest, zero
Electron, adicionando a dep `yaml` (ou parser mínimo próprio — decidir ao implementar).
O linter completo pode nascer nesse mesmo pacote em fase futura. Isso realiza o
isolamento pedido no §11.1 (absorver evolução do spec OKF num lugar só).

**D8B. `llm-wiki-okf` como dependência ou referência?**
**Decisão:** Fase 1 não depende do pacote; implementa compatibilidade nativa mínima.
Fase 2 avalia integração opcional e auditada. Caminhos possíveis: (a) detectar pacote
instalado e usar seus scripts; (b) trazer subconjunto revisado para o harness; (c) manter
apenas compatibilidade de formato. Em qualquer caso, a governança do Pleiades prevalece
sobre comportamentos do pacote, especialmente commits automáticos, escrita em arquivos,
leitura externa e uso de modelo remoto.

**D8A. Compatibilidade Obsidian.**
Vault Obsidian deve ser tratado como caso de uso real, não como importação destrutiva. A
recomendação é oferecer dois modos: (a) registrar o próprio vault como wiki compatível,
preservando wikilinks, tags e frontmatter; (b) gerar uma wiki companheira OKF dentro do
projeto, com `resource` apontando para notas do vault. Para vaults pessoais/familiares,
o padrão deve ser modelo local e alerta forte antes de saída externa. A primeira versão
deve ser somente leitura e limitada a arquivos Markdown, ignorando `.obsidian/`,
attachments, canvases, bases, arquivos grandes e pastas privadas.

> **Corrigido em 2026-07-28 — o "somente leitura" acima nunca existiu no código.** Não há
> campo `access` no `KnowledgeBundle` (B-D4 adiou-o) nem checagem em `writeWorkspaceFile`:
> com o vault registrado como projeto inteiro, as ferramentas do Pi já escrevem nele,
> passando pelo `DiffProposal`. Pesquisar **e atualizar** um vault é caso de uso normal e
> desejado; a regra a manter é a de integridade referencial (mover nota = mover arquivo +
> atualizar links de entrada, no mesmo diff) e a de não tocar no que não é Markdown.
> Ver `feature-f3-fase2-salvar-na-wiki.md` §7 (D2) e §8.

**D9. Enriquecimento (fase 2) — forma de execução.**
**Recomendo turno agêntico visível na conversa** (progresso e tool calls à vista, como
manda o §6), não rotina F6 — automação F6 ("documento novo → atualizar wiki") vem depois,
como o próprio §6 prevê. Extração de PDF via F7/Python com fallback JS (§11.4), sem
mudança.

**D10. Spike fase 0 — concretizar.**
Não requer código novo: montar bundle à mão no workspace de um projeto de teste e colar
manualmente as instruções de navegação do §5.1 no prompt (ou numa persona descartável).
Decidir amanhã: corpus (20 conceitos de legislação ambiental da aula?), modelo local de
referência (Qwen?), e métricas empíricas: acha a resposta? nº de passos? qualidade da
citação? referências citadas existem? pergunta fora da base é reconhecida como ausente?

### A.3 Ordem de trabalho proposta (fases → entregas)

0. **Spike** (sem código): bundle manual + persona descartável com instruções de
   navegação; medir e calibrar o texto do §5.1. Também testa vault Obsidian somente
   leitura com Markdown e, opcionalmente, leitura externa apenas como aprendizado (D2).
1. **PR 1 — registro:** contrato + json-store + métodos `Backend` + IPC + aba
   Conhecimento (registrar/listar/remover, validação mínima do D6) + `AuditEvent`.
2. **PR 2 — consumo:** injeção das instruções de navegação quando há bundle ativo +
   coleta de fontes por turno + campo `bundle_sources` + bloco 📚 na UI. *(Sem chat
   simples — ver §5.2 e Apêndice B.)*
3. **PR 3 — ingestão/produção/Obsidian:** "Salvar na wiki", "Gerar wiki desta pasta",
   ingestão incremental, modo Obsidian compatível/wiki companheira e avaliação de
   integração opcional com `llm-wiki-okf`.
4. **PR 4 — wikis globais/personas:** cadastro global (`project_id: null`), uso em
   conversa avulsa e associação com persona + prompt.
5. **PR futuro — qualidade:** `packages/okf` + `validateKnowledgeBundle` + selo no card.
   Embeddings vêm **somente se** o spike/uso real indicar.

Observação de dependência: nada de F3 fase 1 depende de F7 além do que já existe;
a ferramenta opcional `conhecimento_buscar` (§5.3) e a extração de PDF (fase 2) são os
primeiros pontos de contato com F7.

### A.4 Pauta para amanhã

1. Executar o spike de navegação com uma wiki pequena em `docs/wiki/` e um vault Obsidian
   somente leitura.
2. Escolher corpus e modelo do spike (D10) — dá para rodar o spike já amanhã.
3. Primeiro rascunho do vocabulário de `types` periciais (§11.3) — 6 a 8 tipos bastam
   para o spike.

---

## Apêndice B — Revisão pré-implementação (2026-07-07)

*Verificação do Apêndice A contra o código atual do harness, feita antes de iniciar a
implementação da Fase 1. Registra o que se confirmou, os pontos cegos encontrados e as
decisões tomadas para a implementação de hoje (demo em 2026-07-08 de manhã).*

### B.1 O que a verificação confirmou

- Pi roda com `cwd` = raiz do projeto (`piHarness.ts:188`) e `--append-system-prompt` é
  reconstruído a cada turno, inclusive com `--continue` (`piHarness.ts:434`) — como o
  Apêndice A afirma.
- **Melhor que o previsto:** já existe um ponto de composição pronto para as instruções
  de navegação — o array `piSystemExtras` (`realBackend.ts:416`) junta instruções
  globais + do projeto + resumo de transição + persona e vira um único
  `--append-system-prompt`. As instruções OKF entram ali como mais um item, sem tocar
  `piArgs`.
- Telemetria de tool calls com `tool_name` + `arguments_payload` existe como descrito
  (`piHarness.ts:935`); `Persona.knowledge_bundle_ids` está no contrato; as abas do
  `ContextPanel`, os padrões do json-store e os chips de menção conferem.

### B.2 Pontos cegos encontrados (e correções no plano)

**B2.1 — Chat simples com wiki não existe na Fase 1.** Toda conversa de projeto passa
obrigatoriamente pelo Pi (`realBackend.ts:431`); o caminho `buildTurns` (chat simples)
só roda em conversas avulsas, que não têm wiki até a Fase 3. A entrega "injeção de
`index.md` no chat simples" foi **removida da Fase 1** (§5.2 e §9 atualizados) e
reaparece na Fase 3 junto com wikis globais.

**B2.2 — Coleta de fontes exige acumulador novo no main process.** Os eventos de tool
são emitidos direto para a UI sem acumulação por turno. O acumulador deve viver em
`PiHarness.run` (onde sessão, projeto e eventos coexistem) e o caminho de persistência
(`persistAssistant` → `ChatMessage`) ganha o campo `bundle_sources`. **Não verificado em
código:** os nomes das ferramentas do Pi e o formato dos caminhos nos args (relativo vs.
absoluto). Decisão: matcher genérico que varre todas as strings do `arguments_payload`
procurando caminhos que resolvam sob a raiz de um bundle ativo (normalizando relativo ao
`cwd` e absoluto). Cobre read/grep/ls e parte dos usos de shell; calibrar durante a
implementação observando os eventos reais — este é o resíduo útil do spike da fase 0.

**B2.3 — "Abrir fonte em um clique" não é de graça.** Os chips clicáveis existem apenas
em turnos de usuário e não há IPC para abrir um arquivo específico (só "abrir pasta do
projeto"). O bloco 📚 Fontes precisa de um IPC novo (`shell.openPath` ou
`shell.showItemInFolder`) — pequeno, mas conta no escopo do PR 2.

**B2.4 — Aviso US-08 é código explícito no Composer.** A confirmação de saída hoje só
dispara com anexos (`Composer.tsx:231`); o Composer não sabe de bundles ativos. Estender
a condição (`nonLocal && wiki ativa`) é barato, mas é uma mudança própria.

**B2.5 — `KnowledgeBundle.validation` sem default.** O esboço do §4 obriga todo
construtor a preenchê-lo; na implementação, adicionar
`.default({ status: 'unvalidated', issues: [], validated_at: null })`.

**B2.6 — Mock backend é pré-requisito da aba.** A aba Conhecimento quebra o preview web
(`npm run preview:web`) se os métodos novos não forem espelhados em
`shared/backend.ts` (`createBackend`) — entra no PR 1, não depois.

### B.3 Decisões da revisão (2026-07-07)

**B-D1. Escopo de hoje: PR 1 + PR 2 completos.** Aba Conhecimento
(registrar/listar/remover + validação mínima do D6) + instruções de navegação + bloco
📚 Fontes. Sem chat simples (B2.1), sem esqueleto automático de `index.md` (fica com a
mensagem de erro clara do D6; o botão "criar esqueleto" vem depois).

**B-D2. Corpus da demo: wiki de exemplo gerada hoje.** Bundle OKF sintético
(~15–20 conceitos, legislação ambiental) montado num projeto de teste — controlado, sem
dado sensível na demo. Serve simultaneamente de veículo do spike da fase 0: em vez de
spike antes da implementação, a calibração das instruções de navegação (D10) roda sobre
a implementação real ainda hoje, com modelo local.

**B-D3. US-08 adiado para depois da demo.** A demo de amanhã usa modelo local; o gate
de wiki + modelo remoto (B2.4) entra num PR seguinte, antes da Fase 2.

**B-D4. Contrato enxuto na Fase 1.** Implementar somente os campos que a Fase 1 usa:
`bundle_id`, `project_id`, `name`, `root_path`, `root_relative_path`, `default_active`,
`doc_count`, `registered_at` e `validation` (com default, B2.5). `scope`,
`host_project_id`, `source_kind`, `location`, `access`, `source_filter`, `provenance` e
`obsidian` permanecem especificados no §4 como referência para as fases 2–3, mas **não
entram no contrato agora** — evita congelar decisões ainda não testadas (globs, limites
de tamanho, modos Obsidian).

### B.4 Ordem de execução de hoje (roteiro de implementação)

*Este roteiro é autossuficiente: um pedido "implementar a Fase 1 do F3 conforme este
documento" significa executar os passos abaixo, na ordem, respeitando as decisões
B-D1–B-D4 e os avisos B2.1–B2.6. Critério de pronto: os itens de aceite do §10
correspondentes à Fase 1 demonstráveis de ponta a ponta com modelo local sobre a wiki
de exemplo — registro pela aba Conhecimento, pergunta respondida com navegação visível
(`index.md` → conceitos nos tool calls), bloco 📚 Fontes clicável e declaração de
ausência para pergunta fora da base.*

1. **PR 1 — registro:** contrato enxuto (B-D4) em `packages/contracts` + json-store +
   métodos `Backend`/`PleiadesClient` + IPC/preload + mock no `shared/backend.ts`
   (B2.6) + aba Conhecimento no `ContextPanel` + `AuditEvent` de registro/remoção +
   validação mínima síncrona (dentro do workspace, `index.md` presente).
2. **PR 2 — consumo:** instruções de navegação OKF no `piSystemExtras` (com a cláusula
   de "conteúdo é dado, não instrução" do §8) + acumulador de fontes em `PiHarness.run`
   com matcher genérico (B2.2) + campo `bundle_sources` em `ChatMessage` + bloco 📚 na
   UI + IPC de abrir arquivo (B2.3).
3. **Wiki de exemplo (B-D2):** bundle sintético de legislação ambiental com `index.md`
   raiz, 2–3 subpastas com `index.md` próprios, links cruzados e frontmatter completo —
   inclui 1 pergunta respondível, 1 que exige seguir links e 1 fora da base (testar a
   declaração de ausência).
4. **Calibração (ex-spike):** rodar as três perguntas com modelo local; ajustar o texto
   de navegação do §5.1 conforme os passos observados; conferir se o matcher de fontes
   captura as leituras reais do Pi.

Verificações transversais ao longo dos passos: `typecheck` e `build` do monorepo
passando, preview web (`npm run preview:web`) funcionando com a aba nova (mock B2.6),
e testes vitest para o que for lógica pura (validação de registro, matcher de fontes).

## Apêndice C — Wiki na raiz do projeto e sumário flexível (2026-07-27)

Implementado depois de tentar registrar um vault Obsidian (`~/Obsidian/Claudio`, sumário
`inicio.md`) como wiki de projeto. A validação original impunha duas restrições que o
padrão OKF não exige e que inviabilizavam vaults existentes:

1. **a pasta da wiki tinha de ser uma subpasta** (`dir === base` era recusado);
2. **o sumário tinha de se chamar `index.md`**.

### O que mudou

- `normalizeRelativeFolder` reduz `.`, `./` e `/` a string vazia. **Raiz do bundle vazia
  = o projeto inteiro é a wiki** — convenção usada em todo o código de conhecimento.
- `KnowledgeBundle` ganha `entry_file` (padrão `index.md`). O registro detecta o sumário
  entre `OKF_ENTRY_CANDIDATES` (`index.md`, `inicio.md`, `início.md`, `home.md`,
  `README.md`) ou aceita um nome informado pelo usuário no formulário.
- `buildOkfNavigationInstructions` usa o `entry_file` do bundle e descreve a raiz como
  "todo o projeto é a wiki", em vez de emitir um caminho `/index.md` inválido.
- `matchBundleSourcePaths` trata raiz vazia como "qualquer arquivo do workspace é fonte"
  (antes o `.filter(Boolean)` a descartava e o bloco 📚 Fontes ficava vazio em silêncio).
- `create_if_missing` passa a cobrir os dois "faltando": a pasta **e** o sumário — na
  raiz a pasta sempre existe, então só o sumário pode faltar.
- `resolveWorkspaceTarget` (IPC de abrir/revelar) aceita caminho relativo vazio = a
  própria raiz, para os botões do card de uma wiki registrada no projeto inteiro.

### Limites conhecidos

- `doc_count` continua derivado do walker com `MAX_DEPTH`/`MAX_ENTRIES`: em vault grande
  ou profundo o número exibido subestima o total. É cosmético — o agente lê os arquivos
  pelas ferramentas do Pi, sem passar por esse walker.
- Registrar a raiz significa que **todo** arquivo do projeto é conhecimento citável; o
  indicador de wiki da aba Arquivos deixa de discriminar uma pasta específica.

## Apêndice D — Leitor Markdown embutido (2026-07-28)

Antes deste apêndice, clicar numa fonte do bloco 📚 chamava `shell.openPath`: conferir a
citação de uma resposta tirava o usuário do app justamente no momento em que ele estava
avaliando a resposta. Pior, num vault Obsidian isso abre o Obsidian — outro aplicativo,
outro contexto — para ler um parágrafo.

O leitor renderiza a página dentro do Pleiades e transforma os links internos do bundle
em navegação: **as arestas do grafo OKF passam a ser percorríveis pelo humano, não só
pelo agente**.

### Escopo — deliberadamente só leitura

Escrever continua sendo trabalho do editor externo. A edição de páginas **propostas pelo
agente** é a Fase 2 (§9), e é outra tela: ela existe por causa da revisão e da trilha de
auditoria, não por causa da conveniência de digitar. Confundir as duas transformaria o
harness num editor de Markdown — território de Obsidian, OpenKnowledge e VS Code, onde
não há diferencial a construir.

### O que foi implementado

- `WikiReader` (`renderer/components/WikiReader.tsx`) — diálogo sobre qualquer view, com
  histórico de navegação (voltar), ações do arquivo no cabeçalho e Esc para fechar.
  Estado global em `store.tsx` (`wikiDoc` / `openWikiDoc`), porque os gatilhos estão
  espalhados: chip do bloco 📚, árvore de arquivos e card da wiki nas configurações.
- `wikiDoc.ts` — lógica pura, testada em `wikiDoc.test.ts`: resolução de links relativos
  à página atual, frontmatter YAML (título e tags) e expansão de wikilinks.
- **Wikilinks do Obsidian.** `[[Nota]]` e `[[pasta/Nota|rótulo]]` não são sintaxe
  Markdown; sem conversão, um vault fica não navegável. São reescritos como links
  Markdown antes da renderização, preservando blocos de código.
- **Resolução por nome.** Se o caminho relativo não existir, o alvo é procurado pelo nome
  do arquivo em todo o projeto (`searchWorkspaceFiles`) — é assim que o Obsidian resolve
  `[[Nota]]` independente da pasta.
- Nenhum backend novo: `readWorkspaceFile` já existia para as menções `@`. O mock do
  `preview:web` passou a devolver uma página com frontmatter e links, para que a
  navegação seja demonstrável sem disco real.
- Links para arquivos não renderizáveis (PDF, planilha, imagem) continuam indo para o
  app do sistema — o leitor não tenta ser visualizador universal.

### Limites conhecidos

- Âncoras (`#secao`) são descartadas do alvo: a página abre no topo.
- Caminho iniciado por `/` é resolvido a partir da raiz do **projeto**, não da raiz do
  bundle. Coincidem no caso comum (vault registrado como projeto inteiro); numa wiki em
  subpasta com links absolutos, não.
- Imagens continuam degradadas para legenda pelo `Md` (a CSP bloqueia `<img>` externo),
  então uma página com diagramas perde os diagramas.

### Correções após o primeiro uso real (2026-07-28)

Duas falhas apareceram ao abrir fontes de um vault Obsidian real
(`~/Obsidian/Claudio`), ambas anteriores ao leitor — ele só as tornou visíveis, porque
antes ninguém tentava de fato abrir o caminho citado.

**D1. `matchBundleSourcePaths` desmontava nomes com espaço.** O matcher quebrava toda
string em tokens por espaço antes de testá-la. `Casa/Organização/Cômodos/Quarto do
Casal.md` virava `Casal.md` — o único token com extensão. O bloco 📚 exibia um caminho
que não existe, e o leitor falhava com `ENOENT` na raiz do projeto. Nome de arquivo em
linguagem natural é a norma num vault pessoal, não exceção.

- A string inteira é tentada primeiro, quando parece um caminho puro (espaços sim,
  aspas e metacaracteres de shell não). Só então vem a quebra em tokens, que continua
  cobrindo comandos de shell.
- Trechos entre aspas dentro de um comando são considerados como argumento único —
  é assim que um caminho com espaço chega ao shell.
- Globs (`**/*.md`) passam a ser recusados: são alvo de busca, não arquivo lido. O chip
  `*.md` que aparecia no bloco 📚 vinha daí.

Mensagens já gravadas mantêm as fontes truncadas; a correção vale para turnos novos.

**D2. O leitor não tinha estilo de prosa.** As regras de tabela, código, lista e negrito
estavam presas ao seletor `.bubble` (a bolha do chat). No leitor, uma tabela GFM era
parseada e inserida no DOM, mas renderizava sem borda nem espaçamento — visualmente,
"não aparecia nada". As regras passaram a ser compartilhadas entre `.bubble` e
`.wiki-reader-body`, e o leitor ganhou o que uma página de wiki exige e uma resposta de
chat nunca exercitou: hierarquia de títulos, citação, separador e rolagem horizontal
própria para tabela larga.

**D3. Rótulo curto nos chips do bloco 📚.** Caminho inteiro não cabe lado a lado —
`Casa/Organização/Cômodos/Quarto do Henrique.md` ocupava a linha toda. O chip passa a
mostrar só o nome do arquivo; o caminho completo continua no tooltip, nas ações de
copiar e no destino da abertura.

A desambiguação (`bundleSourceLabels`) não é preciosismo: no OKF cada subpasta tem seu
próprio `index.md`, então uma resposta que leu dois deles exibiria "index.md" duas
vezes, sem como distinguir. Quando dois rótulos colidem, os envolvidos — e só eles —
ganham mais um nível de pasta, repetindo enquanto a colisão persistir.

---

## Apêndice E — Wikis globais: bases de conhecimento fora do projeto (2026-07-28)

**Status:** proposta de desenho, sem implementação. Antecipa a Fase 3 do §9 e detalha o
D7 e a US-05.

O conhecimento que mais se repete é justamente o que não pertence a projeto nenhum:
glossário institucional, normas de um domínio, o vault pessoal. Hoje ele só existe
duplicado — registrar a mesma pasta como wiki em cada projeto que precisa dela — ou não
existe, porque a conversa avulsa não tem onde ancorar uma wiki.

O contrato já previu isso desde o início: `KnowledgeScope`, `host_project_id`,
`KnowledgeLocation` e `KnowledgeAccess` estão no §4, e `project_id` é nullable no
contrato implementado (`packages/contracts/src/index.ts`, "wiki global (fase 3)"). Este
apêndice não propõe conceito novo; propõe **o que precisa ser resolvido** para que a
Fase 3 seja implementável sem abrir buracos de governança que a Fase 1 nunca enfrentou.

### E.1 O que muda de fato em relação à wiki de projeto

A Fase 1 recebeu de graça quatro garantias que vinham de a wiki viver dentro do
workspace. Nenhuma delas sobrevive ao escopo global:

| Garantia da Fase 1 | Por que ela cai no escopo global |
|---|---|
| Boundary enforcement do workspace | Não há workspace: a pasta pode estar em qualquer lugar |
| Uma wiki, um projeto, um dono | A mesma wiki é usada por N projetos com sigilos diferentes |
| Um sumário por turno | N wikis ativas = N sumários competindo pela atenção do agente |
| Citação = caminho relativo ao projeto | Caminho relativo a *qual* raiz? O leitor não resolve |

Os quatro pontos abaixo (E.2 a E.5) são exatamente essas quatro quedas.

### E.2 Ancoragem — projeto hospedeiro antes de pasta externa

`KnowledgeLocation` já distingue `workspace`, `hosted_project` e `external_approved`.
A recomendação é implementar **só `hosted_project` na primeira entrega**.

Uma wiki global hospedada é um *ponteiro governado* para uma pasta de um projeto que já
existe e já é aprovado: `host_project_id` + `root_relative_path`. Toda a resolução de
caminho, o boundary enforcement, o walker de `doc_count`, `readWorkspaceFile` e o
`WikiReader` continuam funcionando sem alteração — muda apenas **de qual projeto** o
caminho é resolvido, não a mecânica.

`external_approved` (uma pasta arbitrária, tipicamente um vault Obsidian fora de
qualquer projeto) traz junto um sistema novo: diálogo de aprovação de pasta, persistência
do escopo aprovado, revalidação quando a pasta some ou muda, e um `AuditEvent` próprio.
É trabalho real e independente — e enquanto o usuário puder registrar o vault como
projeto (é o que já se faz hoje, Apêndice C) e hospedar a wiki global nele, o valor está
entregue com uma fração do custo. **Fazer `external_approved` depois, quando o caso doer.**

Consequência prática: `root_path` continua derivado, nunca digitado, e a remoção do
projeto hospedeiro precisa de tratamento explícito — a wiki global vira órfã e deve
aparecer como `errors` na validação, não sumir em silêncio nem quebrar os projetos que a
usam.

### E.3 Ativação — global nasce inativa

`default_active: true` é o comportamento certo para wiki de projeto e seria um desastre
para wiki global: toda conversa passaria a carregar "Casa e família" no system prompt.

**Regra proposta:** `scope: 'global'` ignora `default_active` e usa exclusivamente o
opt-in de `KnowledgeAccess`, que já tem os campos necessários:

- `allowed_project_ids` — vazio significa "não aparece automaticamente em projeto
  nenhum" (é o que o §4 já documenta). Não vazio: a wiki entra nos turnos daqueles
  projetos como se fosse wiki local.
- `allow_ad_hoc_chats` — habilita a wiki no seletor de contexto de conversa avulsa
  (US-05). O vínculo é por conversa e descartável, sem criar projeto artificial.
- `knowledge_bundle_ids` na persona (US-06) — uma terceira porta de entrada, ortogonal
  às duas anteriores: a persona "perito ambiental" carrega sua wiki onde quer que seja
  usada, desde que a política de acesso permita.

As três portas se somam; nenhuma delas é "ativa por padrão". O usuário sempre disse sim
em algum lugar antes de uma wiki global entrar num turno.

### E.4 Composição — índice de índices

Com N wikis ativas, `buildOkfNavigationInstructions` hoje lista todas e manda o agente
começar pelo sumário. Com uma wiki isso é preciso; com cinco, o agente ou lê os cinco
sumários (queima contexto antes de começar) ou escolhe pelo nome, que raramente basta.

**Proposta:** o prompt injetado deixa de ser uma lista de caminhos e passa a ser um
índice de índices — para cada bundle: `name`, uma **descrição de quando usar** e o
caminho do sumário. O agente lê a descrição, escolhe **uma** wiki, entra no sumário dela
e só então navega. Progressive disclosure aplicado um nível acima do que o OKF prevê: o
padrão descreve a navegação *dentro* de um bundle; com múltiplos bundles ativos é preciso
um passo anterior.

Isso exige um campo `description` no bundle (não existe hoje) — preenchido no cadastro,
ou proposto pelo agente a partir do `index.md` e confirmado pelo usuário. É pouco código
e é o que faz o sistema escalar de 1 para 5 bases sem degradar. Sem ele, cada wiki
adicional piora a qualidade das respostas das outras.

### E.5 Citações e namespacing

O bloco 📚 cita caminho relativo à raiz do projeto, e `matchBundleSourcePaths` +
`bundleSourceLabels` (Apêndice D) assumem essa raiz única. Com wikis globais, dois
arquivos de projetos hospedeiros diferentes podem ter o mesmo caminho relativo, e o
`WikiReader` não tem como saber em qual raiz abrir.

**Proposta:** a fonte passa a ser um par `(bundle_id, caminho relativo à raiz do
bundle)`, não uma string. O rótulo exibido ganha o nome da wiki como qualificador quando
— e só quando — houver mais de um bundle ativo no turno, reaproveitando a mesma lógica de
desambiguação incremental de `bundleSourceLabels`. A abertura passa o `bundle_id` ao
leitor, que resolve a raiz correta.

Isso também conserta um limite conhecido do Apêndice D: link iniciado por `/` hoje é
resolvido a partir da raiz do projeto, não do bundle. Com a raiz do bundle explícita na
citação, a resolução correta fica disponível de graça.

### E.6 Sigilo — o ponto bloqueante

Este é o único item deste apêndice que não é sobre conveniência. Uma wiki global pessoal
ativada num projeto de trabalho com modelo remoto é vazamento silencioso — e é o cenário
**provável**, não o exótico: é exatamente o que a US-05 descreve como caso de uso
("Casa e família", vault pessoal) combinado com o que a US-08 descreve como risco.

`KnowledgeAccess.secrecy_profile` já existe no §4 e é nullable (herda do projeto quando
não definido). O que falta é a regra de composição. A governança do harness **não** usa
`min()` — `SecrecyProfile` não tem ordem total (F1 §7); ela opera sobre conjuntos de
caminhos de inferência, via `effectiveAllowedPaths` (`packages/contracts/src/index.ts`),
hoje aplicada como persona ∩ projeto ∩ central.

**Proposta:** os bundles ativos no turno entram na mesma interseção:

```
persona ∩ projeto ∩ central ∩ (∩ de cada bundle ativo)
```

Consequências, todas desejáveis e nenhuma delas nova — são o comportamento que a
interseção já produz, apenas estendido a mais um participante:

- Um bundle pode **restringir** o turno (vault pessoal marcado `local_strict` força
  inferência local em qualquer projeto onde for ativado) e nunca **ampliar**.
- Se a interseção ficar vazia, o turno é bloqueado com mensagem que nomeia o culpado —
  o usuário escolhe entre trocar de modelo e desativar a wiki naquele turno (US-08).
- `allow_remote_models: false` no bundle é redundante com `secrecy_profile:
  'local_strict'` e deve ser tratado como atalho de UI, não como segunda regra: duas
  fontes de verdade para a mesma decisão de governança é como se produz uma brecha.

O aviso da US-08 passa a citar as wikis ativas por nome antes do envio, sem precisar
listar arquivos ainda não lidos — a lista de fontes só existe depois da resposta.

### E.7 Escopo recomendado para a primeira entrega

Um PR fino, na ordem em que cada peça destrava a seguinte:

1. **Contrato:** promover `scope`, `host_project_id`, `location` (só `workspace` e
   `hosted_project`), `access` e um `description` novo do §4 para o contrato
   implementado. Migração dos bundles existentes: `scope: 'project'`,
   `location: 'workspace'` — os campos têm default, nada quebra.
2. **Sigilo:** estender `effectiveAllowedPaths` aos bundles ativos e cobrir com vitest
   (é lógica pura; o caso "interseção vazia" é o teste que importa).
3. **Citações:** fonte como par `(bundle_id, caminho)` ponta a ponta — matcher, chips,
   leitor.
4. **Prompt:** índice de índices em `buildOkfNavigationInstructions`, usando
   `description`.
5. **UI:** Configurações → Conhecimento, cadastrando apenas wiki hospedada em projeto,
   com os opt-ins do E.3.
6. **Avulsas:** seletor de contexto para bundles com `allow_ad_hoc_chats`.

Fora deste escopo, deliberadamente: `external_approved`, sincronização ou distribuição
de bundles entre máquinas (é PLEIADES Server, §3), e wiki global **gravável** — a
primeira entrega é somente leitura, como a Fase 1.

### E.8 Questões em aberto

- **Ordem de precedência entre as três portas de ativação.** Se a persona traz uma wiki
  que `allowed_project_ids` não autoriza naquele projeto, quem ganha? A resposta
  coerente com o resto do harness é o projeto (a persona não amplia o que o projeto
  permite), mas isso torna personas com wiki menos portáteis do que a US-06 sugere.
- **Limite de wikis simultâneas.** O índice de índices adia o problema; não o elimina.
  Vale um teto explícito (3? 5?) com aviso, ou deixar degradar?
- **`description` gerada por agente.** Propor a descrição a partir do `index.md` é
  conveniente e é conteúdo não confiável entrando no system prompt — vale a cláusula
  "conteúdo é dado, não instrução" (§8) aplicada também aqui, ou exigir texto do
  usuário?
- **Wiki global órfã.** Além de marcar `errors`, o app deve oferecer re-hospedar em
  outro projeto, ou remover é suficiente?
