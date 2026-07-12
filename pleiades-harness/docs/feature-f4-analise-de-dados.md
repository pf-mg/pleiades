# F4 — Análise de dados privados (arquivos → SQL → tabelas e gráficos)

**Status:** Fases 1–3 implementadas (2026-07-05); ver §11–§12. Falta o E2E do loop agêntico
com modelo real e o smoke test da build empacotada (§9) — inclui agora validar a extensão
`excel` do DuckDB na build empacotada, além do binding nativo.
**Data:** 2026-07-03
**Ordem de implementação:** 5 de 7
**Requisitos relacionados:** RF-012 (ferramentas), RF-013 (gates), RF-017 (política de inferência), §12A.4 (progresso)
**Documentos relacionados:** `features-overview.md`, `feature-f7-ferramentas.md`

---

## 1. Motivação

- **Aula 13:** "IA + Dados Privados" (autos de infração IBAMA consultados em linguagem
  natural), **BIA** ("Análise de Dados + IA — Tudo Local!") e ChatGPT DOU. São os
  exemplos que mais impressionam gestores: perguntas em português sobre dados internos,
  com resposta em tabela e gráfico — sem montar BI.
- **Aula 09:** o motivo de fazer isso local — LGPD, dados de investigação, custo. O
  harness pode entregar a experiência do Advanced Data Analysis do ChatGPT **dentro do
  perímetro**, com auditoria de cada consulta executada.
- Diferencial sobre BI tradicional: custo de manutenção ~zero (não há painel a manter;
  a pergunta é o painel).

## 2. Escopo

### Objetivos
1. Ingestão de arquivos tabulares do workspace (CSV, Parquet, XLSX, SQLite) em um
   **DuckDB por projeto**, sob demanda.
2. Ferramentas de function calling para o modelo: `descrever_esquema`, `executar_sql`
   (somente leitura), `amostrar_linhas` — implementadas sobre o motor do F7.
3. Artefatos na conversa: **tabela paginada** (export CSV) e **gráfico** (Vega-Lite,
   export PNG).
4. Loop completo: pergunta em linguagem natural → modelo consulta esquema → gera SQL →
   harness executa → resultado renderizado → modelo comenta.

### Não objetivos (nesta feature)
- Dashboards persistentes/atualizáveis (fase posterior; ver §9).
- Escrita/transformação de dados (ETL) — consultas são read-only no MVP.
- Mapas coropléticos/geo (o exemplo do Copilot na aula) — fase posterior, via extensão
  spatial do DuckDB.
- Conexão a bancos externos (Postgres institucional etc.) — pós-MVP, com gates de rede.

### 2.1 Fontes estruturadas derivadas de ferramentas F7

Além de arquivos tabulares fornecidos diretamente pelo usuário, o F4 deve aceitar datasets
produzidos por ferramentas locais: OCR, extração de entidades, metadados forenses,
inventário de arquivos e transcrição de mídia. Esse fluxo não transforma o motor SQL em
ETL: a ferramenta F7 produz um artefato tabular com proveniência, o harness o exporta para
CSV/JSONL/Parquet sob gate de escrita, e o arquivo resultante é registrado como uma fonte
normal do projeto.

O caminho de integração é:

```text
arquivo não tabular → ferramenta F7 → data_table → exportação governada → fonte F4 → DuckDB
```

Campos mínimos de proveniência devem acompanhar cada linha quando aplicáveis:
`source_file`, `source_sha256`, página ou intervalo temporal, método/modelo de extração e
confiança. Em processamento batch (F6), o harness pode consolidar os artefatos por item em
um único dataset sem enviar o conteúdo completo ao modelo.

## 3. Arquitetura

