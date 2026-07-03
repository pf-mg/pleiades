# F6 — Automações locais (RF-018 antecipado)

**Status:** Proposta para detalhamento — **inclui seção de fundamentos para amadurecer o tema**
**Data:** 2026-07-03
**Ordem de implementação:** 7 de 7
**Requisitos relacionados:** RF-018 (automações), RF-013 (gates), RF-019 (observabilidade)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`, `feature-f2-biblioteca-de-prompts.md`, `feature-f7-ferramentas.md`

---

## 1. Motivação

- **Aula 13:** a sequência final (n8n, monitoramento, C2A3) mostra o destino natural das
  personas: parar de *conversar* com a IA e deixá-la *trabalhar* — com supervisão. No
  contexto pericial: triagem de pasta de entrada, classificação de documentos recebidos,
  relatórios periódicos, atualização de wiki (F3).
- **RF-018** já define os princípios: "Automações têm dono, agenda, escopo, logs e
  pausa. Tarefas agendadas não ampliam permissão sem nova aprovação."
- Deixada por último **de propósito**: depende de F1/F2/F7 para ter *o que* executar, e
  é onde os riscos operacionais são maiores.

## 2. Fundamentos (seção de estudo — para amadurecer o desenho juntos)

O espaço de decisão de qualquer sistema de automação se organiza em quatro eixos:

### 2.1 Gatilhos (o que dispara)
| Gatilho | Exemplo pericial | Complexidade | Risco |
|---|---|---|---|
| **Manual** ("rodar agora") | "Triar os documentos da pasta de entrada" | Baixa | Baixo — humano presente |
| **Agenda** (cron) | Relatório semanal de atividade do setor | Média | Médio — roda sem ninguém olhando |
| **Watch de pasta** (filesystem) | Novo PDF chega → classificar + extrair | Média-alta | Médio-alto — volume imprevisível |
| **Webhook/fila externa** | Sistema institucional notifica caso novo | Alta | Alto — abre superfície de rede |

*(MVP: manual → agenda → watch. Webhook fica fora até haver demanda concreta.)*

### 2.2 Ações (o que executa)
- **Template (F2) com mapeamento de entrada:** determinístico no prompt, variável nos
  dados. Ex.: template "Classificar documento" com `{{arquivo}}` ← arquivo do evento.
- **Tarefa de persona (F1):** objetivo em linguagem natural executado agenticamente pela
  persona (herda teto de sigilo e ferramentas). Mais poderoso, menos previsível.
- **Pipeline de ferramentas (F7) sem LLM:** OCR em lote, hashes. Determinístico —
  às vezes a melhor automação nem usa modelo.

### 2.3 Saídas (onde chega o resultado)
- Sessão auditável (sempre — toda execução É uma sessão);
- Arquivo(s) no workspace (via gate/política de escrita do projeto);
- Notificação na UI (view Atividade; badge no Rail).

### 2.4 Postura frente a falhas e pendências (a decisão mais importante)
Quando uma automação encontra um permission gate sem humano presente, ela **pausa e
enfileira** — nunca decide sozinha. Isso define o caráter do sistema: as automações do
harness são "agentes de rascunho": preparam trabalho para revisão humana, não publicam
resultado final sem aprovação. É o que as diferencia de RPA cega e o que as torna
defensáveis institucionalmente (Aula 09, governança).

### 2.5 Comparação com n8n (referência da aula)
| | n8n | Automações do harness |
|---|---|---|
| Natureza | Integrador visual genérico | Execuções agênticas governadas |
| Fluxo | Grafo de nós explícito | Template/persona + política |
| Integrações | Centenas de apps | Workspace + ferramentas F7 |
| Governança | Por conta do operador | Herdada do projeto, auditada |
| Nicho | Conectar sistemas | Trabalho cognitivo local sobre arquivos |

Não competimos com n8n; para orquestração entre sistemas, n8n continua sendo a
ferramenta. O harness automatiza **trabalho cognitivo sobre dados locais governados**.

## 3. Escopo

### Objetivos
1. Contrato `Automation` + execuções (`AutomationRun`) auditáveis como sessões.
2. **Fase 0 deliberadamente manual:** "Rotinas" disparadas por um clique — constrói
   confiança e maturidade sem risco de agendamento.
3. Agenda (cron simplificado) e watch de pasta nas fases seguintes.
4. Fila de pendências: gates encontrados durante execução aparecem para aprovação
   posterior; automação pausada até resolução.
5. Kill switch global ("pausar todas as automações") sempre visível.

### Não objetivos
- Webhooks/gatilhos de rede; execução com app fechado (ver §6); orquestração multi-etapa
  com grafo (se a demanda surgir, é outra feature); retries automáticos sofisticados
  (MVP: falhou → notifica; humano decide).

## 4. Contratos (esboço)

```ts
export const AutomationTrigger = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('manual') }),
  z.object({
    kind: z.literal('schedule'),
    /** MVP: presets legíveis, não cron cru: diária/semanal/mensal + horário. */
    preset: z.enum(['daily', 'weekly', 'monthly']),
    time: z.string(),                       // "08:30"
    weekday: z.number().int().min(0).max(6).optional(),
    day_of_month: z.number().int().min(1).max(28).optional(),
  }),
  z.object({
    kind: z.literal('watch_folder'),
    relative_path: z.string(),              // dentro do workspace
    glob: z.string().default('*'),
    debounce_seconds: z.number().int().default(30),
  }),
]);

