# F6 — Paralelismo na execução de rotinas (análise de viabilidade)

**Status:** Análise de viabilidade — nenhuma implementação feita
**Data:** 2026-08-06
**Requisitos relacionados:** RF-018 (automações), RF-013 (gates), RF-019 (observabilidade)
**Documentos relacionados:** `feature-f6-automacoes.md` (spec da feature), `feature-f7-ferramentas.md`, `feature-git-integration.md`

---

## 0. Pergunta e veredito

**Pergunta:** é possível executar os itens de um lote (um arquivo por item) em
paralelo, com um parâmetro que define quantas requisições simultâneas o run usa
(padrão 1)?

**Veredito: sim, é viável, e o custo é menor do que parece.** O caro numa mudança
dessas seria isolar a execução de um item — e isso *já está feito*: cada item roda
numa `Session` própria, e todo o estado do turno (subprocesso do Pi, diretório de
sessão do Pi, registro de ferramentas, diretório de gates, mapas de artefatos e de
stop) é indexado por `session_id`, nunca global. O laço serial em
`executeBatchRun` (`apps/desktop/src/main/realBackend.ts:1284`) é a única coisa
que impõe serialidade, e ele é um `for` comum.

O trabalho real está em **cinco pontos de acoplamento** que hoje assumem "existe
no máximo um item correndo por run" (§3) e em **três recursos compartilhados**
que precisam de serialização explícita (§4). Nada disso é reescrita: é um pool de
workers no lugar do `for`, um mapa `session_id → item` no lugar de
`batchActiveSession`, e um mutex em volta do Git.

Estimativa: **runner + contratos + UI + testes ≈ 1 a 1,5 dia de trabalho**,
concentrado num único arquivo (`realBackend.ts`), sem tocar no `PiHarness`.

---

## 1. Por que isso é pedido

O caso de uso central de F6 é batch sobre arquivos — 30 PDFs, 200 XMLs. Com
execução serial, um lote de 200 itens a ~40 s por item leva **~2h15**. Com 4
requisições simultâneas, ~35 min. A latência de um item de rotina é quase toda
espera de rede/inferência, não CPU local: é exatamente o perfil de carga em que
paralelismo modesto paga bem.

Contra-argumento honesto (e o motivo do padrão 1): paralelismo multiplica o
consumo por unidade de tempo — de tokens, de rate limit do provedor, de RAM e de
processos. Por isso o parâmetro é **do usuário**, com teto, e o padrão preserva
exatamente o comportamento atual.

---

## 2. O que já está pronto (o isolamento por item existe)

Levantamento no código, não por suposição:

| Recurso | Chave | Onde |
| --- | --- | --- |
| Subprocesso do Pi do turno | `session_id` | `piHarness.ts:119` (`runningProcesses`) |
| Diretório de sessão do Pi (`--session-dir`) | `session_id` + rota | `piHarness.ts:670` |
| Registro de ferramentas F7 (env `PLEIADES_TOOLS_REGISTRY`) | `session_id` | `piToolsShim.ts:53` |
| Diretório de gates de ferramenta (F7 fase 3) | `session_id` | `toolApprovals.ts:21` |
| Interrupção de turno (`activeStops`), artefatos, tool calls, fontes de bundle | `session_id` | `realBackend.ts` (`runInference`) |
| Supressão de auto-commit por turno | `session_id` | `realBackend.ts` (`suppressAutoCommit`) |
| Persistência do store | `writeFileSync` síncrono (tmp + rename) | `json-store.ts:244` |

Duas consequências:

1. **Dois itens do mesmo run em paralelo não colidem em nenhum desses recursos.**
   Cada um spawna seu Pi, com seu cwd (a raiz do projeto, compartilhada — ver §4),
   seu diretório de sessão e seu diretório de aprovações.
2. **O store é seguro sob concorrência de I/O** porque o Node é single-threaded e
   `persist()` é síncrono: não existe janela em que dois `updateBatchRunItem`
   intercalem uma escrita parcial. O cuidado necessário é outro — read-modify-write
   *atravessando `await`* (§4.3).

**Achado colateral:** a spec (§5.5 de `feature-f6-automacoes.md`) declara a
invariante "1 run em execução por projeto (demais em fila FIFO)", mas **isso não
está implementado**. `startBatchRun` chama `void executeBatchRun(runId)` direto
(`realBackend.ts:2738`), e `resumeBatchRun` também. Ou seja: o runner **já é
reentrante hoje** — dois runs disparados em sequência correm concorrentemente,
sem fila. Isso é ao mesmo tempo uma boa notícia (a concorrência entre sessões já
acontece em produção e não quebra o Pi) e um bug de conformidade com a spec que
esta mudança é a hora certa de resolver: ou a fila FIFO é implementada, ou a
invariante é reescrita em termos do novo parâmetro.

