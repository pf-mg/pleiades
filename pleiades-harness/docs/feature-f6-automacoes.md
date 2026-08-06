# F6 — Rotinas em batch (RF-018 recortado)

**Status:** Especificação revisada após discussão de requisitos (2026-07-06)
**Data:** 2026-07-06 (v2 — substitui a proposta de 2026-07-03)
**Ordem de implementação:** 7 de 7
**Requisitos relacionados:** RF-018 (automações), RF-013 (gates), RF-019 (observabilidade)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`, `feature-f2-biblioteca-de-prompts.md`, `feature-f7-ferramentas.md`

---

## 1. Decisões de recorte (registro da discussão)

A proposta original (v1) tratava o disparo manual como "Fase 0 de treino" rumo a
agenda recorrente e watch de pasta. A discussão de requisitos inverteu essa ênfase:

1. **O harness é um cliente, acima de tudo.** Sem webhooks, sem API local, sem
   execução headless — para APIs existe o PLEIADES SERVER. A menção anterior a
   `pleiades-node` como runner headless foi removida do escopo: se essa demanda
   surgir, pertence ao servidor, não ao cliente.
2. **Interação com o usuário é privilegiada.** O modelo mental é **"Rotinas"**:
   algo que *o usuário roda*, não algo que *roda sozinho*. Isso resolve a antiga
   questão aberta de nomenclatura e elimina a maior parte do aparato de automação
   não assistida (kill switch global, "nasce desabilitada", política de agenda
   perdida recorrente).
3. **O caso de uso central é batch sobre arquivos:** aplicar uma tarefa a um
   conjunto de arquivos (ex.: classificar 30 PDFs de uma pasta de entrada). O
   conjunto de entradas é parâmetro do *disparo*, não da definição da rotina —
   a rotina diz *o quê*; o disparo diz *sobre o quê*.
4. **Agendamento pontual entra no escopo.** É comum pedir uma tarefa grande para
   rodar de madrugada, quando a carga sobre os servidores diminui. Portanto o
   disparo pode ser **imediato** ("Rodar agora") ou **agendado para um horário**
   ("Rodar às 02:00"). Agenda *recorrente* (diária/semanal) fica como fase
   condicional a demanda real. Watch de pasta sai do plano (ver Apêndice A).

Consequência importante do item 4: execução agendada roda sem humano presente,
então a **fila de pendências** (gates encontrados durante a madrugada) continua
necessária — em versão mínima (ver §5).

## 2. Motivação

- **Aula 13:** o destino natural das personas é parar de *conversar* com a IA e
  deixá-la *trabalhar* — com supervisão. No contexto pericial: triagem de pasta de
  entrada, classificação de documentos recebidos, relatórios sobre conjuntos de
  arquivos.
- **RF-018:** "Automações têm dono, agenda, escopo, logs e pausa. Tarefas
  agendadas não ampliam permissão sem nova aprovação." O recorte "Rotinas"
  preserva todos esses princípios com superfície menor.
- Depende de F1/F2/F7 para ter *o que* executar; por isso permanece por último.

## 3. Escopo

### Objetivos
1. Contrato `Routine` (definição reutilizável) + `BatchRun` (execução sobre um
   conjunto de entradas) com **uma sessão auditável por item**.
2. **Disparo imediato:** selecionar rotina → apontar entradas (pasta/glob ou
   seleção de arquivos) → confirmar → acompanhar progresso ao vivo.
3. **Disparo agendado pontual:** mesmo fluxo, com "iniciar às HH:MM" (hoje ou
   amanhã). Requer app aberto; se o app não estiver aberto no horário, política
   "executar na próxima abertura" (opt-in por run, padrão: perguntar ao abrir).
4. Tela de confirmação com estimativa antes de qualquer batch: N arquivos ×
   ação × rota/modelo — o usuário vê o custo/alcance antes do clique final.
5. Controle do run: progresso (7/32), **Parar** (reutilizando o padrão do botão
   "Parar processamento" já existente), pular item com erro e seguir, resumo
   agregado ao final.
6. Fila de pendências mínima para runs agendados: gate encontrado sem humano
   presente → item pausa em `waiting_approval`; demais itens continuam; pendências
   aparecem na view Atividade com badge no Rail.
7. Idempotência simples: ao rodar de novo sobre o mesmo conjunto, pular itens já
   processados com sucesso (ou perguntar).
8. **Modo "saída em arquivo"** (decisão de 2026-07-06): a rotina pode gravar o
   resultado de cada item em `<arquivo><sufixo>` (ex.: `S38932.xml` →
   `S38932.xml.txt`), em pasta configurável. Quem grava é o **harness** (nunca o
   modelo — nome e escrita determinísticos). A confirmação declara o padrão de
   escrita ("gravará N arquivos `*.xml.txt` em `resultados/`") e o clique em
   Iniciar é a aprovação explícita daquele padrão, daquele run. Idempotência =
   existência do arquivo de saída (`skip`/`overwrite`). Saída sempre dentro do
   workspace; sufixo obrigatório (nunca sobrescreve a entrada); texto UTF-8
   (docx é ferramenta F7, §10.1).

### Não objetivos
- Webhooks, API local, gatilhos de rede — **fora, por definição de produto**;
- Execução com app fechado / headless;
- Watch de pasta (Apêndice A);
- Agenda recorrente no MVP (fase condicional, §8);
- Orquestração multi-etapa com grafo; retries automáticos sofisticados
  (falhou → marca o item, notifica, humano decide).

## 4. Contratos (esboço)

```ts
/** Definição reutilizável: diz O QUÊ fazer. Não referencia entradas. */
export const RoutineAction = z.discriminatedUnion('kind', [
  z.object({
    kind: z.literal('prompt_template'),       // F2
    template_id: z.string(),
    /** Mapeia campos do template ao item do batch: {"arquivo": "$item.file"} */
    input_mapping: z.record(z.string()),
  }),
  z.object({
    kind: z.literal('persona_task'),          // F1
    persona_id: z.string(),
    task_prompt: z.string(),                  // pode conter $item.*
  }),
]);

