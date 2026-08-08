# F1 — Personas (assistentes restritos)

**Status:** Fases 1–3 implementadas (verificado em auditoria de código, 2026-07-25;
recursos de persona ampliados em 2026-08-08):
contrato `Persona` com `secrecy_ceiling`, `enabled_skill_ids`/`enabled_tool_ids` e personas
`origin: 'system'`; seleção de skills, ferramentas F7 e wikis OKF de projeto; CRUD completo
no `PleiadesClient`; view em
`renderer/components/AssistantsPanel.tsx`. Export/import JSON também entregue (ver F9
Fase 1). Sem fase obrigatória pendente.
**Data:** 2026-07-03 (detalhamento: 2026-07-04; status revisado em 2026-07-25)
**Ordem de implementação:** 2 de 7
**Requisitos relacionados:** RF-016 (instruções), RF-017 (política de inferência), RF-015 (skills por projeto/thread)
**Documentos relacionados:** `features-overview.md`, `feature-f2-biblioteca-de-prompts.md`, `feature-f3-conhecimento-local-okf.md`

---

## 1. Motivação

- **Aula 13 (Aplicações Avançadas):** personas são "agentes restritos" — chatbots
  especializados com orientação, conteúdo e ferramentas adequadas a uma área. As
  "Personas internas" demonstradas (geração de Relatório de IPL e ACT, classificação de
  mensagens DCI, extração para MISP/i2) são o caso de uso corporativo mais tangível.
- **Diferencial:** CustomGPT/Gems/Projects fazem isso **fora** do perímetro institucional.
  O harness faria **dentro**: persona local, offline quando preciso, com teto de sigilo e
  trilha de auditoria. Nenhuma ferramenta de mercado oferece essa combinação.
- Hoje o harness tem sessões e projetos, mas nenhum conceito de "assistente configurado";
  cada conversa parte do zero.

## 2. Escopo

### Objetivos
1. Entidade `Persona` com instruções de sistema, modelo padrão, **teto de sigilo**,
   skills/ferramentas habilitadas e perguntas quebra-gelo.
2. Galeria de personas (nova view "Assistentes") + criação/edição/duplicação.
3. Conversa com persona: chip visível no cabeçalho e em cada resposta; instruções
   aplicadas nos dois caminhos (chat simples via Ollama e agêntico via Pi).
4. Governança: política efetiva = **a mais restritiva** entre teto da persona, perfil do
   projeto e política central; violação bloqueia a troca de modelo/rota com mensagem clara.
5. Exportação/importação em JSON (compartilhamento por arquivo).

### Não objetivos (nesta feature)
- Distribuição central de personas via PLEIADES Server (pós-MVP; espelha RF-015).
- Base global própria da persona, utilizável fora de projetos (depende dos bundles globais da F3).
- Multi-agente/orquestração de personas.

## 3. Contratos (zod, em `packages/contracts`)

```ts
export const Persona = z.object({
  persona_id: z.string(),
  name: z.string(),
  description: z.string().default(''),
  /** Identidade visual leve: emoji + cor (sem upload de imagem no MVP). */
  icon: z.string().default('🤖'),
  color: z.string().default('violet'),
  /** Instruções de sistema em markdown — o "cérebro" da persona. */
  system_prompt: z.string(),
  /** Perguntas quebra-gelo exibidas ao iniciar conversa (estilo CustomGPT). */
  starter_questions: z.array(z.string()).default([]),
  /** Modelo/rota sugeridos ao iniciar conversa com a persona. */
  default_provider: ModelProvider.nullable().default(null),
  default_model: z.string().nullable().default(null),
  /**
   * Teto de sigilo: a persona NUNCA roda em rota mais permissiva que isto.
   * Ex.: persona de classificação de documentos sensíveis → 'local_strict'.
   */
  secrecy_ceiling: SecrecyProfile.default('mixed_controlled'),
  /** Pacotes habilitados quando a persona está ativa (ids de SkillPackage). */
  enabled_skill_ids: z.array(z.string()).default([]),
  enabled_tool_ids: z.array(z.string()).default([]),
  /** Bundles OKF usados pela persona; vazio herda as wikis padrão do projeto. */
  knowledge_bundle_ids: z.array(z.string()).default([]),
  origin: z.enum(['local', 'imported']).default('local'),
  /** Última conversa iniciada com a persona — reservado para ordenação "Recentes" (pós-MVP). */
  last_used_at: z.string().nullable().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});
```

