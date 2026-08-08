# F3 Fase 2 — "Salvar na wiki": revisão governada de página proposta

**Status:** MVP implementado em 2026-08-08 — rascunho determinístico, revisão
`Ler | Editar | Comparar`, boundary, scan de injeção com confirmação, auditoria, `log.md`
e commit conforme política Git. Diff LCS unificado e reescrita opcional por agente ficam
para uma iteração posterior.
**Data:** 2026-07-28 (implementação MVP: 2026-08-08)
**Requisitos relacionados:** RF-010 (workspaces), RF-016 (instruções), RF-017 (inferência)
**Documentos relacionados:** `feature-f3-conhecimento-local-okf.md` (§9 US-05, §4 contratos,
Apêndice D), `feature-f8-prompt-injection.md`, `feature-git-integration.md`

---

## 1. Motivação e recorte

O F3 §9 (US-05) já descreve o fluxo: numa resposta boa, o usuário escolhe **Salvar na
wiki**, o app propõe uma página Markdown, e o usuário *"revisa o Markdown proposto,
ajusta título/caminho se necessário e confirma a gravação"*.

A Fase 1 entregou a leitura (consulta agêntica + bloco 📚 Fontes) e o Apêndice D entregou
o leitor embutido. Falta o lado da escrita — e sem uma superfície de revisão, o fluxo
fica manco: o agente propõe e o usuário vai conferir noutro aplicativo.

**O recorte que importa:** esta tela não é um editor de Markdown. É um **revisor de
proposta de agente**. A diferença não é retórica — ela decide o que a tela precisa ter
(auditoria, boundary, checagem de injeção, diff contra o disco) e o que ela não deve
tentar ser (WYSIWYG, gestão de anexos, grafo). Editar texto por prazer continua sendo
trabalho do Obsidian; o harness entra onde há uma decisão a ratificar.

## 2. Escopo

### Objetivos

1. **Gatilho** "Salvar na wiki" na barra de ações de uma mensagem do assistente.
2. **Proposta**: rascunho de página Markdown com frontmatter OKF válido, seção de fontes
   e caminho de destino sugerido.
3. **Revisão**: tela com `Ler | Editar | Comparar`, onde o humano edita o texto e o
   caminho antes de qualquer gravação.
4. **Gravação governada**: `AuditEvent`, boundary de workspace, entrada em `log.md`
   quando existir, e commit pela política git do projeto.
5. **Checagem de injeção na saída** (§6.3) antes de escrever no acervo.

### Não objetivos

- Editor WYSIWYG, gestão de anexos, visualização de grafo.
- Reescrever uma página inteira via modelo (ver D3 — a primeira volta é criar/acrescentar).
- Reorganização de vault em lote — é o **trilho irmão** da §8, com outro mecanismo.
- Criação de wiki a partir de uma pasta de documentos ("Gerar wiki desta pasta", F3 §3
  item 4) — feature separada, mesma fase.

## 3. Achado central: por que não reusar o `DiffProposal`

O harness já tem um trilho de diff aprovável: `DiffProposal` / `FileDiff` / `DiffLine`
(`packages/contracts/src/index.ts`), renderizado pelo `DiffCard`
(`apps/desktop/src/renderer/components/artifacts.tsx`) e resolvido por `resolveDiff`
(`apps/desktop/src/main/realBackend.ts`). Parece o encaixe óbvio. Não é:

1. **A decisão é binária por arquivo** — `decisions: Record<file_id, 'approved' |
   'rejected'>`. Não existe caminho para "o humano editou o texto antes de aplicar", que
   é o requisito explícito do §9.
2. **Quem aplica é o Pi** — `resolveDiff` delega a `pi.applyDiff`. A proposta nasce de um
   evento `diff_proposal` emitido pelo agente.

