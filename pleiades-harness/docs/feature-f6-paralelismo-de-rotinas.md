# F6 — Paralelismo na execução de rotinas (Fase 4)

**Status:** Implementado em 2026-08-06
**Data:** 2026-08-06 (nasceu como análise de viabilidade no mesmo dia; §8 registra o
que mudou entre o desenho e o que foi construído)
**Requisitos relacionados:** RF-018 (automações), RF-013 (gates), RF-019 (observabilidade)
**Documentos relacionados:** `feature-f6-automacoes.md` (spec da feature), `feature-f7-ferramentas.md`, `feature-git-integration.md`

---

## 0. Pergunta e resultado

**Pergunta:** é possível executar os itens de um lote (um arquivo por item) em
paralelo, com um parâmetro que define quantas requisições simultâneas o run usa
(padrão 1)?

**Resultado: sim, e o custo foi menor do que parecia** — porque a parte cara já
estava pronta. O que tornaria isso difícil seria isolar a execução de um item, e
cada item já rodava numa `Session` própria, com todo o estado do turno indexado por
`session_id` (§2). O laço serial em `executeBatchRun` era a única coisa impondo
serialidade, e era um `for` comum.

O que foi entregue:

| O quê | Onde |
| --- | --- |
| `max_concurrency` na `Routine` e no `BatchRun` (padrão 1, teto 8) | `contracts/src/index.ts:2177,2210,2285` |
| `effectiveConcurrency` — normaliza ausente/fora da faixa | `contracts/src/index.ts:2223` |
| Pool de workers + predicado de bloqueio, isolados e testáveis | `main/batchPool.ts` |
| `runBatchItem` (corpo do laço, recortado) e o pool no lugar do `for` | `main/realBackend.ts:1361,1478` |
| Gate resolvido **pela sessão**, não pelo status do item | `main/realBackend.ts:3049` |
| `refreshRunGateStatus` — `running` ⇄ `waiting_approval` pelo estado real | `main/realBackend.ts:1236` |
| `withProjectLock` — seção crítica de Git e de fontes por projeto | `main/realBackend.ts:666` |
| Ponte local do PLEIADES Server com dedupe de partida | `main/piHarness.ts:797` |
| Parada de **todos** os itens em execução do run | `main/realBackend.ts` (`stopBatchRun`) |
| Pool espelhado no runner mock (preview web) | `shared/backend.ts` |
| Editor de rotina, disparo (com override por run), confirmação e detalhe do run | `renderer/components/RoutinesPanel.tsx` |
| 25 testes novos (pool, predicado, contratos, ponta a ponta no mock) | `main/batchPool.test.ts`, `shared/batchConcurrency.test.ts`, `contracts/src/batch.test.ts` |

Duas correções de bugs **já alcançáveis antes desta feature** entraram junto (§4.1 e
§3.2) — o runner sempre foi reentrante entre runs, então essas corridas não eram
teóricas.

---

## 1. Por que isso é pedido

O caso de uso central de F6 é batch sobre arquivos — 30 PDFs, 200 XMLs. Com
execução serial, um lote de 200 itens a ~40 s por item leva **~2h15**. Com 4
requisições simultâneas, ~35 min. A latência de um item é quase toda espera de
rede/inferência, não CPU local: é o perfil de carga em que paralelismo modesto
paga bem.

Contra-argumento honesto (e o motivo do padrão 1): paralelismo multiplica o
consumo por unidade de tempo — de tokens, de rate limit do provedor, de RAM e de
processos. Por isso o parâmetro é **do usuário**, com teto, e o padrão preserva
exatamente o comportamento anterior.

---

## 2. O que já estava pronto (o isolamento por item)

Levantamento no código, não por suposição:

| Recurso | Chave | Onde |
| --- | --- | --- |
| Subprocesso do Pi do turno | `session_id` | `piHarness.ts` (`runningProcesses`) |
| Diretório de sessão do Pi (`--session-dir`) | `session_id` + rota | `piHarness.ts` (`piSessionDir`) |
| Registro de ferramentas F7 (env `PLEIADES_TOOLS_REGISTRY`) | `session_id` | `piToolsShim.ts` |
| Diretório de gates de ferramenta (F7 fase 3) | `session_id` | `toolApprovals.ts` |
| Interrupção de turno (`activeStops`), artefatos, tool calls, fontes de bundle | `session_id` | `realBackend.ts` (`runInference`) |
| Supressão de auto-commit por turno | `session_id` | `realBackend.ts` (`suppressAutoCommit`) |
| Persistência do store | `writeFileSync` síncrono (tmp + rename) | `json-store.ts` |