**Alteração em `Session`:** novo campo `persona_id: z.string().nullable().default(null)`.

**Alteração em `Message`:** novo campo `persona_prompt_hash: z.string().nullable().default(null)`
— SHA-256 do `system_prompt` vigente no turno que gerou a resposta (ver §7). O hash fica na
mensagem (não na sessão) para que uma sessão continuada após edição da persona registre com
precisão qual versão produziu cada resposta.

## 4. Materialização das instruções

### 4.1 Caminho agêntico (Pi)

**Spike resolvido (2026-07-04, Pi embutido 0.80.2 — docs no próprio pacote,
`node_modules/@earendil-works/pi-coding-agent/docs/usage.md`):**

- **Mecanismo escolhido: `--append-system-prompt <texto>` em todo turno**, inclusive
  com `--continue` — o system prompt do Pi é reconstruído a cada execução, então a flag
  é stateless: nada é gravado em disco, sem lógica de "regravar se `updated_at` mudou".
  Anexa ao prompt padrão do Pi (que ensina o uso de ferramentas), não o substitui.
- Alternativas descartadas:
  - `--system-prompt` **substitui** o prompt padrão — quebraria o comportamento
    agêntico do Pi.
  - `APPEND_SYSTEM.md` por arquivo: no config dir global (`~/.pleiades/pi-home/agent`)
    causaria corrida entre sessões concorrentes; em `.pi/` do projeto **é ignorado em
    modo não-interativo** sem trust (`defaultProjectTrust: ask` → ignora em
    `--print`/`--mode json`, exatamente como o `piHarness.ts` roda o Pi) e ainda
    gravaria na pasta do usuário.
- Ressalva registrada: o prompt aparece como argumento de processo (visível em `ps`
  enquanto o turno roda). Aceito no MVP — máquina local mono-usuário e o prompt não é
  credencial. O `redactArgs()` do `piHarness.ts` já trunca argumentos longos nos logs.
- Bônus do spike: `--skill <path>` (repetível) e `--no-skills` mapeiam diretamente
  `enabled_skill_ids` → linha de comando; `--no-context-files` já é usado em sessões
  sem projeto, então a persona funciona nos dois modos.

### 4.2 Caminho de chat simples (Ollama direto)
- `packages/core/src/ollama.ts`: prepend de mensagem `role: system` com o
  `system_prompt` na chamada de chat. Multi-turn já é suportado; a mensagem de sistema
  entra uma vez no início do histórico enviado.

### 4.3 Ordem persona × instruções de projeto (resolve questão 2 do detalhamento)
- A mecânica do Pi define a ordem: `--append-system-prompt` entra **no system prompt**;
  os context files do workspace (`AGENTS.md`) são anexados **depois**. Logo:
  **persona primeiro (identidade), convenções do projeto depois** — o caminho Ollama
  espelha a mesma ordem por consistência.