```
Workspace (CSV/XLSX/Parquet/SQLite)
        │  registrar como fonte (UI ou menção @)
        ▼
DuckDB do projeto  (~/.pleiades/analysis/<project_id>.duckdb)
        ▲                                   │
        │ executar_sql (read-only)          │ resultado (colunas/linhas, limites)
        │ descrever_esquema                 ▼
   Ferramentas F7 ◄──── function calling ──── Pi (modelo)
        │                                   │
        ▼                                   ▼
   AuditEvent                    Artefatos na conversa (tabela, Vega-Lite)
```

### 3.1 Motor: DuckDB
- Binding Node: **`@duckdb/node-api`** (N-API, prebuilds — mesmo racional do node-pty já
  empacotado; exigirá `asarUnpack` + validação em build empacotada, precedente em
  `embedded-pi-spec.md` §5).
- Leitura direta sem cópia sempre que possível: `read_csv_auto`, `read_parquet`,
  `ATTACH` para SQLite. XLSX: via extensão `excel`/`st_read` do DuckDB **ou** conversão
  prévia para CSV com aviso (decidir no detalhamento — ver §10).
- Um arquivo `.duckdb` por projeto guarda **views** apontando para os arquivos-fonte
  (não os dados), mais tabelas materializadas quando o usuário pedir explicitamente.

### 3.2 Ferramentas (construídas sobre F7, como "ferramentas do sistema")

```jsonc
// descrever_esquema: sem parâmetros → lista tabelas/views, colunas, tipos, nº de linhas
// amostrar_linhas:   { "tabela": string, "n": int<=50 } → primeiras/aleatórias N linhas
// executar_sql:      { "sql": string, "finalidade": string } → resultado limitado
```

- **Read-only garantido por construção:** conexão DuckDB aberta em modo read-only para
  `executar_sql`; além disso, rejeitar por parsing statements que não sejam `SELECT`/
  `WITH`/`DESCRIBE`/`SHOW`/`EXPLAIN` (defesa em profundidade).
- **Limites:** `LIMIT` implícito (ex.: 10.000 linhas para artefato; 200 para retorno ao
  modelo), timeout de consulta (ex.: 30 s), tamanho máximo de resultado serializado.
- O retorno **ao modelo** é uma amostra compacta + metadados (nº total de linhas); o
  artefato completo (até o limite) vai direto para a UI — evita estourar contexto.

### 3.3 Artefatos na conversa
- Estender os artefatos existentes (`renderer/components/artifacts.tsx`) com dois tipos:
  - `data_table`: colunas tipadas + linhas paginadas + ordenação client-side + botão
    "Exportar CSV" (grava no workspace via gate de escrita, ou download no preview web).
  - `chart`: especificação **Vega-Lite** gerada pelo modelo, renderizada com
    `vega-embed`; botão "Exportar PNG"; fallback para tabela quando a spec for inválida.
- Transporte: payload dos eventos de tool call já flui pelo `HarnessEvent`; o artefato é
  anexado à mensagem via `tool_call_ids` (contrato existente). Detalhar se criamos
  `artifact_id` próprio ao persistir (proposta: sim, seção `artifacts` no store, com
  `payload_storage_policy` respeitado).

### 3.4 Orientação de modelo (Aula 09)
- SQL confiável exige modelo capaz. Ao ativar o modo de análise com modelo local pequeno
  (heurística: < 20b / context window pequeno), exibir aviso: "modelos desta faixa podem
  gerar SQL incorreto; confira os resultados" — com link para trocar de modelo.
- O system prompt da análise instrui: sempre rodar `descrever_esquema` antes do primeiro
  SQL; nunca inventar nomes de coluna; explicar a consulta em uma frase (`finalidade`).

## 4. Fluxo do usuário (MVP)

1. No painel de contexto do projeto, seção **"Dados"**: registrar arquivos do workspace
   como fontes (ou mencionar `@dados.csv` e clicar "Analisar dados").