export const Routine = z.object({
  routine_id: z.string(),
  name: z.string(),
  description: z.string().default(''),
  project_id: z.string(),                     // rotina SEMPRE pertence a um projeto
  action: RoutineAction,
  /** Config de execução — nunca amplia o que o projeto/persona permitem. */
  model: z.string().nullable().default(null), // null = padrão do projeto/persona
  /** Rota de inferência travada na criação (invariante §5.2). */
  inference_route: z.string(),
  max_runtime_seconds_per_item: z.number().int().default(600),
  created_at: z.string(),
  updated_at: z.string(),
  last_run_at: z.string().nullable().default(null),
});

/** O disparo diz SOBRE O QUÊ e QUANDO. */
export const BatchInput = z.discriminatedUnion('kind', [
  z.object({
    kind: z.literal('folder'),
    relative_path: z.string(),                // dentro do workspace
    glob: z.string().default('*'),
  }),
  z.object({
    kind: z.literal('files'),
    relative_paths: z.array(z.string()).min(1),
  }),
]);

export const BatchSchedule = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('now') }),
  z.object({
    kind: z.literal('at'),
    /** ISO local, resolvido na criação do run (hoje ou amanhã). */
    start_at: z.string(),
    /** App fechado no horário: rodar na próxima abertura? */
    run_on_next_launch: z.enum(['ask', 'run', 'skip']).default('ask'),
  }),
]);

export const BatchRun = z.object({
  run_id: z.string(),
  routine_id: z.string(),
  input: BatchInput,
  schedule: BatchSchedule,
  /** Snapshot resolvido na confirmação: lista concreta de itens. */
  items_total: z.number().int(),
  status: z.enum([
    'scheduled',        // aguardando horário
    'running',
    'paused',           // usuário clicou Parar (retomável)
    'waiting_approval', // ≥1 item pendente de gate e nenhum item executável restante
    'succeeded',        // todos os itens ok
    'completed_with_errors',
    'cancelled',
  ]),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  summary: z.string().default(''),            // uma linha agregada p/ a lista
});