---

## 3. O que quebra com concorrência (os cinco pontos)

### 3.1 `batchActiveSession` é 1:1 com o run

```ts
const batchActiveSession = new Map<string, string>(); // run_id → sessão do item corrente
```
`realBackend.ts:1168`

Com N itens correndo, um run tem N sessões ativas. **Correção:** inverter a chave
para `session_id → { runId, itemId }`. Isso resolve simultaneamente o próximo ponto.

### 3.2 O listener de gates adivinha o item pelo status

```ts
const current = store.listBatchRunItems(runId).find((i) => i.status === 'running');
```
`realBackend.ts:2924`

Com paralelismo, `find` devolve um item arbitrário entre os N em execução — o gate
de `laudo-07.pdf` marcaria `laudo-03.pdf` como `waiting_approval`. Auditoria errada,
que é o pior tipo de erro num sistema pericial. **Correção:** o mapa invertido de
§3.1 dá o item exato a partir de `e.session_id`.

### 3.3 Semântica de `waiting_approval` no run

Hoje: gate → item **e run** em `waiting_approval`; como a execução é serial, o lote
inteiro espera. Com paralelismo isso vira uma decisão de produto explícita:

- **Item bloqueia, lote continua** (recomendado): o item fica em `waiting_approval`
  e ocupa um slot do pool até a decisão; os outros workers seguem. O run só entra
  em `waiting_approval` quando **não há mais item executável** — exatamente o texto
  da spec original (§4, `BatchRunStatus`), que a implementação serial simplificou.
  Ou seja: **paralelismo devolve à feature o comportamento que a spec já descrevia.**
- **Alternativa conservadora:** o primeiro gate drena o pool e para o lote. Mais
  previsível, muito mais lento; só faz sentido se gates forem frequentes.

Consequência operacional: com o pool cheio de itens travados em gate, o run
estaciona sem terminar. Precisa de um contador de slots ocupados por gate e da
mesma notificação já existente (`notifyRoutine(..., 'waiting_approval')`).

### 3.4 Auto-commit por arquivo (`git_granularity: 'per_file'`)

`realBackend.ts:1363` chama `autoCommitBatch` ao fim de cada item.
`autoCommitBatch` (`realBackend.ts:704`) faz `git status` → `changedFiles` →
`commitProjectTree`, tudo `async` sobre a **mesma árvore de trabalho**. Dois itens
terminando juntos produzem: `index.lock` ocupado (erro do Git), ou pior, um commit
capturando o arquivo de saída do outro item — mensagem de commit mentindo sobre o
que mudou. Numa trilha pericial, isso é grave.

**Correção:** mutex por projeto em volta de qualquer operação de commit
(fila de promessas de um slot só). O commit continua correto; o custo é que
`per_file` serializa os finais de item — o que é aceitável, porque o commit dura
milissegundos e a inferência dura dezenas de segundos.

### 3.5 Parada e retomada

`stopBatchRun` interrompe **uma** sessão (`activeStops.get(sid)`). Com N ativas,
precisa interromper todas as sessões do run. A garantia de "< 1 s" da spec se
mantém: os kills são paralelos. A volta do item a `pending` (para reexecução limpa
na retomada) já está certa e continua valendo por item.

---

## 4. Recursos compartilhados que precisam de cuidado

### 4.1 Ponte local do PLEIADES Server (bug real, independente de F6)

```ts
async function ensurePleiadesServerBridge(): Promise<string> {
  if (pleiadesBridgeServer && pleiadesBridgeUrl) return pleiadesBridgeUrl;
  pleiadesBridgeServer = createServer(...);
  await new Promise(...listen...);
```
`piHarness.ts:789`

Não há deduplicação de chamada em voo. Duas sessões iniciando ao mesmo tempo na
rota `pleiades_server` entram as duas no `if`, criam **dois** servidores, e o
primeiro vaza (fica ouvindo, sem referência). Hoje isso já é alcançável (§2,
runs concorrentes); com paralelismo vira o caso comum. **Correção:** memoizar a
promessa (o mesmo padrão de `probeInFlight` que o `PiHarness` já usa em
`piHarness.ts:112` — a solução está no próprio arquivo).

### 4.2 `models.json` do Pi

`ensurePleiadesServerProvider` (`piHarness.ts:741`) lê, muta e reescreve
`~/.pi/models.json` atravessando `await`. Todos os itens de um run usam o mesmo
modelo e a mesma rota, então o conteúdo escrito é idêntico e o guard
`if (current === next) return` absorve a maior parte da corrida. Risco baixo,
mas a serialização junto com §4.1 (mesma promessa memoizada) fecha o buraco.