export const AutomationAction = z.discriminatedUnion('kind', [
  z.object({
    kind: z.literal('prompt_template'),     // F2
    template_id: z.string(),
    /** Mapeia campos do template a dados do evento: {"arquivo": "$event.file"} */
    input_mapping: z.record(z.string()),
  }),
  z.object({
    kind: z.literal('persona_task'),        // F1
    persona_id: z.string(),
    task_prompt: z.string(),                // pode conter $event.*
  }),
]);

export const Automation = z.object({
  automation_id: z.string(),
  name: z.string(),
  description: z.string().default(''),
  project_id: z.string(),                   // automação SEMPRE pertence a um projeto
  trigger: AutomationTrigger,
  action: AutomationAction,
  /** Config de execução — nunca amplia o que o projeto/persona permitem. */
  model: z.string().nullable().default(null),      // null = padrão do projeto/persona
  max_runtime_seconds: z.number().int().default(600),
  enabled: z.boolean().default(false),      // nasce desabilitada — ativação é ato explícito
  created_at: z.string(),
  updated_at: z.string(),
  last_run_at: z.string().nullable().default(null),
});

export const AutomationRun = z.object({
  run_id: z.string(),
  automation_id: z.string(),
  trigger_detail: z.string(),               // "manual", "agenda 08:30", "arquivo X.pdf"
  session_id: z.string(),                   // TODA execução é uma sessão auditável
  status: z.enum(['running', 'succeeded', 'failed', 'waiting_approval', 'cancelled']),
  started_at: z.string(),
  finished_at: z.string().nullable(),
  summary: z.string().default(''),          // uma linha de resultado p/ a lista
  error: z.string().nullable().default(null),
});
```

## 5. Regras de segurança (invariantes — não negociáveis)

1. **Nunca amplia permissão:** a execução roda com a política efetiva do projeto (e teto
   da persona, se houver). Gate necessário → `waiting_approval` + item na fila; sem
   auto-aprovação, sem "aprovar tudo desta automação" no MVP.
2. **Rota de inferência travada na criação:** trocar a rota exige editar a automação
   (ato auditado). Automação criada com `local_only` jamais envia dado para fora por
   mudança ambiental.
3. **Toda execução é uma sessão** — inspecionável na íntegra (mensagens, tool calls,
   diffs propostos) na UI normal de conversas.
4. **Watch de pasta:** debounce; ignora arquivos parciais (tamanho estável por N s);
   concorrência 1 por automação (fila FIFO das demais); limite diário de execuções
   configurável (proteção contra tempestade de eventos).
5. **Kill switch global** no Rail/Atividade; pausa imediata preservando estado.
6. Automação **nasce desabilitada**; ativar exibe resumo do que ela poderá fazer
   (pasta observada, ação, rota, modelo) para confirmação única.

## 6. Runner e limitação de MVP

- Runner no processo main do Electron (agenda via timer + `chokidar` para watch),
  reaproveitando `PiHarness`/fluxo de sessão existentes.
- **Limitação honesta do MVP: automações só executam com o app aberto.** Agenda perdida
  → política "executar na próxima abertura" (opt-in por automação). Execução headless é
  épico futuro (candidato natural: `pleiades-node`, que já existe no monorepo como
  processo separado).

## 7. UI

- **Nova view "Automações" no Rail** (ou aba na view Atividade — decidir): lista com
  nome, projeto, gatilho, última execução (status colorido), toggle, "Rodar agora".
- **Editor:** wizard em 3 passos — Gatilho → Ação (escolhe template/persona + mapeia
  campos) → Revisão (resumo de segurança) — espelhando §2.
- **Histórico:** lista de `AutomationRun` → clique abre a sessão correspondente.
- **Fila de pendências:** itens `waiting_approval` no topo da view Atividade + badge no
  Rail (mesmo padrão do contador de aprovações existente).

## 8. Plano de implementação (fases)

1. **Fase 0 — Rotinas manuais:** contrato + editor + "Rodar agora" + histórico + sessão
   por execução. *(Todo o valor de padronização, zero risco de agendamento. Esta fase
   também serve de laboratório para amadurecer §2 com uso real.)*
2. **Fase 1 — Agenda:** presets de agenda + política de agenda perdida + kill switch.
3. **Fase 2 — Watch de pasta:** chokidar + invariantes do §5.4 + limite diário.
4. **Fase 3 — Qualidade de vida:** fila de pendências consolidada, notificações do SO,
   relatório de execuções da semana (que pode, ele próprio, ser uma automação).

## 9. Critérios de aceite

- Rotina manual "classificar pasta de entrada" (template F2 + `{{arquivo}}`) processa
  3 PDFs e gera 3 sessões auditáveis com resultado correto.
- Automação agendada com projeto `local_strict` → jamais usa rota não local, mesmo se o
  modelo padrão do app mudar.
- Execução que tenta escrever fora da política → para em `waiting_approval`; aprovar na
  fila retoma e conclui; negar cancela com auditoria.
- Tempestade de 50 arquivos na pasta observada → execuções serializadas, limite diário
  respeitado, app permanece responsivo.
- Kill switch pausa tudo em < 1 s e o estado fica visível.

## 10. Questões em aberto (para amadurecer — discussão explícita solicitada)

1. **Modelo mental para o usuário:** "Rotinas" (nome amigável) vs "Automações"? Como
   apresentar sem parecer RPA nem prometer autonomia total?
2. Gate pendente por muito tempo: expira? Notifica de novo? Cancela após N dias?
3. Relatórios com saída em arquivo: template de saída (docx/md) é responsabilidade da
   automação (F2) ou de uma ferramenta F7 de "gerar relatório"?
4. Watch de pasta **fora** do workspace (ex.: pasta de rede de recebimento): permitir
   com aprovação tipo `external_approved` (F3) ou exigir que a pasta esteja no workspace?
5. Limites globais: máximo de automações ativas? Orçamento de tokens/tempo por dia para
   rotas pagas (quando aplicável)?
6. Telemetria mínima para confiança: o que a lista precisa mostrar para o usuário
   "confiar sem abrir cada sessão"? (proposta: summary de uma linha gerada pelo próprio
   modelo ao fim da execução + contadores de gates/erros.)