export const BatchRunItem = z.object({
  item_id: z.string(),
  run_id: z.string(),
  input_ref: z.string(),                      // ex.: caminho do arquivo
  session_id: z.string().nullable(),          // TODA execução de item é uma sessão
  status: z.enum(['pending', 'running', 'succeeded', 'failed',
                  'waiting_approval', 'skipped', 'cancelled']),
  error: z.string().nullable().default(null),
  summary: z.string().default(''),            // uma linha por item
});
```

## 5. Regras de segurança (invariantes — não negociáveis)

1. **Nunca amplia permissão:** cada item roda com a política efetiva do projeto
   (e teto da persona, se houver). Sem auto-aprovação, sem "aprovar tudo desta
   rotina" no MVP.
   - Run **imediato** (humano presente): gate aparece na UI normal, na hora.
   - Run **agendado** (sem humano presente): gate → item **e run** em
     `waiting_approval`. *(Simplificação da Fase 1, 2026-07-06: a execução é
     serial, então o lote aguarda a decisão — os itens seguintes NÃO continuam
     em paralelo. O gate fica pendente no sistema de aprovações normal, com
     badge no Rail; decidido na conversa do item, o lote retoma sozinho.
     "Demais itens continuam" exigiria matar/reexecutar o subprocesso do item —
     fica para quando houver demanda real.)*
2. **Rota de inferência travada na criação da rotina:** trocar a rota exige
   editar a rotina (ato auditado). Rotina criada com `local_only` jamais envia
   dado para fora por mudança ambiental — mesmo num run de madrugada.
   - *Revisado em 2026-08-06 — mover a rotina de projeto:* o projeto de uma
     rotina passou a ser editável (antes o `<select>` era travado na edição). A
     troca **não carrega a rota antiga**: `inference_route` é re-derivada da
     política do projeto de destino no backend (o renderer não é autoridade
     sobre isso), e o modelo e a granularidade de commit — que dependiam do
     projeto antigo — voltam ao padrão do destino. A rota nunca é ampliada por
     mudança de projeto, e o evento `routine.save` registra origem → destino.
   - A troca é **recusada enquanto houver run vivo** da rotina (`scheduled`,
     `running`, `paused`, `waiting_approval`): o run guarda o `project_id` e a
     lista de arquivos que o usuário autorizou, então retomá-lo com a rotina já
     movida o deixaria com um pé em cada projeto. Runs encerrados não são
     reescritos — o histórico continua atribuído ao projeto em que rodou.
   - *Revisado em 2026-08-06 — escolha do modelo:* no editor, a rota **acompanha o modelo escolhido**
     (gravar rota e modelo em desacordo criaria sessões com o provedor de uma rota e
     o modelo de outra). Os modelos oferecidos são os que a **custódia** permite —
     perfil de sigilo do projeto ∩ teto da persona (`routineEligibleModels`) —, e não
     só os da rota padrão do projeto: um projeto que permite assinatura externa
     também permite rodar local, que é mais restritivo. O filtro por igualdade de
     rota escondia justamente as opções mais seguras. `saveRoutine` recusa rota fora
     desse teto (`isModeAllowed`), com auditoria — o gate não mora na UI.
   - *Ampliado em 2026-08-06:* a rotina guarda também o `inference_path` do endpoint
     (null = derivar do modo, para as rotinas anteriores). Sem ele, `InferenceMode` é
     lossy para `openai_compat` — não diz de QUAL servidor o modelo veio —, e o runner
     escolhia o provedor pelo modo. Com o caminho gravado, servidores OpenAI-compat
     (F16) passam a valer em rotinas; o gate de gravação e a checagem no início do run
     usam a **zona declarada do provedor**, não o modo, e reprovam quando ela não é
     determinável (provedor removido, desabilitado ou suspenso por certificado trocado).
3. **Toda execução de item é auditável.** No modo padrão, cada item é uma sessão
   inspecionável na íntegra (mensagens, tool calls, diffs propostos). No modo
   "saída em arquivo" (§3.8), a auditoria do sucesso migra para o par
   entrada→saída no disco + o registro do item no run; **falhas mantêm a sessão
   do item** para diagnóstico, e o run cria uma **sessão-resumo sintética**
   (prompt ilustrativo + resposta listando os arquivos gerados, com erros sempre
   por extenso — montada pelo runner, zero tokens).
4. **Confirmação com estimativa é obrigatória** antes de criar qualquer run
   (imediato ou agendado): N itens, ação, rota, modelo, projeto. É o momento em
   que o usuário autoriza o alcance do batch — não há disparo "silencioso".
5. **Concorrência declarada e limitada** *(revisado em 2026-08-06 — Fase 4)*: cada
   rotina tem `max_concurrency` (padrão **1**, teto `MAX_ROUTINE_CONCURRENCY` = 8),
   ajustável só para aquele disparo na tela "Rodar…", congelado no run ao confirmar
   e aplicado no runner (não só na UI). A
   tela de confirmação declara o ritmo junto com o alcance: é isso que o clique em
   Iniciar autoriza. Botão **Parar** interrompe em < 1 s preservando estado
   (`paused`, retomável), agora interrompendo todos os itens em execução.
   - *Texto anterior:* "1 item por run; 1 run em execução por projeto (demais em
     fila FIFO)". A metade "1 item por run" virou o padrão configurável acima. A
     metade "1 run por projeto" **nunca chegou a ser implementada** — `startBatchRun`
     sempre disparou `executeBatchRun` direto, sem fila — e segue não implementada:
     runs simultâneos do mesmo projeto continuam possíveis. Ver
     `feature-f6-paralelismo-de-rotinas.md` §2 e §7.
6. Entradas restritas ao workspace do projeto no MVP (pastas externas: Apêndice A).

## 6. Runner

- No processo main do Electron, reaproveitando `PiHarness`/fluxo de sessão
  existentes. Agendamento pontual via timer simples; ao iniciar o app, runs
  `scheduled` vencidos são tratados conforme `run_on_next_launch`.
- **Limitação honesta:** runs só executam com o app aberto. Isso é aceitável
  para o caso "deixar rodando de madrugada" (máquina ligada, app aberto) e é
  comunicado na tela de agendamento ("mantenha o PLEIADES aberto").

## 7. UI

- **View "Rotinas" no Rail:** lista com nome, projeto, ação, último run (status
  colorido + summary de uma linha), botão "Rodar…".
- **Editor de rotina (2 passos):** Ação (template/persona + mapeamento de
  campos) → Revisão (resumo de segurança: rota, modelo, projeto).
- **Fluxo de disparo (3 passos):** Entradas (pasta/glob ou seleção de arquivos,
  com preview da lista resolvida) → Quando (agora / às HH:MM) → Confirmação com
  estimativa.
- **Acompanhamento do run:** progresso N/M com lista de itens (status por item;
  clique abre a sessão do item), botão Parar, resumo agregado ao final.
- **Fila de pendências:** itens `waiting_approval` no topo da view Atividade +
  badge no Rail (mesmo padrão do contador de aprovações existente).
- **Telemetria de confiança na lista:** summary de uma linha por run (gerado
  pelo modelo ao final) + contadores (ok / erro / pendente) — para o usuário
  confiar sem abrir cada sessão.

## 8. Plano de implementação (fases)

1. **Fase 0 — Rotinas com disparo imediato:** contratos, editor, fluxo de
   disparo com entradas + confirmação, execução serial com sessão por item,
   progresso/Parar, histórico, idempotência simples.
2. **Fase 1 — Agendamento pontual** *(implementada em 2026-07-06)*:
   `schedule: at` (próxima ocorrência de HH:MM), timer no main; na abertura do
   app, runs vencidos seguem `run_on_next_launch` ('run' executa, 'skip'
   cancela com auditoria, 'ask' fica na lista com "Executar agora"/"Cancelar");
   fila de pendências mínima (§5.1 — gate marca item+run `waiting_approval`;
   decisão na conversa do item retoma o lote).
   *(Revisado na Fase 4: gate marca o ITEM; o run só vai a `waiting_approval` quando
   nenhum item vivo pode andar — o texto original do `BatchRunStatus`.)*
3. **Fase 2 (condicional a demanda real) — Agenda recorrente:** presets
   legíveis (diária/semanal + horário). Só entra se o uso das fases 0–1 mostrar
   necessidade; herda toda a infraestrutura da Fase 1.
4. **Fase 3 — Qualidade de vida:** notificações do SO ao concluir run agendado,
   relatório de execuções da semana.
5. **Fase 4 — Paralelismo por rotina** *(implementada em 2026-08-06)*:
   `max_concurrency` na rotina (padrão 1, teto 8), pool de workers no lugar do laço
   serial, gate por item em vez de por run, serialização das seções críticas por
   projeto (Git e registro de fontes) e parada de todos os itens em execução.
   Desenho, pontos de acoplamento e correções que vieram junto:
   `feature-f6-paralelismo-de-rotinas.md`.

## 9. Critérios de aceite

- Rotina "classificar documento" (template F2 + `{{arquivo}}`) disparada sobre
  pasta com 3 PDFs → 3 sessões auditáveis com resultado correto e summary
  agregado.
- Tela de confirmação exibe contagem correta de itens, rota e modelo antes de
  qualquer execução; cancelar na confirmação não cria run.
- Run agendado para 02:00 com projeto `local_strict` → jamais usa rota não
  local, mesmo se o modelo padrão do app mudar entre a criação e o horário.
- Item que exige gate durante run agendado → `waiting_approval`; demais itens
  concluem; ao abrir o app, aprovar retoma e conclui o item; negar cancela com
  auditoria.
- Batch de 50 arquivos: app responsivo, Parar interrompe em < 1 s e o run fica
  retomável. Com `max_concurrency: 1` (padrão) a execução é serial e na ordem da
  fila; com 4, no máximo 4 itens correm ao mesmo tempo e os 50 concluem.
- Re-disparo sobre a mesma pasta pula os itens já processados com sucesso
  (ou pergunta, conforme configuração).

## 10. Questões decididas (2026-07-06)

1. **Saída de relatórios em arquivo:** F2/rotina gera markdown no workspace;
   conversão para docx é ferramenta F7 separada, aplicada depois.
2. **Pendências de gate antigas:** nunca expiram sozinhas — nenhuma decisão
   automática. A fila mostra a idade de cada pendência e oferece cancelamento
   em lote.
3. **Orçamento de custo por run:** adiado. Fase 0 mostra apenas a estimativa na
   confirmação (+ botão Parar). Limite com aborto automático entra depois, com
   telemetria real de custos.

---

## Apêndice A — Fora do plano atual (registro para o futuro)

Itens deliberadamente removidos do plano; se a demanda surgir, exigem nova
discussão de requisitos:

- **Watch de pasta** (filesystem trigger): transforma o cliente num daemon;
  traz debounce, arquivos parciais, tempestade de eventos, limite diário.
  A versão v1 deste documento (git history, 2026-07-03) contém o desenho.
- **Pastas fora do workspace** como entrada de batch (ex.: pasta de rede de
  recebimento): exigiria aprovação tipo `external_approved` (F3).
- **Execução headless / com app fechado:** pertence ao PLEIADES SERVER, não ao
  harness.
- **Webhooks / API local:** fora por definição de produto — o harness é um
  cliente.