2. Harness cria/atualiza as views no DuckDB do projeto e mostra o esquema detectado.
3. Usuário pergunta: "Quais os 10 municípios com mais autos por tipo em 2024?"
4. Turno agêntico: modelo → `descrever_esquema` → `executar_sql` → artefato tabela →
   (opcional) segunda chamada gera Vega-Lite → artefato gráfico → comentário final.
5. Cada consulta aparece como tool call expansível (SQL visível — transparência) e gera
   `AuditEvent`.

## 5. Governança e segurança

- Dados **nunca saem da máquina** na rota `local_only`; nas rotas não locais, o que sai
  é o que sempre saiu (mensagens + retornos de ferramenta compactos) — e a confirmação
  padrão de conteúdo se aplica, listando as fontes de dados registradas.
- `executar_sql` é read-only por construção + parsing (§3.2). Materializar tabela ou
  exportar CSV → gate de escrita normal.
- SQL executado é sempre exibido (nada de consulta oculta) e auditado com hash da fonte.

## 6. Contratos e API (esboço)

```ts
export const DataSource = z.object({
  source_id: z.string(),
  project_id: z.string(),
  relative_path: z.string(),      // arquivo no workspace
  format: z.enum(['csv', 'parquet', 'xlsx', 'sqlite']),
  view_name: z.string(),           // nome da view no DuckDB
  registered_at: z.string(),
  last_refreshed_at: z.string().nullable(),
  row_count: z.number().int().nullable(),
});

listDataSources(projectId: string): Promise<DataSource[]>;
registerDataSource(projectId: string, relativePath: string): Promise<DataSource>;
removeDataSource(sourceId: string): Promise<void>;
refreshDataSource(sourceId: string): Promise<DataSource>;  // re-inferir esquema
```

## 7. Dependências

- **F7 (Ferramentas):** as três ferramentas são "do sistema", registradas pelo mesmo
  shim/registro do F7. Implementar F7 primeiro evita um mecanismo paralelo.
- **Fase 3 do roadmap Pi (RPC estruturado):** não bloqueia — os eventos de tool call já
  fluem — mas melhora a fidelidade da renderização.
- Novas deps: `@duckdb/node-api`, `vega`, `vega-lite`, `vega-embed`.

## 8. Plano de implementação (fases)

1. **Fase 1 — fundação de dados:** dep DuckDB + empacotamento validado + `DataSource` +
   seção "Dados" na UI + `descrever_esquema`/`executar_sql`/`amostrar_linhas` como
   ferramentas do sistema + artefato `data_table`. *(Pergunta → SQL → tabela.)*
2. **Fase 2 — gráficos:** artefato `chart` Vega-Lite + prompt de geração de spec +
   exportar PNG/CSV.
3. **Fase 3 — qualidade:** ~~aviso de faixa de modelo~~, ~~refresh de fontes~~ (já existia desde
   as Fases 1–2, só não estava registrado aqui), ~~XLSX definitivo~~, ~~limites configuráveis~~ —
   os quatro itens prontos, ver §12.
4. **Fase 4 (futuro):** análises salvas ("perguntas fixadas" re-executáveis — embrião de
   dashboard), extensão spatial/coropléticos, fontes externas com gates.

## 9. Critérios de aceite

- Registrar CSV de 100k linhas → esquema correto; pergunta quantitativa → SQL visível,
  tabela correta, gráfico de barras coerente; tudo com Ollama local, offline.
- SQL com `UPDATE`/`DROP` gerado pelo modelo → rejeitado antes de executar, erro
  estruturado volta ao modelo, `AuditEvent` registrado.
- Consulta > timeout → cancelada com mensagem clara; app não trava (§12A.4).
- Exportar CSV do resultado → passa por gate de escrita e aparece no workspace.
- Build empacotada (electron-builder) executa consultas (validação do binding nativo).

## 10. Questões em aberto — decisões do detalhamento (2026-07-05)

