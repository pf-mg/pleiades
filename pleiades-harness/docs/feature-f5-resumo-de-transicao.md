# F5 — Gestão de foco: resumo de transição e medidor de contexto

**Status:** Implementada (MVP — fases 1 a 3, conforme respostas do PM em §9)
**Data:** 2026-07-03 · Implementação: 2026-07-04
**Ordem de implementação:** 3 de 7
**Requisitos relacionados:** RF-004 (chat unificado), RF-009 (histórico — parcial), §12A.4
**Documentos relacionados:** `features-overview.md`

---

## 1. Motivação

- **Aula 07, seção "Foco é tudo":** conversa longa degrada qualidade; a recomendação
  ensinada é "peça um resumo e inicie nova conversa" (*handoff summary*, dica 15 do
  The Neuron). Usuários corporativos não entendem janela de contexto — o app deve
  torná-la visível e oferecer a saída com um clique.
- É a feature mais barata da lista e melhora **todas** as outras (personas, análise de
  dados e conversas agênticas longas se beneficiam de transições limpas).

## 2. Escopo

### Objetivos
1. **Medidor de contexto** na composer: estimativa de uso da janela do modelo atual.
2. **"Resumir e continuar em nova conversa":** gera resumo de transição, cria nova sessão
   herdando projeto/persona/modelo e vincula as duas sessões.
3. Sugestão proativa quando o uso do contexto passa de limiar configurável.

### Não objetivos
- Histórico em árvore completo (RF-009 continua pós-MVP; esta feature cria apenas o
  vínculo linear `continuada de → continuada em`).
- Compactação automática/transparente de contexto (o usuário sempre decide).
- Tokenização exata por modelo (MVP usa heurística; ver §4).

## 3. Contratos

**Alterações em `Session`:**

```ts
continued_from_session_id: z.string().nullable().default(null),
continued_to_session_id: z.string().nullable().default(null),
```

**Novo método no `PleiadesClient`:**

```ts
/**
 * Gera o resumo de transição da sessão (usando o modelo/rota da própria sessão),
 * cria a nova sessão vinculada e retorna ambas atualizadas.
 */
summarizeAndContinue(sessionId: string): Promise<{ from: Session; to: Session }>;
```

## 4. Medidor de contexto

- **Estimativa MVP:** `tokens ≈ ceil(chars / 4)` sobre a soma de (mensagens da thread +
  conteúdo de menções `@` + system prompt da persona). Suficiente para orientar; precisão
  exata não é objetivo.
- **Capacidade:** `ModelEndpoint.context_window` (já existe no contrato; vem do
  `--list-models` do Pi e pode ser complementado para modelos Ollama).
- **UI:** barra fina discreta na composer com percentual; estados:
  - `< 70%` — neutra, sem chamar atenção;
  - `70–90%` — âmbar + tooltip explicativo ("a conversa está longa; qualidade pode cair");
  - `> 90%` — vermelha + botão inline "Resumir e continuar".
- Quando `context_window` é desconhecido, o medidor fica oculto (não inventar).

## 5. Resumo de transição (handoff)

### Fluxo
1. Usuário aciona (menu da conversa ou botão do medidor) → modal de confirmação mostra o
   que será incluído no resumo e o destino (mesmo modelo/rota — nada sai do perímetro que
   a sessão já usa).
2. Harness envia ao modelo da sessão um prompt fixo de sumarização (pt-BR) com o
   histórico da thread. O prompt pede: objetivo da conversa, decisões tomadas, estado
   atual, pendências e próximos passos, arquivos/artefatos relevantes (paths), em
   markdown compacto.
3. Cria nova sessão: mesmo `project_id`, `persona_id`, modelo, rota e políticas;
   título "«título anterior» (continuação)".
4. Insere o resumo na nova sessão como **primeira mensagem visível** (role `system` na
   renderização, estilo distinto "Resumo de transição") — e o inclui no contexto enviado
   ao modelo nos turnos seguintes.
5. Vincula: `from.continued_to_session_id = to.session_id` e vice-versa. A sessão antiga
   permanece intacta (não é arquivada nem apagada).

### Conteúdo do resumo — regras
- **Não** inclui conteúdo integral de arquivos mencionados — apenas os caminhos (o
  usuário re-menciona se precisar; evita vazar conteúdo para o novo contexto sem intenção).
- Logs de ferramenta entram apenas como conclusões ("ferramenta X gerou Y"), não o log bruto.
- Respeita `storage_policy`/`redaction_policy` da sessão de origem.
- No caminho agêntico, a nova sessão ganha **novo** diretório Pi (sem `--continue` da
  antiga) — a transição é exatamente o corte de contexto que se deseja.

### UI
- Menu "⋯" da conversa: "Resumir e continuar em nova conversa".
- Na sessão antiga, banner no rodapé: "Continuada em → [nova sessão]".
- Na nova, banner no topo: "← Continuação de [sessão anterior]". Ambos navegáveis.
- Sidebar mostra um pequeno indicador de encadeamento (ex.: "⤷") na sessão continuação.

## 6. Governança e auditoria

- O resumo é gerado **pelo mesmo modelo/rota da sessão** — não há novo destino de dados,
  logo não há nova confirmação de saída de conteúdo.
- `AuditEvent`: "sessão X continuada em Y (resumo de transição gerado por <modelo>)".

## 7. Plano de implementação (fases)

1. **Fase 1 — medidor:** estimativa de tokens no renderer (`store.tsx` + `Composer.tsx`),
   estados visuais. Nenhuma mudança de backend além de garantir `context_window` para
   modelos locais quando disponível.
2. **Fase 2 — handoff:** contrato + `summarizeAndContinue` no backend real e no mock +
   UI de confirmação + banners de vínculo.
3. **Fase 3 — proatividade:** sugestão automática no limiar de 90% (dispensável nas
   configurações).

## 8. Critérios de aceite

- Conversa longa em modelo local → medidor sobe; acima de 90% aparece o botão.
- Acionar handoff → nova sessão com resumo em pt-BR, mesmo projeto/persona/modelo;
  navegação entre as duas funciona nos dois sentidos.
- Resumo não contém conteúdo integral de arquivos mencionados (apenas caminhos).
- Sessão de origem permanece utilizável (o vínculo não a bloqueia).
- Funciona no `preview:web` com resumo mockado.

## 9. Questões em aberto (para o detalhamento)

1. O prompt de sumarização deve ser editável pelo usuário (via F2, como template
   especial) ou fixo? (proposta: fixo no MVP; editável quando F2 estiver madura.)
R. O prompt de sumarização pode ser fixo no MVP.

2. Limiar e comportamento quando a thread cabe inteira no modelo mas está "suja"
   (assuntos misturados): oferecer handoff manual sempre, independente do medidor? (sim.)
R. Concordo, pode oferecer handoff manual.

3. Para threads gigantes que nem cabem no modelo para sumarizar: sumarização em blocos
   (map-reduce) ou cortar para as últimas N mensagens? (proposta MVP: últimas N + aviso.)
R. Concordo com MVP: últimas N + aviso.

4. Interação com RF-009 (árvore) no futuro: o vínculo continuada-de/para deve ser
   modelado como aresta genérica desde já? (proposta: manter campos simples; migrar se a
   árvore chegar.)
R. Concordo com manter campos simples e migrar se a árvore chegar.
