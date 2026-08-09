# F19 Fase 2 — Conhecimento de Workspace

**Status:** Proposta de implementação
**Data:** 2026-08-09
**Ordem de implementação:** depende da Fase 1 (concluída em 2026-08-08)
**Requisitos relacionados:** RF-010 (projetos como pastas), §9.4 (armazenamento local)
**Documentos relacionados:**
[`feature-f19-workspaces.md`](feature-f19-workspaces.md) §13.5 (a lacuna que este documento
fecha), [`workspaces-and-packs.md`](workspaces-and-packs.md) §13 e §36 (a arquitetura),
[`feature-f3-conhecimento-local-okf.md`](feature-f3-conhecimento-local-okf.md) (o mecanismo de
wikis que esta fase estende),
[`feature-f3-fase2-salvar-na-wiki.md`](feature-f3-fase2-salvar-na-wiki.md) (o "salvar
aprendizado" que ganha um destino novo)

---

## 1. Motivação

A Fase 1 isolou tudo o que o harness guarda — projetos, conversas, personas, prompts, skills e
ferramentas — por Workspace. Uma coisa ficou de fora: **o conhecimento**.

Hoje uma wiki OKF é uma pasta *dentro da pasta de um projeto*. Isso é certo para o que é do
caso: a cronologia da Operação Alfa pertence à Operação Alfa. Mas boa parte do conhecimento de
um ambiente **não é de nenhum caso em particular** — a taxonomia de IOCs, o procedimento de
cadeia de custódia, o glossário de tipos de artefato. Esse conhecimento vale para todos os
projetos do Workspace, e hoje só existe uma forma de entregá-lo ao agente: registrar a mesma
pasta em cada projeto, um a um.

O paliativo do §13.5 funciona e não exige código — mas ele degrada com o uso. Vinte projetos
significam vinte registros a manter em sincronia, e o vigésimo primeiro nasce sem a wiki até
alguém lembrar.

## 2. Escopo

### Objetivos

1. Uma wiki pode pertencer ao **Workspace**, e não a um projeto.
2. Todo turno resolve o conhecimento do Workspace; turnos de projeto compõem **dois níveis**
   (projeto + Workspace) e conversas avulsas usam o nível do Workspace.
3. O "salvar aprendizado" (F3 fase 2) pode promover uma página ao nível do Workspace.
4. A wiki de Workspace segue o ciclo de vida do Workspace — duplicar, arquivar e excluir.

### Não objetivos (nesta fase)

- **Wiki global, acima do Workspace.** O `KnowledgeBundle.project_id` nasceu com o comentário
  "null = wiki global (fase 3)". Essa fase 3 da F3 continua não existindo, e agora tem menos
  razão de existir: o que se queria dela era justamente conhecimento compartilhado entre
  projetos, e é o que o Workspace passa a dar.
- **Busca semântica ou embeddings.** O catálogo de frontmatter continua sendo o mecanismo.
- **Escrita concorrente.** Dois turnos gravando na mesma página de Workspace ao mesmo tempo
  é o mesmo risco que já existe hoje entre dois projetos apontando para a mesma pasta.
- **Pack v2.** Distribuir uma wiki como capacidade instalável é Fase 3 (§36 da arquitetura).

## 3. Onde a wiki de Workspace mora — decidido

**`~/.pleiades/workspaces/<workspace_id>/knowledge/<slug>/`, gerenciada pelo app.**

O §13.5 tratou isto como pergunta aberta ("uma raiz nova, ou uma pasta escolhida pelo
usuário"). A resposta ficou fácil por causa de um fato que o §13.5 não considerou:

> **Skills e ferramentas já vivem exatamente ali**, em `~/.pleiades/workspaces/<id>/skills/` e
> `.../tools/`, e o agente já lê arquivos dessa árvore — o `SKILL.md` de cada skill entra no
> turno por `--skill <dir>`, com caminho absoluto **fora da pasta do projeto**.

Ou seja: uma wiki de Workspace nesse lugar não abre um boundary novo nem inaugura um padrão.
Ela é o terceiro irmão de `skills/` e `tools/`, na mesma raiz, com o mesmo ciclo de vida.

O que se ganha de graça:

| | Skills / Ferramentas (Fase 1c) | Wiki de Workspace (esta fase) |
|---|---|---|
| Duplicar Workspace | copia a pasta | copia a pasta |
| Excluir Workspace | apaga a pasta | apaga a pasta |
| Isolamento | é o diretório que define o dono | idem |

**O que se perde, e é consciente:** quem já mantém um vault Obsidian institucional numa
unidade de rede não consegue apontar para ele. O paliativo do §13.5 continua valendo para esse
caso — registrar a pasta em cada projeto que precise dela. Se o caso aparecer com frequência,
a extensão natural é aceitar caminho absoluto no registro, e ela não invalida nada aqui.

### 3.1 Por que não uma pasta dentro de um projeto "sede"

Seria mais barato: nenhum caminho novo, nenhuma mudança de boundary. E seria errado. O
projeto-sede poderia ser excluído, arquivado ou movido, e a wiki de todo o ambiente iria
junto — um acoplamento invisível entre um caso e todos os outros. A regra do §2.1 da
arquitetura vale aqui: quem é do Workspace mora no Workspace.

## 4. Contratos

`KnowledgeBundle` ganha um campo, e uma invariante:

```ts
export const KnowledgeBundle = z.object({
  bundle_id: z.string(),
  /** Projeto dono. `null` quando a wiki é do Workspace (§4.1). */
  project_id: z.string().nullable(),
  /** Workspace dono. `null` quando a wiki é de um projeto. Exatamente um dos dois. */
  workspace_id: z.string().nullable().default(null),
  // … campos existentes inalterados
});
```

**Invariante:** exatamente um de `project_id` / `workspace_id` é não-nulo. Não há bundle sem
dono, e não há bundle com dois donos. É checada no registro e na carga (uma linha, no molde do
`ensureDefaultWorkspace`).

`root_relative_path` continua sendo o caminho relativo à **raiz do dono**: à raiz do projeto
para wiki de projeto, à raiz de conhecimento do Workspace para wiki de Workspace. Isso mantém
`knowledgeRootLabel`, a UI e as citações funcionando sem caso especial.

```ts
export interface RegisterKnowledgeBundleInput {
  /** Exatamente um dos dois. */
  project_id?: string;
  workspace_id?: string;
  root_relative_path: string;
  name: string;
  create_if_missing?: boolean;
  entry_file?: string;
}
```

Novo no `PleiadesClient`:

```ts
/** Wikis do Workspace ativo. Sem parâmetro: o ativo é estado ambiente do main (§6.2 da Fase 1). */
listWorkspaceKnowledgeBundles(): Promise<KnowledgeBundle[]>;
/** Lê uma página ancorada no BUNDLE, e não no projeto — serve aos dois níveis. */
readKnowledgeFile(bundleId: string, relativePath: string): Promise<WorkspaceFileContent>;
```

`registerKnowledgeBundle` e `removeKnowledgeBundle` não mudam de assinatura.

## 5. Resolução em dois níveis, e a precedência

### 5.1 O que "precedência" significa aqui — e o que não significa

O §13.5 previu "precedência definida quando as duas trouxerem a mesma página". Ao olhar o
mecanismo, essa preocupação se dissolve quase inteira:

**As wikis não são mescladas.** `buildOkfCatalogBlock` monta uma seção por bundle, cada uma com
seu nome e sua raiz. Duas páginas com o mesmo título em wikis diferentes são duas linhas
distintas do catálogo, em seções distintas — não há sobrescrita a resolver, porque não há
espaço de nomes único onde colidir.

O que existe de verdade é mais modesto, e é onde a decisão importa:

1. **Ordem no prompt.** Wikis do projeto primeiro, do Workspace depois. É a mesma ordem que o
   turno já usa para instruções (`AGENTS.md` global → do projeto): do geral para o específico,
   com o específico mais perto da pergunta.
2. **Orçamento.** `CATALOG_CHAR_BUDGET` corta o bloco inteiro quando estoura. Com dois níveis o
   estouro fica mais provável, e cortar é agora uma **escolha**: as do projeto sobrevivem, as
   do Workspace saem primeiro. Uma wiki de ambiente que suma do catálogo é uma perda de
   contexto; uma wiki do caso que suma é uma resposta errada sobre o caso.

### 5.2 Endereçamento — o ponto caro desta fase

Aqui está o trabalho real, e é o que fez o §13.5 estimar "comparável à Fase 1c inteira".

O `cwd` do subprocesso do Pi é a raiz do projeto. Páginas de wiki de projeto são citadas por
caminho **relativo**, e o agente as abre com o `read` normal. Uma wiki de Workspace está fora
desse `cwd`: o caminho relativo não resolve.

**Decisão: o catálogo lista páginas de Workspace por caminho absoluto.** É o que já acontece
com o `SKILL.md` de uma skill, então não é padrão novo — e é a única forma que funciona sem
inventar uma ferramenta de leitura própria.

Três lugares seguem esse caminho e precisam mudar junto:

| Lugar | Hoje | Depois |
|---|---|---|
| `readKnowledgeCatalog(root, rel)` | `root` = `project.root_path` para todos | `root` por bundle: projeto ou raiz de conhecimento do Workspace |
| Acumulador de fontes (`bundleSourcesBySession`) | um `rootPath` + raízes relativas | lista de raízes absolutas, uma por bundle |
| `WikiReader` (`readWorkspaceFile(projectId, …)`) | ancorado no projeto | `readKnowledgeFile(bundleId, …)`, ancorado no bundle |

O bloco 📚 Fontes continua mostrando caminho legível (`wiki-do-ambiente/ioc/taxonomia.md`), não
o absoluto: o absoluto é endereço para o agente, não citação para o usuário.

### 5.3 Conversas avulsas

Uma conversa avulsa pertence ao Workspace como qualquer sessão. Por isso, as wikis do ambiente
com `default_active: true` entram também nesses turnos. O Pi continua sem `bash`, `write` e
`edit`: recebe somente `read`, necessário para navegar os caminhos absolutos do catálogo. Se a
rota não puder executar o Pi, o app deve informar que a base não foi acessada, nunca responder
silenciosamente sem o conhecimento anunciado pela interface.

O catálogo serve apenas para localizar páginas. Quando houver uma wiki ativa, uma resposta só
pode ser publicada depois de ao menos uma chamada `read` concluída dentro de uma das raízes
registradas. Se o primeiro ciclo ignorar a leitura, o harness repete uma vez com instrução
corretiva e os caminhos absolutos dos sumários. Se a segunda tentativa também não ler, o texto
do modelo é descartado e a falha fica registrada em auditoria (`knowledge.read.missing`).

## 6. Salvar aprendizado — decidido

**O seletor de destino lista os dois níveis, com as wikis do projeto primeiro e as do Workspace
marcadas visualmente. O padrão continua sendo o projeto.**

Escrever numa wiki de Workspace a partir de uma conversa de projeto **não** atravessa boundary:
o projeto está dentro do Workspace, então a escrita vai do específico para o geral, dentro do
mesmo ambiente. O §13.5 tratou isso como problema; olhando de novo, o que existe é uma decisão
de *intenção*, não de segurança — promover um aprendizado a todo o ambiente deve ser um ato
deliberado, nunca o caminho de menor resistência.

Por isso: os dois níveis na lista, o projeto no topo e por padrão, e o evento de auditoria
`knowledge.save` registrando o `workspace_id` quando o destino for de Workspace.

## 7. Ciclo de vida

| Operação | Efeito sobre as wikis de Workspace |
|---|---|
| **Criar** (`minimal`) | nenhuma wiki; a pasta `knowledge/` nasce vazia sob demanda |
| **Criar** (`duplicate`) | copia as pastas e **cria registros com `bundle_id` novo** — mesma regra da Fase 1d para personas e prompts: reaproveitar id ligaria as duas cópias |
| **Arquivar** | nada; os arquivos ficam |
| **Excluir** | apaga registros **e** a pasta `knowledge/` do Workspace — e `inspectWorkspaceDeletion` passa a contá-las |
| **Trocar de Workspace** | as wikis do ambiente anterior somem do turno seguinte, pelo mesmo filtro do §6 da Fase 1 |

A vistoria de exclusão (§9.4 da Fase 1) ganha uma linha, e ela é **diferente das outras**: as
pastas de projeto no disco são preservadas ("NÃO serão removidos"), mas a pasta de conhecimento
do Workspace é gerenciada pelo app e **vai junto**. O diálogo precisa dizer isso com todas as
letras, porque é a única coisa que a exclusão de Workspace destrói de conteúdo do usuário.

## 8. Migração

**Nenhuma.** Nenhum bundle existente muda de dono: todos têm `project_id` preenchido e ganham
`workspace_id: null` pelo default do Zod. A pasta `knowledge/` de cada Workspace é criada sob
demanda, no primeiro registro.

É a fase mais barata da F19 nesse aspecto, e por um bom motivo: a Fase 1 já pagou a migração
que importava.

## 9. UI

### 9.1 Onde se registra

Na aba `Workspaces` (§9.4 da Fase 1), dentro do card do Workspace **ativo**. Reaproveita o
`KnowledgeSection`, que hoje vive no `EditProjectModal` — mesmo componente, com o dono
parametrizado.

Só o ativo: bundles são resolvidos pelo Workspace ativo (§6 da Fase 1), e oferecer registro num
ambiente que não está ativo exigiria um caminho de escrita fora do ativo que a Fase 1
deliberadamente não tem.

### 9.2 Onde aparece que existe

No painel de contexto da conversa, aba `Recursos`, onde as wikis do projeto já aparecem: as do
Workspace entram numa seção própria abaixo, com o ícone do ambiente. Um usuário que não saiba
que a wiki do ambiente está no turno não vai confiar na resposta que ela fundamentou.

## 10. Plano de implementação

### Fase 2a — modelo e disco

1. `workspace_id` em `KnowledgeBundle`, invariante do §4, `RegisterKnowledgeBundleInput`.
2. `workspaceKnowledgeDir(workspaceId)` ao lado de `embeddedPiSkillsDir`.
3. `listWorkspaceKnowledgeBundles` no store (filtrado pelo ativo) e cascata na exclusão.
4. Duplicar copia pastas e registros com id novo.
5. Testes no molde de `workspace-resources.test.ts`.

### Fase 2b — o turno

6. `activeBundles` = projeto + Workspace, com a ordem do §5.1.
7. Catálogo por raiz de bundle; caminho absoluto para os de Workspace (§5.2).
8. Corte por orçamento sacrificando Workspace antes de projeto.
9. Acumulador de fontes com múltiplas raízes absolutas.
10. Testes: página de wiki de Workspace citada no bloco 📚 a partir de conversa de projeto.

### Fase 2c — leitura e escrita

11. `readKnowledgeFile(bundleId, …)` e o `WikiReader` ancorado no bundle.
12. Destino de dois níveis no "salvar aprendizado", com auditoria (§6).

### Fase 2d — interface

13. `KnowledgeSection` parametrizado pelo dono, na aba `Workspaces`.
14. Seção de wikis do ambiente no painel `Recursos` (§9.2).
15. Linha da pasta de conhecimento na vistoria de exclusão (§7).

## 11. Critérios de aceite

1. Registrar uma wiki no Workspace cria `~/.pleiades/workspaces/<id>/knowledge/<slug>/` com
   sumário, e ela **não** aparece em `listKnowledgeBundles` de nenhum projeto.
2. Um turno de projeto recebe o catálogo das duas, projeto primeiro.
3. O agente abre uma página da wiki de Workspace e ela aparece no bloco 📚 Fontes com caminho
   legível, não absoluto.
4. Trocar de Workspace tira as wikis do anterior do turno seguinte.
5. Duplicar Workspace copia as páginas, e editar a cópia não muda a origem.
6. Excluir Workspace apaga a pasta de conhecimento, e a vistoria avisou disso antes.
7. Uma wiki de Workspace **não** vaza para projeto de outro Workspace — o teste do §12.2 da
   Fase 1, estendido.
8. Salvar aprendizado num destino de Workspace registra `workspace_id` na auditoria.

## 12. Questões em aberto

### 12.1 Persona pode restringir wikis de Workspace?

`persona.knowledge_bundle_ids` hoje restringe as wikis do projeto. Estender ao Workspace é uma
linha em `resolvePersonaKnowledgeBundles` — mas cria um caso novo: uma persona que selecione
só wikis de projeto passaria a **excluir** as do ambiente, o que muda o comportamento de
personas existentes.

**Proposta:** seleção explícita de persona restringe apenas o nível do projeto; as wikis
`default_active` do Workspace entram sempre. Uma persona que precise excluir a wiki do
ambiente é um requisito que ainda não apareceu, e inventá-lo agora custa um campo novo.

### 12.2 Orçamento do catálogo com muitos níveis

O corte do §5.1 é grosso: ou cabe, ou a wiki inteira sai. Com dois níveis isso vai doer mais
cedo. O refinamento natural — cortar por página, não por wiki — é trabalho de F3, não de F19, e
depende de ver qual dos dois estoura primeiro no uso real.

---

## 13. Notas de implementação — Fase 2a (2026-08-09)

Entregue: modelo, disco e ciclo de vida no store. Sem turno e sem UI — o app funciona
idêntico, e uma wiki de Workspace registrada à mão já é isolada, duplicada e destruída junto
com o ambiente.

### O que foi feito

| Item do §10 | Onde |
|---|---|
| `workspace_id` + invariante do §4, `knowledgeBundleOwner`, `isWorkspaceKnowledgeBundle` | `contracts/src/index.ts` |
| `workspaceKnowledgeDir()`, irmão de `embeddedPiSkillsDir` | `json-store.ts` |
| `listWorkspaceKnowledgeBundles`, cascata de exclusão, cópia no duplicar | `json-store.ts`, mock `index.ts` |
| `knowledge_bundles` na vistoria de exclusão | `contracts`, `json-store.ts`, mock |
| `resolveKnowledgeOwner` — um caminho só para os dois níveis | `realBackend.ts` |
| Árvore de conhecimento por Workspace no mock (paridade de comportamento) | `project-store/src/index.ts`, `shared/backend.ts` |
| 9 testes | `workspace-knowledge.test.ts` |

### A decisão que encolheu a fase

O §13.5 da Fase 1 estimou "comparável à Fase 1c inteira", e a primeira metade dessa estimativa
evaporou por um fato que aquela análise não considerou: **skills e ferramentas já moram em
`~/.pleiades/workspaces/<id>/`, e o agente já lê arquivos de lá** — o `SKILL.md` entra no turno
por `--skill <dir>`, com caminho absoluto fora da pasta do projeto.

A wiki de ambiente como terceiro irmão de `skills/` e `tools/` herdou, sem código novo:

- a cópia física no `duplicateWorkspace` (uma linha na tabela de diretórios);
- a destruição no `deleteWorkspace` (o `rmSync(workspaceResourcesDir)` já levava a pasta);
- o isolamento, que é o próprio diretório.

O que sobrou de trabalho real ficou concentrado em **um** lugar: `resolveKnowledgeOwner`.

### `resolveKnowledgeOwner` — por que um resolvedor em vez de `if`s

O registro de uma wiki tem seis passos que não dependem do dono (normalizar o caminho, detectar
duplicata, validar a pasta, criar esqueleto, achar o sumário, contar páginas) e **um** que
depende: contra qual raiz o caminho relativo resolve.

Espalhar `if (project) … else …` pelos seis significaria decidir o boundary em seis lugares.
O resolvedor decide uma vez e devolve tudo o que o fluxo precisa — raiz, irmãos para a
checagem de duplicata, e até os fragmentos de texto do erro e da auditoria ("deste projeto" /
"deste workspace"). O corpo de `registerKnowledgeBundle` ficou com um caminho só.

É a mesma disciplina do §6.1 da Fase 1: um ponto de aplicação do boundary, não seis.

### Uma restrição que não estava na spec

`resolveKnowledgeOwner` recusa registrar wiki em Workspace que não seja o ativo. Não é
limitação técnica — é a mesma regra do §9.1: a Fase 1 não tem caminho de escrita fora do
Workspace ativo, e abrir um aqui criaria o primeiro, para um ganho que ninguém pediu.

### Migração: nenhuma, e foi verificado

Todo bundle existente tem `project_id` preenchido e ganha `workspace_id: null` pelo default do
Zod. O teste `preenche workspace_id nulo por default` fixa isso: um bundle no formato da Fase 1
continua parseando e continua sendo resolvido como wiki de projeto.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 664 testes em 54 arquivos, dos quais 9 novos nesta fase.
- O teste da allowlist de IPC (criado na Fase 1e) cobrou `listWorkspaceKnowledgeBundles`
  antes que o app pudesse quebrar — foi a primeira vez que ele pagou o próprio custo.

### Próximo

Fase 2b (§10): o turno — catálogo por raiz de bundle, caminho absoluto para as páginas de
Workspace (§5.2), corte por orçamento sacrificando o ambiente antes do caso, e o acumulador de
fontes com múltiplas raízes. É onde está o resto do trabalho que o §13.5 previu.

---

## 14. Notas de implementação — Fase 2b (2026-08-09)

Entregue: o turno. Uma conversa de projeto passa a receber o catálogo dos dois níveis, e uma
página lida da wiki do ambiente aparece no bloco 📚 Fontes.

### O que foi feito

| Item do §10 | Onde |
|---|---|
| `activeBundles` = projeto + Workspace, projeto primeiro | `realBackend.ts` |
| `scope` e `address_prefix` em `OkfBundleCatalog`; caminho absoluto para o ambiente | `contracts` |
| Terceiro degrau de degradação: sacrifica o ambiente antes do caso | `buildOkfCatalogBlock` |
| Acumulador de fontes com uma passada por nível | `realBackend.ts` |
| 5 testes novos | `knowledge.test.ts` (34 → 39) |

### O refactor que não aconteceu

A spec (§5.2) previa reescrever o acumulador de fontes para múltiplas raízes absolutas —
`matchBundleSourcePaths` tem 13 casos de teste em cima dela, e mexer na assinatura sairia caro.

Não foi preciso: **a função já é parametrizada pela raiz base**. O que mudava entre os dois
níveis era exatamente o parâmetro que ela já recebia. O acumulador passou a guardar uma lista
de níveis e a chamar a mesma função uma vez por nível:

```
projeto:  matchBundleSourcePaths(args, <raiz do projeto>,     [wikis do projeto])
ambiente: matchBundleSourcePaths(args, <raiz de conhecimento>, [wikis do ambiente])
```

Zero mudança na função, zero teste tocado, e as páginas do ambiente voltam com caminho legível
(`taxonomia-ioc/tipos.md`) porque a raiz contra a qual foram resolvidas é a de conhecimento.

Vale como método, e é a segunda vez nesta feature: **antes de estender uma função, verificar se
o eixo que se quer variar já é parâmetro dela.** Na Fase 2a foi o diretório de recursos por
Workspace; aqui, a raiz base do matcher.

### Degradação em três degraus

O corte por orçamento tinha dois degraus (tirar as descrições de todas as páginas; depois
declarar tudo sem catálogo). Ganhou um terceiro, entre eles: **sacrificar o catálogo do
ambiente e preservar o do caso**.

A ordem não é simetria. Perder a wiki do ambiente custa contexto geral; perder a do caso custa
uma resposta errada sobre o caso em questão. O que sai por orçamento entra no mesmo aviso de
quem saiu por tamanho — para o agente as duas situações são a mesma coisa, e o aviso já carrega
a disciplina que o §9.1.1 da F3 mostrou ser necessária (busca frustrada empurra o modelo para a
memória paramétrica).

### Uma decisão que a spec deixou em aberto, agora fechada

O §12.1 perguntava se a seleção de wikis de uma persona deve restringir também o nível do
ambiente. **Não restringe**, e o motivo é de compatibilidade, não de desenho: `knowledge_bundle_ids`
foi preenchido por usuários para escolher entre as wikis de um projeto. Aplicá-lo ao ambiente
faria uma persona existente passar a **excluir** o conhecimento do ambiente — mudança silenciosa
de comportamento em resposta a um campo preenchido com outra intenção.

### O prompt de quem não usa o recurso não mudou

Coberto por teste: sem nenhuma wiki de ambiente ativa, o bloco é byte a byte o da F3, e o
título continua `## Catálogo das wikis do projeto`. Só com os dois níveis ele vira `do projeto
e do ambiente`.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 673 testes em 54 arquivos (eram 664; 5 novos aqui, todos os 34 antigos de
  `knowledge.test.ts` intactos — a extensão é aditiva, com `scope` e `address_prefix` opcionais).

### Próximo

Fase 2c (§10): `readKnowledgeFile(bundleId, …)` e o `WikiReader` ancorado no bundle; destino de
dois níveis no "salvar aprendizado", com auditoria. A ambiguidade a resolver lá está registrada:
`bundle_sources` é uma lista plana de strings, e o leitor resolve o dono procurando o bundle
cujo `root_relative_path` casa com o primeiro segmento — projeto primeiro, pela ordem do §5.1.

---

## 15. Notas de implementação — Fase 2c (2026-08-09)

Entregue: leitura ancorada no bundle e "salvar aprendizado" nos dois níveis. Falta só a
interface de registro (2d) — hoje uma wiki de ambiente precisa ser criada pelo store.

### O que foi feito

| Item do §10 | Onde |
|---|---|
| `readKnowledgeFile(bundleId, …)` no contrato, real, mock, cliente e allowlist | 5 arquivos |
| `resolveBundleWriteRoot` — raiz e alcance de um bundle já registrado | `realBackend.ts` |
| `propose`/`save` escrevendo na raiz do dono | `realBackend.ts` |
| `WikiDocRef.bundleId`, leitor roteando por bundle | `store.tsx`, `WikiReader.tsx` |
| Seletor agrupado + aviso ao escolher o ambiente | `Message.tsx` |
| Wiki de ambiente no seed do mock | `project-store/src/index.ts` |
| 6 testes de roteamento | `workspaceKnowledgeRouting.test.ts` |

### A premissa que esta fase quebrou

A F3 inteira foi escrita sobre uma frase implícita: **"caminho relativo resolve contra
`project.root_path`"**. Ela aparecia em `propose`, em `save`, no log da wiki, no leitor e na
checagem de dono (`bundle.project_id !== project.project_id`).

Uma wiki cuja raiz não é a pasta do projeto invalida a frase em todos esses pontos de uma vez.
O conserto foi o mesmo remédio da 2a: **um resolvedor**, `resolveBundleWriteRoot`, que responde
"qual a raiz deste bundle, e ele é alcançável daqui?" — e todos os pontos passaram a perguntar
a ele em vez de assumir.

Vale notar que a checagem de dono virou uma **regra de alcance**, e ela é assimétrica de
propósito: uma conversa de projeto alcança as wikis do próprio projeto e as do Workspace ativo,
mas nunca as de outro projeto nem as de outro Workspace. É o §6 — o projeto está dentro do
Workspace, então escrever no nível de cima é ir do específico para o geral, dentro do mesmo
ambiente.

### Dois efeitos colaterais que precisaram de decisão

**Commit automático.** `git_policy: 'auto_on_approval'` commitava o projeto após salvar um
aprendizado. Salvando na wiki do ambiente isso ficaria errado nos dois sentidos: a pasta de
conhecimento não é árvore versionada, e o commit varreria mudanças alheias do caso que
estivessem pendentes. O commit passou a acontecer só no nível do projeto.

**Auditoria.** O `workspace_id` do evento já era carimbado pelo store desde a Fase 1; o que
faltava era a mensagem distinguir o destino. Uma página salva no caso afeta um caso; uma no
ambiente afeta todos os projetos daquele Workspace, **inclusive os futuros** — e a trilha
precisa deixar isso legível a quem for auditar depois.

### O seed do mock ganhou uma wiki de ambiente

Sem ela o `preview:web` só exercitaria o caminho de um nível, que é o que já existia — a
revisão de design não veria nada da fase. É a mesma disciplina de paridade da Fase 1: o
ambiente barato de verificar precisa exercitar o comportamento real, não uma imitação dele.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 682 testes em 55 arquivos (eram 673; 6 novos aqui).
- Visual no `preview:web`: o seletor de destino mostra os dois grupos ("Wikis deste projeto" /
  "Wikis do ambiente — valem para todos os projetos"), e escolher o nível do ambiente acende o
  aviso de que a página passa a valer para todos os projetos, inclusive os futuros. Console
  limpo.

### Próximo

Fase 2d (§10): a interface de registro — `KnowledgeSection` parametrizado pelo dono, na aba
`Workspaces`; seção de wikis do ambiente no painel `Recursos`; e a linha da pasta de
conhecimento na vistoria de exclusão (§7), que hoje é contada pelo store mas não aparece no
diálogo.

---

## 16. Notas de implementação — Fase 2d (2026-08-09)

Entregue: a interface. Com ela a **Fase 2 fecha** — uma wiki de ambiente pode ser criada,
lida, escrita e destruída inteiramente pela UI.

### O que foi feito

| Item do §10 | Onde |
|---|---|
| `KnowledgeSection` parametrizado por dono (`KnowledgeOwner`) | `KnowledgeSection.tsx` |
| Seção "Conhecimento do ambiente" no card do Workspace ativo | `Workspaces.tsx` |
| Seção "Conhecimento" na aba Recursos, com os dois níveis | `ContextPanel.tsx` |
| Linha das wikis na vistoria de exclusão, em destaque | `Workspaces.tsx` |

### Uma premissa errada da própria spec

O §9.2 dizia: *"na aba `Recursos`, **onde as wikis do projeto já aparecem**"*. Elas não
apareciam. Wikis viviam em dois lugares — indicador de pasta na aba Arquivos e a seção nas
configurações do projeto — e em nenhum deles dentro da conversa.

A intenção do §9.2 continuava certa, e é a que foi implementada: **um usuário que não sabe que
a wiki do ambiente está no turno não confia na resposta que ela fundamentou.** A seção
"Conhecimento" da aba Recursos é nova, só leitura, e mostra os dois níveis na mesma ordem do
prompt — projeto primeiro, ambiente depois.

Registrar continua fora dali de propósito: a aba Recursos responde "o que está neste turno",
não "o que eu quero passar a ter".

### Um discriminante, não dois componentes

`KnowledgeSection` tinha 260 linhas e passou a servir aos dois níveis com um
`KnowledgeOwner` resolvido no topo. A alternativa — duplicar o componente — custaria manter
dois formulários, dois estados de erro e duas listas em sincronia para sempre.

O que de fato difere entre os níveis é pequeno e ficou explícito: de onde vem a lista, o que
vai no registro, contra qual raiz os caminhos resolvem, e **se há árvore para sugerir**. Esta
última é a diferença de UX que importa: no projeto o usuário aponta uma pasta que já existe;
no Workspace a pasta é do app e nasce com o registro, então `create_if_missing` é implícito e
não há sugestões a oferecer. Registrar, ali, é criar.

### Dois defeitos encontrados na verificação visual

**Nome truncado no painel estreito.** A linha da wiki na aba Recursos carregava nome, caminho,
contagem de páginas e um selo "do ambiente" — numa coluna de ~250px o nome virava `Proced…`.
O selo saiu: o cabeçalho do grupo ("Do ambiente · Default") já diz de onde vem, e repetir por
linha custava justamente o dado que identifica a wiki.

**Concordância errada.** A vistoria de exclusão dizia "1 wiki do ambiente — com as páginas
escritas *nelas*". Corrigido para concordar com o número.

Nenhum dos dois apareceria em typecheck ou teste — é o tipo de coisa que só a tela mostra.

### Verificação

- `npm run typecheck` limpo.
- Suíte completa: 682 testes em 55 arquivos.
- Visual no `preview:web`, fluxo completo: registrar `taxonomia-ioc` pela aba Workspaces
  (aparece na lista com 1 página e sumário `index.md`), criar um segundo Workspace e ver seu
  empty state próprio, registrar uma wiki nele, trocar de ambiente e abrir a vistoria de
  exclusão — que anuncia **"1 wiki do ambiente — com as páginas escritas nela"** em destaque,
  ao lado das pastas de projeto que sobrevivem. Console limpo.
- Botão de excluir corretamente desabilitado no Workspace ativo (regra da Fase 1, preservada).

### O que a Fase 2 deixa em aberto

> **Fechado depois.** A distribuição de wiki por pacote — que a Fase 2 deixava como
> instalação manual em duas etapas — virou a
> [Fase 3](feature-f19-fase3-conhecimento-em-pacotes.md): o bundle passou a levar
> `knowledge/<pasta>/`, e o import registra a wiki no Workspace ativo.

- **§12.2 — orçamento do catálogo.** O corte continua grosso: uma wiki cabe inteira ou sai
  inteira. Com dois níveis isso vai doer mais cedo. Refinar para cortar por página é trabalho
  de F3, e depende de ver qual dos dois estoura primeiro no uso real.
- **Vault externo como wiki de ambiente.** O §3 decidiu pasta gerenciada; apontar um vault
  Obsidian institucional numa unidade de rede continua exigindo o paliativo de registrar por
  projeto. A extensão é aditiva e não invalida nada do que foi feito.
- **Cobertura de teste do caminho de disco real.** Os testes de roteamento rodam sobre o
  backend mock — `realBackend.ts` importa Electron e não é instanciável no vitest. As decisões
  (dono, alcance, recusa) estão cobertas; a resolução de caminho contra
  `workspaceKnowledgeDir` só é exercitada com o app rodando.