E há uma razão conceitual, não só mecânica: no trilho do diff **o autor da mudança é o
agente** e o humano ratifica. No "Salvar na wiki", depois da edição **o autor do texto é
o humano** — o agente apenas redigiu um rascunho descartável. Gravar pelo caminho do Pi
mentiria sobre a autoria na trilha de auditoria, que é justamente o que esta feature
existe para preservar.

**Portanto:** trilho irmão, não reuso. O que se reaproveita são os *contratos*
`FileDiff`/`DiffLine` e o CSS do `DiffCard`, para a aba `Comparar` — só a casca visual.

## 4. Fluxo

```
mensagem do assistente
   └─ [Salvar na wiki]
        └─ proposeKnowledgePageUpdate → { target_relative_path, markdown, referenced_paths }
             └─ WikiReader em modo revisão   ← humano edita texto e caminho
                  ├─ Ler      (prévia renderizada, já existe)
                  ├─ Editar   (textarea mono)
                  └─ Comparar (diff contra o arquivo em disco, se existir)
                       └─ [Gravar]
                            └─ scanPromptInjection (saída, §6.3)
                                 └─ saveKnowledgePageUpdate → write + audit + log.md + git
```

Entre `propose` e `save` **não há agente**. O modelo não vê o resultado da edição, e o
que é gravado é exatamente o que estava na tela quando o humano clicou em Gravar.

## 5. Contratos

O esboço do F3 §4 continua válido, com dois ajustes (`mode` restrito por D3, e o
resultado da checagem de injeção exposto na proposta):

```ts
/** Fase 2: propõe uma alteração Markdown para salvar aprendizado da conversa na wiki. */
proposeKnowledgePageUpdate(input: {
  project_id: string;
  bundle_id: string;
  source_message_ids: string[];
  page_type: 'decision' | 'concept' | 'procedure' | 'dataset' | 'note';
  target_relative_path?: string;
  mode: 'create_page' | 'append_section';   // D3: 'update_page' fica para depois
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
  markdown: string;            // texto final, já editado pelo humano
  source_message_ids: string[];
  mode: 'create_page' | 'append_section';
}): Promise<{ relative_path: string; scan: PromptInjectionScanResult | null }>;
```

**Diff.** Não existe algoritmo de diff no repositório — o `DiffLine[]` sempre chegou
pronto do Pi. A aba `Comparar` exige um LCS próprio (~60 linhas, lógica pura, em
`packages/project-store`), preenchendo os contratos `FileDiff`/`DiffLine` já existentes.
Preferir implementação própria a dependência nova: é código testável sem I/O e mantém o
pacote sem dependências além do zod.

## 6. Governança — onde mora o diferencial

### 6.1 Trilha e boundary

- `writeWorkspaceFile` (`packages/project-store/src/fs-workspace.ts`) já recusa destino
  fora do workspace e cria a pasta de destino. É o mesmo caminho que as rotinas (F6) e o
  Anexo de Método usam — nenhuma infraestrutura nova.
- `AuditEvent` com `kind: 'knowledge.save'`. O campo `kind` é string livre, e já existe
  `knowledge.read` emitido ao fim de turnos que leram a wiki.
- `log.md` na raiz do bundle, quando existir: acrescentar entrada de mudança (exigência
  do §9).

### 6.2 Git

Nada a construir. Com `git_policy = 'auto_on_approval'`, o `autoCommitTurn` já commita ao
final do turno com os trailers `Pleiades-Session` e `Pleiades-Message` — a página gravada
fica rastreável até a conversa que a originou.

### 6.3 Checagem de injeção **na saída** — o laço de auto-envenenamento

Este é o ponto mais forte da feature, e ele só aparece quando a wiki passa a ser
escrita além de lida.

Hoje o motor do F8 roda **só na entrada**: `scanAttachedMentions`
(`apps/desktop/src/main/realBackend.ts`) escaneia anexos de menção `@`. Nada escaneia
conteúdo saindo para o disco.