- UI: ambas as fontes visíveis ao usuário ("quais instruções influenciaram esta
  resposta"), conforme RF-016.

### 4.4 Rota governada (`pleiades_server`)
- Enviar o system prompt como parte do payload de `/chat` se a API suportar mensagens de
  sistema; caso contrário, prefixar de forma explícita e documentada. Detalhar quando a
  feature chegar a essas rotas.

## 5. API do cliente (`PleiadesClient`)

```ts
listPersonas(): Promise<Persona[]>;
savePersona(p: Partial<Persona> & { name: string; system_prompt: string }): Promise<Persona>;
deletePersona(personaId: string): Promise<void>;
exportPersonas(personaIds: string[]): Promise<string>;
importPersonas(json: string): Promise<Persona[]>;
/** createSession já existente passa a aceitar persona_id no Partial<Session>. */
```

Persistência: seção `personas` em `~/.pleiades/store.json`.

## 6. UI

### 6.0 Pontos de entrada (como uma conversa com persona começa)

1. **Galeria → "Conversar em projeto" (fluxo principal):** escolhe o projeto e cria a
   conversa já com `project_id`, `persona_id` e o modelo padrão da persona (respeitando o teto), navega para a view
   de conversa vazia com os quebra-gelos visíveis.
2. **Seletor no cabeçalho da thread vazia:** o `+` da Sidebar segue criando conversa
   sem persona (avulsa ou de projeto). Enquanto a conversa está vazia, o cabeçalho
   mostra um chip "Sem assistente ▾" com picker de personas. **Após a primeira mensagem
   enviada, a persona trava** — uma conversa tem no máximo uma persona, do início ao
   fim (política efetiva estável; o hash por mensagem cobre edições da persona entre
   turnos, não trocas de persona).
3. **Em projeto:** `persona_id` e `project_id` coexistem em `Session`; a política
   efetiva é a interseção do §7. Na fase 3, `Project.default_persona_id` pré-seleciona
   a persona em conversas novas do projeto (destravável antes da primeira mensagem).

Fora do MVP: "Conversar neste projeto…" direto do card da galeria (o ponto 2 cobre o
caso com menos UI; promover se houver demanda).

### 6.1 Telas

1. **Nova view "Assistentes" no Rail:** galeria de cards (ícone, nome, descrição, teto de
   sigilo como selo colorido — mesma linguagem visual dos caminhos de inferência),
   botão "Conversar" em cada card.
2. **Editor de persona:** campos básicos + editor markdown do `system_prompt` (com
   contagem aproximada de tokens), lista de quebra-gelos, seletor de modelo padrão
   (filtrado pelo teto de sigilo), checklist de skills/ferramentas instaladas e bases OKF
   registradas nos projetos, e um painel "Testar" que abre uma conversa descartável com
   a persona.
3. **Na conversa:** chip da persona no cabeçalho da thread e badge nas respostas
   (ao lado do selo de caminho de inferência já existente). Quebra-gelos aparecem como
   botões quando a conversa está vazia.
4. **ModelSelector:** quando há persona ativa, modelos/rotas acima do teto aparecem
   desabilitados com o motivo ("bloqueado pelo teto de sigilo da persona X").

## 7. Governança, segurança e auditoria

- **Política efetiva = interseção dos caminhos de inferência permitidos** por persona,
  projeto e política central. `SecrecyProfile` não é linearmente ordenável
  (`mixed_controlled` não é comparável a `pi_subscriptions_allowed` num eixo único),
  então "min()" é indefinido — cada perfil mapeia para um **conjunto** de caminhos
  permitidos e a política efetiva é `persona ∩ projeto ∩ central`. Interseção vazia
  bloqueia o início da conversa com mensagem que nomeia os perfis em conflito.
  Sem exceções e sem prompt de "tem certeza?" para ampliar — ampliar simplesmente não é
  possível pela UI (mensagem explica o porquê).
- **Auditabilidade pericial:** cada resposta do assistente grava em `Message` o
  `persona_prompt_hash` (SHA-256 do `system_prompt` vigente naquele turno). Permite
  responder "qual versão da persona produziu esta resposta?" com precisão de mensagem,
  mesmo em sessão continuada após edição da persona — relevante para laudos e revisão.
- Importação valida com zod; personas importadas exibem `origin='imported'` e o teto de
  sigilo em destaque antes do primeiro uso (confirmação única).
- `AuditEvent` para: criação, edição (com hash novo), importação, exclusão, primeiro uso.

## 8. Sinergias

- **F2:** `PromptTemplate.persona_id` permite "template da persona"; o editor da persona
  lista os templates vinculados. Quebra-gelos podem ser promovidos a templates.
- **F3:** `knowledge_bundle_ids` conecta a persona a bundles OKF (ex.: persona "Consultor
  de Legislação Ambiental" + bundle da legislação).
- **F6:** automações executam "como" uma persona — herdam teto e ferramentas.

## 9. Plano de implementação (fases)

~~0. Spike~~ — **resolvido em 2026-07-04 sem código** (§4.1): o Pi 0.80.2 embutido tem
`--append-system-prompt`; a fase 2 encolheu de "materializar arquivos" para "passar flags".

**Primeira entrega = Fases 1+2+3** (decisão §11.4): a governança é o diferencial da
feature — persona sem teto de sigilo aplicado seria só um CustomGPT local.

1. **Fase 1 — núcleo:** contrato + store + view Assistentes + editor + chat simples com
   system prompt (Ollama). Persona funcional para conversa não agêntica.
2. **Fase 2 — Pi:** `--append-system-prompt` + `--skill` no `piArgs()` + hash por mensagem.
3. **Fase 3 — governança fina:** teto de sigilo aplicado no ModelSelector (interseção,
   §7) + selos + bloqueios + `Project.default_persona_id`.
4. **Fase 4 — troca (entrega seguinte):** exportar/importar JSON + confirmação de
   primeiro uso de importadas.

## 10. Critérios de aceite

- Criar persona "Classificador DCI" com teto `local_strict` → só modelos locais aparecem
  habilitados; conversa simples e agêntica respondem seguindo as instruções.
- Editar o system prompt → nova conversa registra hash diferente; sessões antigas mantêm
  o hash da época.
- Persona com skill habilitada → skill ativa no turno agêntico; sem a persona, inativa
  (se o projeto não a habilitar).
- Persona com ferramenta habilitada → ferramenta entra no registro do turno, mantendo
  configuração, segredos e gates F7.
- Persona com wikis selecionadas → em conversa de projeto entram somente as bases
  selecionadas que pertencem àquele projeto; sem seleção, valem as wikis padrão.
- Exportar/importar persona com pacote de recursos — ou pacote de projeto quando houver wiki —
  preserva o comportamento e as dependências.
- `preview:web` (mock) exibe galeria e editor.

## 11. Decisões de detalhamento (2026-07-04)

Questões do detalhamento resolvidas com o usuário:

1. **Mecanismo Pi: `--append-system-prompt` por turno** (spike resolvido lendo os docs
   do Pi 0.80.2 embutido — detalhes e alternativas descartadas em §4.1). Ressalva aceita:
   prompt visível em `ps` durante o turno (máquina local mono-usuário).
2. **Hash de auditoria por mensagem** (`Message.persona_prompt_hash`), não por sessão —
   sessão continuada após edição da persona registra com precisão qual versão produziu
   cada resposta (§3, §7).
3. **Galeria: alfabética + busca no MVP** (mesmo padrão da F2). `last_used_at` já entra
   no contrato para habilitar ordenação "Recentes" depois, sem migração.
4. **Primeira entrega: Fases 1+2+3 juntas** — inclui a governança (teto de sigilo no
   ModelSelector), que é o diferencial da feature. Fase 4 (export/import) fica para a
   entrega seguinte.

Decisões derivadas da investigação (não exigiam escolha):

5. **Ordem das instruções: persona primeiro, projeto depois** — imposta pela mecânica do
   Pi (append entra no system prompt; `AGENTS.md` do workspace é anexado depois); o
   caminho Ollama espelha (§4.3). Inverte a proposta original da spec.
6. **"min()" de sigilo substituído por interseção de conjuntos** — `SecrecyProfile` não
   tem ordem total; a política efetiva é `persona ∩ projeto ∩ central` sobre os caminhos
   de inferência permitidos (§7).

Pontos menores decididos por default (revisáveis):

7. **Persona padrão por projeto:** sim, `Project.default_persona_id`, na fase 3.
8. **Painel "Testar": sessão efêmera, fora do store**, e limitada ao caminho de chat
   simples na primeira versão — o caminho agêntico cria diretório de sessão Pi em disco
   (`~/.pleiades/pi-sessions/<id>`), o que conflita com "descartável"; teste agêntico
   pode vir depois com limpeza do diretório ao fechar.