1. ~~Binding DuckDB~~ → **`@duckdb/node-api` 1.5.4** (N-API). Spike A confirmou carga em
   subprocess `ELECTRON_RUN_AS_NODE` via caminho absoluto. Empacotamento nos 3 SOs é
   follow-up (asarUnpack + validação no afterPack já configurados). Plano B `duckdb-wasm`
   não foi necessário.
2. ~~XLSX~~ → **implementado na Fase 3** (2026-07-05) via extensão nativa `excel` do DuckDB
   (`read_xlsx`, core desde 1.5.4 — não precisou de `spatial`/`st_read`). Ver §12. SQLite
   continua emitindo erro acionável ("converta para CSV/Parquet") — fora do escopo da Fase 3.
3. ~~Local do `.duckdb`~~ → **`~/.pleiades/analysis/<project_id>.duckdb`** (decidido com o usuário).
4. ~~Artefatos persistidos~~ → **não persistidos nesta rodada** (Fase 3). `artifact_ids` vive só
   no `UiMessage` (renderer); o tool call com SQL continua auditável. Trade-off: reabrir sessão
   antiga não re-renderiza a tabela.
5. ~~Persona de sistema vs ad hoc~~ → **persona de sistema "Analista de Dados"** (`origin:'system'`,
   não editável/removível, teto `local_strict`). Ferramentas também auto-incluídas quando o
   projeto tem fontes registradas (análise ad-hoc sem trocar de persona).
6. ~~Few-shot Vega-Lite~~ → **sim**: exemplos de spec (barra/linha/pizza/heatmap) embutidos no
   system prompt da persona; a regra "spec sem o campo `data`" também está na descrição da ferramenta.

## 11. Notas de implementação (Fases 1–2)

Arquitetura e detalhes em `spike-f4-duckdb.md`. Resumo:

- **Motor**: `apps/desktop/src/main/analysisEngine.ts` (main process, RW: cria/atualiza/remove
  views sobre `read_csv_auto`/`read_parquet`; conexão fechada após cada registro) +
  `apps/desktop/resources/data-tools/` (scripts `.mjs` read-only executados por Node embutido:
  `_lib.mjs` com `runQuery`/`describeSchema`/`buildChart`, `sql-guard.mjs` com `assertReadOnlySql`).
- **Ferramentas do sistema** (`packages/project-store/src/system-tools.ts`): `descrever_esquema`,
  `executar_sql`, `amostrar_linhas`, `gerar_grafico` — registradas via o motor F7
  (`command: [process.execPath, script]`), com `ELECTRON_RUN_AS_NODE` e `PLEIADES_ANALYSIS_DB`/
  `PLEIADES_DUCKDB_MODULE` encaminhados pelo shim.
- **Canal de artefatos**: o script emite `{model_text, artifact}`; o shim envia só `model_text` ao
  modelo e põe `artifact` em `details.pleiades_artifact`; `piHarness.emitPiToolUpdate` extrai e
  emite `HarnessEvent 'artifact'`; a UI renderiza `DataTableCard`/`ChartCard` (bloco próprio,
  sempre visível — não sob `showAgentSteps`).
- **⚠️ Achado (CSP)**: o `index.html` do renderer tem `default-src 'self'` sem `unsafe-eval`, e o
  Vega compila expressões via `new Function()`. Solução: `vega-embed` com `ast: true` +
  `expressionInterpreter` do `vega-interpreter` (interpretador de AST, CSP-safe). Sem isso o
  gráfico quebra também no Electron empacotado.
- **Read-only garantido** por construção (conexão DuckDB `access_mode: 'READ_ONLY'`) + parsing
  (`assertReadOnlySql` rejeita não-SELECT e keywords mutadoras), com teste vitest.