### 4.3 Registro automático de fontes tabulares (F4)

`autoRegisterWorkspaceData` (`realBackend.ts:556`) faz read-modify-write da lista
de fontes do projeto atravessando `await`, e `registerView` grava no **arquivo
DuckDB do projeto** — que é single-writer. Dois itens mencionando planilhas ao
mesmo tempo podem duplicar registro ou colidir no catálogo.

Em batch, cada item menciona um arquivo distinto, e a maioria das rotinas opera
sobre PDF/XML/TXT (não tabular), então a exposição é pequena. Ainda assim, a
correção é barata: mutex por projeto em volta de `autoRegisterWorkspaceData` (o
mesmo mecanismo de §3.4).

### 4.4 Custo de processo e memória

Cada item = um subprocesso do Pi. O próprio código anota que o binário tem ~200 MB
(`piHarness.ts:70`). Quatro itens simultâneos são quatro desses, mais o Electron.
É o argumento mais forte para um **teto baixo e visível** no parâmetro (sugestão:
1–8, padrão 1) em vez de um campo numérico livre.

### 4.5 Rate limit e ordem de escrita

- Provedores autenticados devolvem 429 sob paralelismo; a falha hoje vira item
  `failed` com a mensagem do erro. Aceitável no MVP (o usuário baixa o paralelismo),
  mas é a razão de o padrão ser 1 e de a tela de confirmação declarar o valor.
- No modo "saída em arquivo", cada item escreve um caminho distinto derivado do
  nome de entrada (`batchOutputPath`) — **sem colisão por construção**.

---

## 5. Desenho proposto

### 5.1 Onde mora o parâmetro

Recomendação: **na `Routine`**, não no disparo.

Justificativa: a rota de inferência, o modelo e a granularidade de commit já são
propriedades da rotina — é a rotina que sabe se sua carga tolera paralelismo (rota
local com um modelo pequeno tolera menos que um provedor de API). Além disso,
manter no disparo obrigaria o usuário a redecidir a cada execução, contra o
espírito de "a rotina diz o quê".

```ts
export const Routine = z.object({
  // …
  /**
   * Quantos itens do lote correm simultaneamente. 1 = execução serial (padrão,
   * comportamento histórico). Teto de MAX_ROUTINE_CONCURRENCY, aplicado no runner —
   * não só na UI (§5.4).
   */
  max_concurrency: z.number().int().min(1).max(8).default(1),
});
```

Campo opcional com `.default(1)` ⇒ **rotinas já gravadas continuam válidas e
seriais**, sem migração de dados (mesmo padrão adotado quando `git_granularity`
entrou — ver o `?? 'end_of_run'` defensivo em `realBackend.ts:1363`).

Complemento útil: permitir **override no disparo** (`options.max_concurrency`)
para o usuário testar um valor sem editar a rotina. Barato, e a tela de
confirmação já é o lugar natural para declarar o número efetivo.

### 5.2 Runner: pool de workers no lugar do `for`

Substituir o laço de `realBackend.ts:1284` por um pool clássico com fila
compartilhada:

```ts
const limit = Math.min(Math.max(1, routine.max_concurrency ?? 1), MAX_ROUTINE_CONCURRENCY);
const queue = store.listBatchRunItems(runId).filter((i) => i.status === 'pending');
let next = 0;
const worker = async (): Promise<void> => {
  while (!batchStopRequests.has(runId)) {
    const item = queue[next++];
    if (!item) return;
    await runBatchItem(runId, item, routine, project, template); // corpo do for atual, extraído
  }
};
await Promise.all(Array.from({ length: limit }, () => worker()));
```

Notas de implementação:

- `next++` é seguro: single-thread, sem `await` entre a leitura e o incremento.
- O corpo do `for` atual vira `runBatchItem` **sem mudança de lógica** — é
  recorte, não reescrita. Só a chamada de `autoCommitBatch` em modo `per_file`
  passa pelo mutex do projeto.
- Com `limit === 1` o comportamento é **byte a byte o de hoje**, incluindo a ordem
  dos itens. Isso é o que torna o padrão seguro e a mudança revisável.
- A agregação final (contagens, commit `end_of_run`, sessão-resumo, auditoria,
  notificação) não muda: roda depois do `Promise.all`.

### 5.3 Mutex por projeto

Um utilitário de ~10 linhas (fila de promessas), aplicado a: `autoCommitBatch`,
`autoCommitTurn` e `autoRegisterWorkspaceData`. Chave: `project_id`.

