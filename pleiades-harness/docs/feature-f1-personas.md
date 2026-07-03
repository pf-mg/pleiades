# F1 — Personas (assistentes restritos)

**Status:** Proposta para detalhamento
**Data:** 2026-07-03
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
- Base de conhecimento da persona (chega com F3 — o contrato já reserva o campo).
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
  /** Reservado para F3 (bundles OKF de conhecimento). Vazio no MVP. */
  knowledge_bundle_ids: z.array(z.string()).default([]),
  origin: z.enum(['local', 'imported']).default('local'),
  /** Hash do system_prompt no momento do uso — auditabilidade (ver §7). */
  created_at: z.string(),
  updated_at: z.string(),
});
```

**Alteração em `Session`:** novo campo `persona_id: z.string().nullable().default(null)`
e `persona_prompt_hash: z.string().nullable().default(null)` (snapshot para auditoria).

## 4. Materialização das instruções

### 4.1 Caminho agêntico (Pi)
- O harness já cria um diretório por sessão (`~/.pleiades/pi-sessions/<id>`,
  `piHarness.ts:363`). Ao iniciar sessão com persona, gravar as instruções nesse
  diretório no formato que o Pi consome como contexto de projeto (`AGENTS.md`).
- **⚠️ Verificação necessária (spike):** confirmar no Pi 0.80.x qual arquivo é lido a
  partir do `cwd`/`--session-dir` (`AGENTS.md`, `SYSTEM.md`, ambos?) e se existe flag de
  system prompt adicional (`--append-system-prompt` ou equivalente). O RF-016 menciona
  `AGENTS.md`/`SYSTEM.md` do Pi. Nota: em sessões **com projeto**, o `cwd` é a raiz do
  workspace — não devemos gravar `AGENTS.md` na pasta do usuário sem consentimento;
  preferir o mecanismo de session-dir/flag. Este é o principal risco técnico da feature.
- Em turnos com `--continue`, as instruções não precisam ser reenviadas (ficam na
  sessão Pi); regravar apenas se `persona.updated_at` mudou (e registrar a mudança).

### 4.2 Caminho de chat simples (Ollama direto)
- `packages/core/src/ollama.ts`: prepend de mensagem `role: system` com o
  `system_prompt` na chamada de chat. Multi-turn já é suportado; a mensagem de sistema
  entra uma vez no início do histórico enviado.

### 4.3 Rotas governadas (`pleiades_server` / `openshift_ai`)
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

1. **Nova view "Assistentes" no Rail:** galeria de cards (ícone, nome, descrição, teto de
   sigilo como selo colorido — mesma linguagem visual dos caminhos de inferência),
   botão "Conversar" em cada card.
2. **Editor de persona:** campos básicos + editor markdown do `system_prompt` (com
   contagem aproximada de tokens), lista de quebra-gelos, seletor de modelo padrão
   (filtrado pelo teto de sigilo), checklist de skills/ferramentas instaladas, e um
   painel "Testar" que abre uma conversa descartável com a persona.
3. **Na conversa:** chip da persona no cabeçalho da thread e badge nas respostas
   (ao lado do selo de caminho de inferência já existente). Quebra-gelos aparecem como
   botões quando a conversa está vazia.
4. **ModelSelector:** quando há persona ativa, modelos/rotas acima do teto aparecem
   desabilitados com o motivo ("bloqueado pelo teto de sigilo da persona X").

## 7. Governança, segurança e auditoria

- **Política efetiva = min(teto da persona, perfil do projeto, política central).**
  Sem exceções e sem prompt de "tem certeza?" para ampliar — ampliar simplesmente não é
  possível pela UI (mensagem explica o porquê).
- **Auditabilidade pericial:** ao iniciar/continuar conversa, gravar em `Session` o
  `persona_prompt_hash` (SHA-256 do `system_prompt`). Permite responder "qual versão da
  persona produziu esta resposta?" — relevante para laudos e revisão.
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

0. **Spike:** confirmar mecanismo de instruções no Pi 0.80.x (§4.1) — meio dia.
1. **Fase 1 — núcleo:** contrato + store + view Assistentes + editor + chat simples com
   system prompt (Ollama). Persona funcional para conversa não agêntica.
2. **Fase 2 — Pi:** materialização de instruções no caminho agêntico + snapshot de hash.
3. **Fase 3 — governança fina:** teto de sigilo aplicado no ModelSelector + selos + bloqueios.
4. **Fase 4 — troca:** exportar/importar JSON + confirmação de primeiro uso de importadas.

## 10. Critérios de aceite

- Criar persona "Classificador DCI" com teto `local_strict` → só modelos locais aparecem
  habilitados; conversa simples e agêntica respondem seguindo as instruções.
- Editar o system prompt → nova conversa registra hash diferente; sessões antigas mantêm
  o hash da época.
- Persona com skill habilitada → skill ativa no turno agêntico; sem a persona, inativa
  (se o projeto não a habilitar).
- Exportar/importar persona entre duas máquinas → comportamento idêntico.
- `preview:web` (mock) exibe galeria e editor.

## 11. Questões em aberto (para o detalhamento)

1. Resultado do spike §4.1 (AGENTS.md vs SYSTEM.md vs flag) — define a Fase 2.
2. Interação persona × instruções de projeto (RF-016): concatenar? Ordem? Proposta:
   projeto primeiro, persona depois, ambas visíveis ao usuário ("quais instruções
   influenciaram esta resposta").
3. Persona padrão por projeto (`Project.default_persona_id`)? Proposta: sim, mas em fase 3+.
4. Limite de personas exibidas na galeria/ordenação (uso recente vs alfabética).
5. O painel "Testar" cria sessão real marcada como descartável ou sessão efêmera fora do
   store? (proposta: efêmera, não persistida).