Agora considere o ciclo desta feature: a página proposta é sintetizada de uma conversa
que leu a wiki. Se uma página contiver instrução injetada, ela pode atravessar a síntese
e ser **gravada de volta na wiki** — num corpus que o agente lê nos turnos seguintes,
agora com a legitimidade de ter passado por aprovação humana. O acervo se envenena
sozinho, e a aprovação humana vira o vetor.

**Mitigação:** rodar `scanPromptInjection` sobre o markdown final antes de gravar, com
`sourceKind: 'workspace_file'`, e exibir o resultado na tela de revisão. O motor é
determinístico, sem rede e sem modelo — o custo é desprezível. Risco alto bloqueia a
gravação sob `mode: 'block_high'`; médio avisa e registra `prompt_injection.warn`.

Vale registrar por que isso é diferencial e não paranoia genérica: o Obsidian não tem
esse problema porque não tem agente lendo o vault; o OpenKnowledge não tem porque não
tem trilha de governança. O Pleiades tem os dois, então precisa da checagem — e ter a
checagem é o que justifica a tela existir *dentro* do harness em vez de delegar a edição
a um editor externo.

## 7. Decisões

**D1. Trilho próprio, não `DiffProposal`.** Ver §3. O critério é autoria: quem assina a
mudança na trilha de auditoria é quem escreveu o texto final.

**D2. Correção do D8A — o vault nunca foi somente leitura.**
O D8A do F3 diz *"A primeira versão deve ser somente leitura e limitada a arquivos
Markdown"*. Duas observações:

1. O parágrafo inteiro é sobre não fazer **importação destrutiva** — não converter nem
   reestruturar o vault de alguém na marra. "Somente leitura" era o modo mais barato de
   garantir isso na Fase 1, não um princípio de projeto.
2. **Nada no código impõe isso.** Não há campo `access` no `KnowledgeBundle` (o B-D4
   adiou `access` e `obsidian` para as fases 2–3), nem checagem em `writeWorkspaceFile`.
   Com o vault registrado como projeto inteiro, o vault *é* o workspace, e as ferramentas
   do Pi já escrevem nele hoje, passando pelo `DiffProposal` que já existe.

Pesquisar **e atualizar** um vault é caso de uso normal e desejado. A regra a manter não
é "não escreva", é a de **integridade referencial** (§8) e a de não tocar no que não é
Markdown (`.obsidian/`, anexos, canvases seguem intocados). O texto do D8A deve ser
corrigido quando esta fase for implementada.

**D3. Primeira volta: `create_page` e `append_section`, não `update_page`.**
Reescrever uma página inteira via modelo é onde mora a perda silenciosa de conteúdo.
Acrescentar seção entrega o mesmo valor no caso comum e é reversível a olho nu no diff.
`update_page` volta à mesa quando houver uso real pedindo.

**D4. O markdown proposto nasce de um template determinístico; o agente é opcional.**
A tentação é gerar a página com um turno de modelo. O caso real desmente a necessidade:
a maioria dos saves num vault pessoal é um fato pequeno que já está bem escrito na
resposta ("a mochila Thule está no armário do Henrique"). A página é o texto da resposta
+ frontmatter + fontes — tudo montável em código, instantâneo e previsível.

Portanto: **template primeiro**, e "reescrever com o agente" como botão *dentro* da tela
de revisão, para quando o rascunho não servir.

Duas consequências boas:
- Você sempre vê algo imediatamente e decide se precisa de mais. Com o turno na frente,
  espera-se para ver o primeiro rascunho — e se ele vier ruim, esperou à toa.
- O esqueleto OKF precisa ser gerado em código nos dois cenários. Construindo a parte
  comum primeiro, a decisão sobre o botão do agente se resolve por experiência de uso,
  não por aposta.

**D5. Wiki em subpasta vs. projeto inteiro.** O destino sugerido é relativo à raiz do
bundle (`root_relative_path`), que pode ser vazia — a convenção "raiz vazia = o projeto
inteiro é a wiki" do Apêndice C vale aqui também.