Duas consequências:

1. **Dois itens do mesmo run em paralelo não colidem em nenhum desses recursos.**
   Cada um spawna seu Pi, com seu cwd (a raiz do projeto, compartilhada — §4), seu
   diretório de sessão e seu diretório de aprovações.
2. **O store é seguro sob concorrência de I/O**: o Node é single-thread e
   `persist()` é síncrono, então não existe janela em que dois `updateBatchRunItem`
   intercalem uma escrita parcial. O cuidado necessário é outro — read-modify-write
   *atravessando `await`* (§4.2 e §4.3).

**Achado colateral, que virou decisão:** a spec declarava a invariante "1 run em
execução por projeto (demais em fila FIFO)", mas isso **nunca foi implementado** —
`startBatchRun` e `resumeBatchRun` sempre chamaram `executeBatchRun` direto, sem
fila. O runner já era reentrante: dois runs disparados em sequência corriam
concorrentemente. Boa notícia (a concorrência entre sessões já rodava em produção
sem quebrar o Pi) e não-conformidade com a spec ao mesmo tempo. Resolução: a spec
foi corrigida para descrever a realidade e o novo parâmetro; a fila FIFO **não** foi
implementada (§7).

---

## 3. Os cinco pontos de acoplamento (e como cada um foi resolvido)

### 3.1 `batchActiveSession` era 1:1 com o run

Era `run_id → session_id`. Com N itens correndo, um run tem N sessões vivas.
**Feito:** a chave passou a ser a sessão — `session_id → { runId, itemId }`
(`realBackend.ts:1213`). Quem chega pelo caminho de eventos tem em mãos o
`session_id`, que agora basta para achar o item exato.

### 3.2 O listener de gates adivinhava o item pelo status

```ts
const current = store.listBatchRunItems(runId).find((i) => i.status === 'running');
```

Com paralelismo, `find` devolveria um item arbitrário entre os N em execução: o gate
de `laudo-07.pdf` marcaria `laudo-03.pdf` como `waiting_approval`. Auditoria errada
— o pior tipo de defeito num sistema pericial, e **já alcançável antes** desta
feature, com dois runs simultâneos.

**Feito:** o listener resolve o item pelo mapa de §3.1 (`realBackend.ts:3049`), e
audita cada gate individualmente.

### 3.3 Semântica de `waiting_approval` no run