### 5.4 Invariantes de segurança (nenhuma se perde)

Confronto item a item com §5 da spec de F6:

1. **Nunca amplia permissão** — intacto: cada item continua criando sessão com
   `inference_route`/`model` da rotina e passando pelos mesmos gates. Paralelismo
   não toca em política; muda só *quantos* itens esperam ao mesmo tempo.
2. **Rota travada na criação** — intacto.
3. **Toda execução é auditável** — intacto, e §3.2 *melhora* a auditoria (hoje um
   gate concorrente já marcaria o item errado se dois runs corressem juntos).
4. **Confirmação com estimativa obrigatória** — precisa ganhar uma linha: a tela
   de confirmação passa a declarar "N arquivos · até K simultâneos". O usuário
   autoriza o alcance *e o ritmo*.
5. **Concorrência 1 item por run** — é justamente a invariante que muda, e ela
   deve ser **reescrita**, não removida: "até `max_concurrency` itens por run,
   declarado na confirmação e limitado a `MAX_ROUTINE_CONCURRENCY`". O teto tem de
   ser aplicado no runner, não só no `<select>` — um valor vindo de projeto
   importado (F17) não passa pela UI.
6. **Entradas restritas ao workspace** — intacto.

### 5.5 UI

- **Editor de rotina:** um `<select>` ao lado de "Commit automático (Git)"
  (`RoutinesPanel.tsx:553`) — "Execução: 1 arquivo por vez (padrão) / 2 / 4 / 8
  simultâneos", com nota curta sobre consumo e rate limit.
- **Confirmação do disparo:** acrescentar `· até K simultâneos` à linha de
  estimativa (`RoutinesPanel.tsx:735`).
- **Detalhe do run:** a lista de itens já mostra status por item; com paralelismo
  aparecem vários `running` ao mesmo tempo — nada a mudar além de conferir que o
  contador de progresso conta concluídos, não "o item atual".

---

## 6. Plano de implementação sugerido

1. **Pré-requisitos (valem sozinhos, mesmo sem paralelismo):**
   memoizar `ensurePleiadesServerBridge` (§4.1); inverter `batchActiveSession` para
   `session_id → {runId, itemId}` e corrigir o listener de gates (§3.1–3.2); mutex
   por projeto no Git (§3.4).
2. **Contrato:** `max_concurrency` na `Routine` + `MAX_ROUTINE_CONCURRENCY` nos
   contratos; teste de retrocompatibilidade (rotina sem o campo ⇒ 1).
3. **Runner:** extrair `runBatchItem`, trocar o `for` pelo pool, ajustar
   `stopBatchRun` para interromper todas as sessões do run (§3.5).
4. **`waiting_approval`:** run só entra no estado quando nenhum item é executável
   (§3.3).
5. **UI:** editor + confirmação (§5.5).
6. **Fila FIFO por projeto** (§2), ou correção da spec — decisão de produto.

### Testes

O repositório tem Vitest configurado e testes que exercitam o backend com o Pi
mockado (`piHarness.*.test.ts`, `routineNotifications.test.ts`,
`contracts/src/batch.test.ts`). Cobertura mínima nova:

- `max_concurrency: 1` ⇒ ordem de execução idêntica à atual (teste de regressão do
  padrão, o mais importante de todos).
- `max_concurrency: 4` sobre 8 itens ⇒ no máximo 4 sessões ativas simultâneas
  (contador incrementado/decrementado no mock) e os 8 itens concluídos.
- Gate em um item com 4 correndo ⇒ **aquele** item vai a `waiting_approval`, os
  demais concluem (o teste que fixa §3.2).
- `stopBatchRun` com 4 ativos ⇒ todos os 4 voltam a `pending`, run em `paused`.
- `git_granularity: 'per_file'` com 4 ativos ⇒ commits serializados, um por item.

---

## 7. Recomendação

Implementar, com estas escolhas:

- **Padrão 1**, teto 8, valores oferecidos na UI: 1, 2, 4, 8.
- Parâmetro **na rotina**, com override opcional no disparo.
- **Fazer os pré-requisitos (§6.1) primeiro e em separado** — são correções de
  bugs que existem hoje (a ponte duplicada e o gate marcando o item errado já são
  alcançáveis com dois runs simultâneos, §2), e revisá-las junto com o pool
  misturaria correção com feature.
- Não mexer no `PiHarness`: o isolamento por sessão dele já é suficiente.

O risco residual, depois disso, é **operacional, não estrutural**: rate limit do
provedor e memória da máquina. Ambos ficam sob controle do usuário — que escolhe o
número, vê o número na confirmação e pode parar o lote a qualquer momento.