### Caminho nativo forçado + auto-registro (ajuste pós-teste com modelo real)
Modelos agênticos fortes (ex.: gpt-5.5-codex) tendem a **escrever Python + matplotlib** via a
ferramenta `bash` do Pi em vez de usar as ferramentas nativas — e, sem matplotlib instalado, o
gráfico falha e vira uma imagem markdown quebrada. Correções:
- **Prompt das personas de dados** proíbe explicitamente Python/`bash`/imagens para dados e
  gráficos ("você não tem pandas/matplotlib") e manda usar só `descrever_esquema`/`executar_sql`/
  `amostrar_linhas`/`gerar_grafico` (alinhado ao RF-020 — Python não embarcado).
- **Render de \`\`\`vega-lite no markdown** (`VegaChart` + handler `pre` no `Md`) e **imagem markdown
  degrada para legenda** (a CSP bloqueia imagens): mesmo que o modelo embuta a spec no texto, o
  gráfico aparece; e nunca mais aparece ícone quebrado.
- **Auto-registro** (`autoRegisterWorkspaceData` em `realBackend`): quando a sessão usa análise
  (persona com as ferramentas), o harness registra como views os CSV/Parquet do workspace ainda
  não registrados antes do turno — a análise ad-hoc funciona sem passo manual na aba "Dados".

### Registro vira mecânica interna; aba "Dados" vira navegador (revisão de UX, jul/2026)
O conceito de "registrar fonte de dados" saiu da UI — era detalhe de implementação (criar view no
DuckDB) vazando para o usuário, que abria uma conversa de análise, citava `@arquivo.csv` e ouvia
do modelo que "nenhuma fonte estava registrada". Mudanças:
- **Menção `@arquivo` tabular registra/atualiza a view automaticamente** no turno, independente de
  persona (`autoRegisterWorkspaceData` agora recebe as menções); as ferramentas de análise entram
  no mesmo turno via `resolveToolsForSession` (hasData). Re-menção re-infere o esquema (substitui
  o antigo botão "Reindexar").
- **Aba "Dados" é um navegador de estrutura**: lista os arquivos tabulares do workspace (com
  busca) e carrega colunas/tipos/linhas sob demanda ao expandir (`describeDataFile`, novo endpoint
  que registra a view internamente na primeira consulta). Sem botões Registrar/Reindexar/Remover;
  a API `registerDataSource`/`removeDataSource`/`refreshDataSource` foi removida do contrato.
- **`descrever_esquema` mostra o arquivo de origem** de cada view (tabela de metadados
  `__pleiades_sources__`, gravada pelo `analysisEngine`), para o modelo conectar a menção
  `@arquivo` ao nome sanitizado da view.

### Guidance de análise desacoplada da persona (relato de usabilidade, jul/2026)
Relato de uso real: usuário abriu conversa sem trocar para a persona "Analista de Dados" num
projeto com muitos CSVs registrados; a resposta veio ruim e lenta. Causa: as ferramentas do
sistema já entravam no turno via `hasData` (`resolveToolsForSession`), mas as regras de uso
(schema-first, proibição de Python/`bash`) só existiam no `system_prompt` da persona — sem
trocar de persona, o modelo tinha as ferramentas mas não a instrução. Correção:
- `DATA_ANALYSIS_GUIDANCE` (`packages/contracts/src/index.ts`) extraída do corpo comum das
  personas de sistema como constante exportada; `analistaSystemPrompt` passou a compô-la.
- `realBackend.ts`: `sessionHasDataTools` (mesmo critério do `hasData` de
  `resolveToolsForSession`) decide se o turno via Pi injeta `DATA_ANALYSIS_GUIDANCE` em
  `piSystemExtras` quando a persona ativa **não** é `psn_system_analista`/
  `psn_system_analista_publicos` (que já a embutem) — cobre também a primeira menção `@arquivo`
  tabular no turno (antes do `autoRegisterWorkspaceData` rodar). Assim qualquer conversa com
  dados no projeto recebe a orientação correta, ad-hoc ou não.

### Gráfico Vega renderiza vazio — causa raiz: autosize sem medição confiável do container (jul/2026)
Relato: com a persona "Analista de Dados Públicos" ativa, o modelo chama `executar_sql` (tabela
correta) e depois `gerar_grafico` — mas o card "Gráfico" renderizava praticamente em branco, sem
o fallback de erro do `VegaChart` (que mostraria "Não foi possível renderizar..." ou uma tabela).
Console do DevTools não mostrava erro, só avisos inofensivos (`Dropping "fit-y" because spec has
discrete height`, versão v5 vs v6.4.3 do Vega-Lite instalado). Inspecionando o elemento
`<canvas>` no DevTools: **72px de largura** — o gráfico renderizava, só que minúsculo.
- **Causa**: a spec do modelo pedia `autosize: "fit-y"` sem `width`/`height` fixos; o Vega-Lite
  precisa medir o container no momento do embed para resolver o "fit", e nesse layout (card
  recém-montado dentro da lista de mensagens) a medição capturava o container antes do layout
  estabilizar — canvas de poucos px.
- **Tentativa revertida primeiro**: cheguei a fazer `buildChart` (`_lib.mjs`) emitir também um
  artefato `data_table` (e `emitPiToolUpdate` em `piHarness.ts` aceitar `pleiades_artifact` como
  array), pensando que o problema fosse falta de tabela — mas o modelo já chamava
  `executar_sql` antes, então isso só duplicou a tabela na conversa sem tocar no bug real do
  gráfico. Revertido; `buildChart` voltou a emitir só o artefato `chart`.
- **Correção**: `VegaChart.tsx` (`prepareSpec`) descarta o `autosize` vindo da spec do modelo e
  aplica `width`/`height` fixos (560×320) quando ausentes, antes de passar para `vega-embed`. O
  CSS (`.chart-embed canvas { max-width:100%; height:auto }`) já cuida do responsivo por fora —
  não é necessário que o próprio Vega meça o container.

### Verificação feita
- vitest: guarda SQL (aceita/rejeita), `systemToolRegistryEntries`, seed idempotente da persona de
  sistema e não-remoção, CRUD de `DataSource` no mock — 35 testes verdes.
- Scripts `.mjs` validados de ponta a ponta contra um DuckDB real (esquema, consulta com amostra +
  artefato, rejeição de DROP/UPDATE/DELETE/ATTACH).
- QA :5181 (mock): aba "Dados", `DataTableCard` (ordenação/paginação/export CSV) e `ChartCard`
  (canvas Vega sob CSP, export PNG) renderizando.

### Verificação pendente
- **E2E do loop agêntico com modelo real** (modelo chama `executar_sql` no Electron e o artefato
  aparece) — não executado por instabilidade dos modelos disponíveis no dia; componentes validados
  isoladamente, falta o teste ligando todos ao vivo.
- **Smoke test da build empacotada** (`npm run package`) para confirmar o binding nativo em
  `app.asar.unpacked` (critério §9).

## 12. Notas de implementação (Fase 3 — 2026-07-05)

Os quatro itens da Fase 3 (§8): aviso de faixa de modelo, limites configuráveis, XLSX
definitivo e refresh de fontes (este último já existia desde as Fases 1–2 — `refreshDataSource`
no `PleiadesClient`, `refreshView` em `analysisEngine.ts` e o botão "Reindexar" no `DadosTab`
do `ContextPanel.tsx` já recriavam a view e recontavam linhas; só faltava marcar como concluído).

- **Aviso de faixa de modelo** (§3.4): `isSmallModelForAnalysis` (`renderer/util.ts`) sinaliza
  modelo < 20b (regex no `model_id`/`display_name`, ex. `qwen2.5:14b`) ou `context_window` <
  8192. `Conversation.tsx` calcula o "modo de análise" (persona de sistema `psn_system_analista`/
  `psn_system_analista_publicos` OU projeto com fontes de dados registradas — mesmo critério de
  `resolveToolsForSession` no backend) e mostra um `.banner` (âmbar, padrão já usado no aviso de
  conteúdo não-local do Composer) logo abaixo do cabeçalho da conversa quando as duas condições
  batem, apontando para o seletor de modelo do Composer.
- **Limites configuráveis** (§3.2): três novos campos em `AppSettings`/`HarnessSettings`
  (`analysisRowLimit` 100–100.000/10k, `analysisSampleLimit` 10–2.000/200,
  `analysisTimeoutSeconds` 5–300s/30s — mesmo padrão de clamp do `piTimeoutSeconds` existente).
  Persistem em `~/.pleiades/settings.json`; UI em Configurações → novo card "Análise de dados"
  (`Panels.tsx`). `piHarness.ts` repassa os três como env vars
  (`PLEIADES_ANALYSIS_ROW_LIMIT`/`_SAMPLE_LIMIT`/`_TIMEOUT_MS`) a cada turno; `_lib.mjs` lê essas
  env vars com fallback nos defaults históricos (nenhuma mudança de comportamento para quem não
  configurar nada). O timeout do subprocesso da ferramenta (`systemToolRegistryEntries`,
  antes fixo em 35s) agora acompanha `analysisTimeoutSeconds + 5s` de margem.
- **XLSX definitivo** (§3.1, §10.2): spike confirmou que o DuckDB 1.5.4 já traz a extensão
  `excel` **no repositório core** (não precisou de `spatial`/`st_read` nem de `FROM community`) —
  `read_xlsx(caminho, header=true, normalize_names=true, ignore_errors=true)` lê a primeira
  planilha e normaliza nomes de coluna (`"Nome Completo"` → `nome_completo`) para funcionar em SQL
  sem aspas. `analysisEngine.ts`: `ensureXlsxExtension()` roda `INSTALL excel; LOAD excel;` na
  conexão read-write antes de criar/atualizar a view (`registerView`/`refreshView`); erro de rede
  na instalação vira mensagem acionável ("converta para CSV") em vez do erro cru do DuckDB. A
  extensão baixada fica em cache local (`~/.duckdb/extensions`) — os subprocessos read-only do
  `_lib.mjs` a carregam de lá automaticamente (`autoload_known_extensions`, padrão do DuckDB),
  sem precisar de rede nem de `LOAD` explícito nas consultas do modelo. **Trade-off aceito**: a
  primeira vez que um XLSX é registrado em cada máquina exige rede (mesma natureza do binding
  nativo, já flagado como risco de empacotamento no §9/§11) — depois funciona 100% offline.
  `TABULAR_EXTS` do auto-registro ad-hoc (`realBackend.ts`) passou a incluir `.xlsx`/`.xls`.

### Verificação feita
- vitest: suíte completa (36 testes, incluindo os 35 anteriores) segue verde.
- QA :5181 (mock): banner de modelo pequeno aparece com `qwen2.5:14b` (projeto com fontes de
  dados registradas) e some com modelos grandes/cloud; os três campos em Configurações →
  Análise de dados carregam os defaults e persistem edição (testado com o timeout).
- XLSX: E2E manual fora do harness com `@duckdb/node-api` real — gerou um `.xlsx` real via
  `write_xlsx`, registrou a view (`INSTALL`/`LOAD` na conexão RW), consultou esquema e linhas por
  uma conexão read-only separada (simulando o subprocess do `_lib.mjs`) sem precisar repetir o
  `LOAD` — esquema e dados corretos, nomes de coluna normalizados.

### Verificação pendente
- Teste com modelo real pequeno gerando SQL de fato incorreto (o aviso hoje é heurístico/estático,
  não observa o comportamento real do modelo).
- XLSX na build empacotada + numa máquina genuinamente offline na primeira instalação da extensão
  (confirmar que a mensagem de erro acionável aparece em vez de travar o turno).