Antes: gate → item **e run** em `waiting_approval`; sendo serial, o lote inteiro
esperava. **Feito (opção "item bloqueia, lote continua"):** o item vai a
`waiting_approval` e segura seu worker até a decisão; os outros seguem. O run só
muda de status quando **todo item vivo está travado num gate** — o texto que o
`BatchRunStatus` já descrevia ("≥1 item pendente de gate e nenhum item executável
restante") e que a simplificação serial da Fase 1 tinha aproximado. Ou seja: o
paralelismo devolveu à feature o comportamento que a spec original pedia.

O critério mora em `isBatchRunBlocked` (`batchPool.ts:56`) e **não olha a fila de
pendentes**, de propósito: um worker nunca fica ocioso com fila cheia — ou está
processando, ou já saiu porque a fila acabou. Logo "todo item vivo gatado" já
significa que ninguém pegará trabalho novo, mesmo havendo pendentes. Esse detalhe
preserva exatamente o caso serial (1 worker gatado = lote parado).

A notificação do SO (só runs agendados, `shouldNotifyRun`) dispara na transição para
`waiting_approval` — isto é, quando o lote de fato não anda mais sozinho, e não a
cada gate: com paralelismo, um gate isolado não impede o resto de progredir.

### 3.4 Auto-commit por arquivo (`git_granularity: 'per_file'`)

`autoCommitBatch` faz `getGitState` → `changedFiles` → montar mensagem →
`commitProjectTree`, tudo `async` sobre a **mesma árvore**. Já existia uma fila
serializando *o commit* (`gitCommitQueue`), mas não a leitura que monta a mensagem:
dois itens terminando juntos enxergariam ambos os arquivos, o primeiro commit
levaria tudo e a mensagem do segundo descreveria arquivos que já foram — commit
mentindo sobre o próprio conteúdo, pior que o erro de `index.lock` que a fila
evitava.

**Feito:** `withProjectLock` (`realBackend.ts:666`) serializa a **seção crítica
inteira**, aplicado a `autoCommitBatch` e a `autoCommitTurn`. Custo: `per_file`
serializa os finais de item — irrelevante, porque o commit dura milissegundos e a
inferência dezenas de segundos.

### 3.5 Parada e retomada

`stopBatchRun` interrompia **uma** sessão. **Feito:** interrompe todas as sessões do
run; os kills disparam juntos, então a garantia de "< 1 s" da spec não depende de
quantos itens estavam correndo. Cada item interrompido volta a `pending` para
reexecução limpa (comportamento que já existia, agora por item).

---

## 4. Recursos compartilhados

### 4.1 Ponte local do PLEIADES Server (bug real, independente de F6)

`ensurePleiadesServerBridge` não deduplicava chamada em voo: duas sessões iniciando
juntas na rota `pleiades_server` entravam ambas no caminho de criação, subiam **dois**
servidores e o primeiro vazava ouvindo sem referência.

**Feito:** promessa de partida memoizada (`piHarness.ts:797`), o mesmo padrão do
`probeInFlight` que o próprio arquivo já usava — com limpeza em caso de falha, para
que um erro transitório não fique memoizado.

### 4.2 `models.json` do Pi

`ensurePleiadesServerProvider` lê, muta e reescreve `~/.pi/models.json` atravessando
`await`. Todos os itens de um run usam a mesma rota e o mesmo modelo, então o
conteúdo escrito é idêntico e o guard `if (current === next) return` absorve a
corrida. Com a partida da ponte agora serializada (§4.1), a janela restante é
inofensiva. **Não foi alterado** — registrado aqui para quem revisitar.

### 4.3 Registro automático de fontes tabulares (F4)

`autoRegisterWorkspaceData` faz read-modify-write da lista de fontes do projeto
atravessando `await`, e `registerView` grava no arquivo DuckDB do projeto, que é
single-writer. Em batch cada item cita um arquivo distinto e a maioria das rotinas
opera sobre PDF/XML/TXT, então a exposição é pequena — mas a correção é barata.

**Feito:** a função roda sob `withProjectLock`.

### 4.4 Custo de processo e memória

Cada item é um subprocesso do Pi (binário de ~200 MB). Quatro simultâneos são quatro
desses, mais o Electron. É a razão do **teto 8** e de a UI oferecer apenas 1/2/4/8 em
vez de campo numérico livre.

### 4.5 Rate limit e ordem de escrita

- 429 de provedor vira item `failed` com a mensagem do erro; o lote continua. Sem
  backoff automático no escopo desta fase (§7) — o usuário reduz o paralelismo.
- No modo "saída em arquivo", cada item escreve um caminho derivado do nome de
  entrada (`batchOutputPath`): **sem colisão por construção**.

---

## 5. Como ficou

### 5.1 O parâmetro

Mora na **`Routine`** — como a rota, o modelo e a granularidade de commit. É a rotina
que sabe se sua carga tolera paralelismo, e mantê-lo no disparo obrigaria a
redecidir a cada execução, contra o espírito de "a rotina diz o quê".

```ts
export const MAX_ROUTINE_CONCURRENCY = 8;
export const ROUTINE_CONCURRENCY_CHOICES = [1, 2, 4, 8] as const;

max_concurrency: z.number().int().min(1).max(MAX_ROUTINE_CONCURRENCY).default(1).catch(1),
```

- `.default(1)`: rotina gravada antes do campo continua **serial**, sem migração.
- `.catch(1)`: valor fora da faixa num pacote importado (F17) degrada a rotina para
  serial em vez de invalidá-la — o import faz `safeParse` e **descarta** o que não
  valida, e perder a rotina seria pior que perder o paralelismo. Falha sempre para o
  lado mais lento e mais barato.
- `effectiveConcurrency(value)` é a **única porta** pela qual runner e UI leem o
  número: trata ausente (as leituras do store não passam por `parse`), fora da faixa
  e não-numérico. É o que faz o teto valer sem depender do `<select>`.
- `startBatchRun` aceita `max_concurrency` como override do disparo, exposto na tela de
  "Rodar…" (§5.5): dá para acelerar um lote grande sem reconfigurar a rotina, e o
  override morre com o run — o padrão gravado na rotina não é tocado.

O run **congela** o valor na confirmação (`BatchRun.max_concurrency`): editar a
rotina depois não muda o ritmo de um run em andamento, mesmo espírito da rota travada.

### 5.2 Runner

O corpo do antigo `for` virou `runBatchItem` **sem mudança de lógica** (recorte, não
reescrita), e o laço virou `runWithConcurrency` (`batchPool.ts`) sobre uma fila
compartilhada com cursor. `cursor++` não tem `await` entre leitura e incremento e o
Node é single-thread, então dois workers nunca pegam o mesmo item.

**Com `limit === 1` o comportamento é o de sempre, na mesma ordem** — é o que torna o
padrão seguro e a mudança revisável, e é o primeiro teste do arquivo.

O pool vive fora do `realBackend` por um motivo prático: lá dentro, testá-lo exigiria
instanciar Electron, DuckDB e Pi. Fora, a semântica que importa roda em milissegundos.

### 5.3 Serialização por projeto

`withProjectLock(projectId, fn)`: fila de promessas de um slot, que **nunca rejeita**
(um erro dentro da seção crítica não pode travar o projeto para quem vem depois).
Aplicada a `autoCommitTurn`, `autoCommitBatch` e `autoRegisterWorkspaceData`.

### 5.4 Invariantes de segurança

Confronto item a item com §5 da spec:

1. **Nunca amplia permissão** — intacto: cada item cria sessão com a rota e o modelo
   da rotina e passa pelos mesmos gates. Paralelismo não toca em política; muda só
   quantos itens esperam ao mesmo tempo.
2. **Rota travada na criação** — intacto.
3. **Toda execução é auditável** — intacto, e §3.2 *melhorou* a auditoria: o gate
   agora marca o item que de fato o gerou. A trilha do disparo passou a registrar
   também o ritmo autorizado ("até N simultâneos").
4. **Confirmação com estimativa obrigatória** — a tela declara o paralelismo junto
   com o alcance: o clique autoriza N arquivos **e** o ritmo.
5. **Concorrência** — invariante reescrita na spec (§5.5): "1 item por run" virou
   "até `max_concurrency`, declarado e limitado".
6. **Entradas restritas ao workspace** — intacto.

### 5.5 UI

- **Editor de rotina:** seletor "Execução" (1 / 2 / 4 / 8), com nota sobre consumo e
  rate limit que só aparece quando o valor é > 1. Define o **padrão da rotina**.
- **Disparo ("Rodar…"):** o mesmo seletor, semeado com o padrão da rotina e rotulado
  ("— padrão da rotina" na opção correspondente), **valendo só para aquele disparo**. É
  o lugar onde a decisão costuma nascer: o usuário só sabe que o lote é grande quando
  vê a contagem de arquivos, e é ali que o ritmo importa. Trocar o valor troca também o
  texto de apoio, que passa a dizer que o padrão da rotina segue como está.
- **Confirmação do disparo:** `· até N simultâneos` na linha de estimativa, refletindo
  o valor escolhido no passo anterior.
- **Lista de rotinas e detalhe do run:** exibem o paralelismo quando > 1; o texto de
  `waiting_approval` foi reescrito para a semântica nova; o toast de parada fala no
  plural quando há vários itens em voo.
- **Runner mock (preview web):** ganhou o mesmo pool — senão a opção apareceria na UI
  do preview sem fazer nada.

---

## 6. Testes

25 testes novos, suíte total em 422 (de 397).

- `main/batchPool.test.ts` (12): **limite 1 = ordem original, um por vez** (o teste
  que mais importa); teto de itens em voo respeitado com 8 itens e limite 4; nenhum
  item pego duas vezes com 50 itens e 8 workers; `shouldStop` interrompe a pegada;
  limite inválido degrada para serial; predicado de bloqueio nos quatro casos
  (incluindo "caso serial preservado").
- `shared/batchConcurrency.test.ts` (8, ponta a ponta no runner do preview): rotina
  sem o campo roda serial e na ordem; 8 itens com limite 4 concluem sem passar do
  teto e geram 8 conversas distintas; lote paralelo termina antes do serial; o
  paralelismo do run é congelado no disparo; parar devolve os itens à fila e deixa o
  run retomável; teto aplicado a valor que não passou pela UI; override do disparo vence
  o padrão da rotina sem reescrevê-lo, e sua ausência cai no padrão da rotina.
- `contracts/src/batch.test.ts` (5): `effectiveConcurrency` com ausente/fora da
  faixa/quebrado; rotina sem o campo nasce serial; valor absurdo em pacote importado
  degrada em vez de invalidar a rotina.

Os testes de concorrência foram verificados por mutação (forçar `limit = 1` no runner
mock derruba 3 deles) — não passam à toa.

**Lacuna conhecida:** a correção do gate (§3.2) não tem teste automatizado, porque
`realBackend` não é instanciável sob vitest hoje (Electron, DuckDB, Pi no import).
Cobri-la exigiria fabricar esses módulos — trabalho que vale por si, e que renderia
teste também para o auto-commit sob concorrência (§3.4).

---

## 7. O que deliberadamente ficou de fora

- **Fila FIFO de runs por projeto.** Continua não existindo (§2). Implementá-la
  agora mudaria comportamento que ninguém pediu e que já roda assim há tempo. Efeito
  colateral a saber: o paralelismo total de um projeto é a **soma** dos runs ativos,
  não `max_concurrency`.
- **Backoff automático em 429.** O item falha com a mensagem do provedor e o lote
  segue; a resposta é reduzir o paralelismo. Backoff/retry pede telemetria real de
  erro para não virar mascaramento.
- **Paralelismo em conversa avulsa ou por turno.** Fora de escopo: isto é sobre
  lotes.

---

## 8. Desenho → implementação: o que mudou

- **`queueExhausted` saiu do critério de bloqueio.** O desenho original condicionava
  `waiting_approval` a "fila vazia + todos gatados". Ao revisar o caso serial ficou
  claro que isso *regrediria* a Fase 1: com 1 worker gatado e itens ainda na fila, o
  lote está parado, mas o critério diria "rodando". Como um worker nunca fica ocioso
  com fila cheia, "todos os vivos gatados" já é condição suficiente — e o predicado
  ficou mais simples do que o desenhado.
- **A reavaliação de status acontece ao fim de *todo* item**, não só dos que estavam
  gatados: o último worker livre a terminar é justamente quem deixa o lote sem saída.
- **O mutex acabou maior que "em volta do commit".** A fila que já existia protegia
  só o commit; o problema real era a leitura que monta a mensagem (§3.4), então a
  seção crítica inteira entrou no lock.
- **O pool virou módulo próprio** (`batchPool.ts`) em vez de ficar embutido no
  `realBackend`, para ser testável sem Electron.
- **O runner mock também foi paralelizado** — não estava no plano, mas sem isso a
  opção apareceria na UI do preview web sem efeito.
- **O override por disparo ganhou UI depois** (2026-08-06, a pedido): a primeira versão
  deixava o parâmetro só no editor da rotina, e na prática ninguém o encontrava — quem
  vai rodar um lote clica em "Rodar…", não em "Editar". O backend já aceitava o
  override; faltava a tela.

---

## Apêndice — como conferir na mão

1. Criar uma rotina com saída em arquivo sobre uma pasta com ~8 arquivos.
2. Rodar com "1 arquivo por vez" e cronometrar; a lista mostra um item `executando…`
   de cada vez.
3. Editar a rotina para "4 arquivos simultaneamente" e rodar de novo (com
   `on_existing: overwrite`, ou apagando as saídas): a confirmação passa a declarar
   "até 4 simultâneos", quatro itens ficam `executando…` juntos e o lote termina em
   cerca de um quarto do tempo.
4. Com o lote correndo, **Parar**: todos os itens em voo voltam para a fila e o run
   fica `paused`, retomável.