## 8. Trilho irmão: reorganização de vault (não detalhado)

Registrado aqui para não se perder; merece doc próprio quando for a vez.

Mover, renomear e editar notas em lote **já funciona mecanicamente** hoje: ferramentas do
Pi + `DiffProposal` + `DiffCard` + `resolveDiff`. O que falta não é permissão nem UI:

**Integridade dos wikilinks.** Quando se renomeia ou move uma nota *dentro* do Obsidian,
ele reescreve os `[[links]]` que apontavam para ela. Um agente que move o arquivo por
fora não faz isso, e cada link de entrada quebra em silêncio. Num vault denso, uma
reorganização "aprovada no diff" pode destruir a navegabilidade sem nada aparecer como
erro.

A regra a implementar: **mover nota é uma operação composta** — mover o arquivo *e*
atualizar todos os links de entrada, no mesmo diff, sob a mesma aprovação. O `DiffCard`
já exibe múltiplos arquivos, então o usuário veria a nota movida e as notas que a citavam
sendo corrigidas junto.

Meio caminho andado: o parser de wikilink do leitor
(`apps/desktop/src/renderer/components/wikiDoc.ts`, `expandWikiLinks`) usa a mesma regex
que encontra links de entrada.

| Tarefa | Autor da mudança | Mecanismo |
|---|---|---|
| Salvar na wiki (criar/acrescentar uma página) | humano (edita antes de gravar) | trilho novo, este doc |
| Reorganizar o vault (mover/renomear/editar em lote) | agente (humano ratifica) | `DiffProposal`, já existe |

## 9. Critérios de aceite

- Nada é gravado sem revisão humana; o texto gravado é byte a byte o que estava na tela.
- A página criada tem frontmatter OKF válido e é compreensível fora da conversa.
- As fontes da conversa aparecem como caminhos relativos existentes.
- A gravação emite `AuditEvent` e, havendo `log.md` no bundle, acrescenta entrada.
- Caminho fora do workspace é recusado com erro acionável.
- Markdown com risco alto de injeção bloqueia a gravação sob `block_high`, com o achado
  visível na tela — não um erro genérico.
- A aba `Comparar` mostra o diff correto contra o arquivo em disco, inclusive quando o
  arquivo não existe (tudo adição).
- Wiki registrada na raiz do projeto (`root_relative_path` vazio) funciona igual.

## 10. Roteiro de PRs

1. **Diff + escrita governada.** LCS próprio com testes; `saveKnowledgePageUpdate`
   (write + audit + `log.md`); contratos. Tudo testável sem UI.
2. **Superfície de revisão.** Modos `Ler | Editar | Comparar` no `WikiReader`,
   alimentados por markdown passado à mão. O leitor vira revisor quando recebe uma
   proposta e continua leitor no resto do tempo.
3. **Proposta + gatilho.** Template determinístico (D4), `proposeKnowledgePageUpdate`,
   botão "Salvar na wiki" na barra de ações da mensagem. Fecha o fluxo.
4. **Checagem de injeção na saída** (§6.3) e correção do texto do D8A (D2).
5. *(Sob demanda)* Botão "reescrever com o agente" dentro da revisão.

## 11. Limites conhecidos e questões em aberto

- **Modo somente leitura de fato.** Se algum dia fizer sentido uma wiki que o app não
  escreve (bundle compartilhado, acervo institucional), o campo `access` do §4 volta à
  mesa. Hoje não existe, e a Fase 2 não precisa dele.
- **Concorrência com o Obsidian aberto.** Gravar um arquivo que o Obsidian tem aberto e
  sujo pode gerar conflito silencioso. Não tratado; o diff contra o disco no momento da
  gravação mitiga parcialmente, mas não há lock.
- **`page_type` não faz nada ainda.** Nasce no contrato para orientar o template; se na
  prática todos os tipos produzirem o mesmo esqueleto, simplificar em vez de manter a
  enum por simetria com o esboço.
