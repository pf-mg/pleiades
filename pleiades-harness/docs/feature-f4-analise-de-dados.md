# F4 — Análise de dados privados (arquivos → SQL → tabelas e gráficos)

**Status:** Proposta para detalhamento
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
3. **Fase 3 — qualidade:** aviso de faixa de modelo, refresh de fontes, XLSX definitivo,
   limites configuráveis.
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

## 10. Questões em aberto (para o detalhamento)

1. Binding DuckDB: `@duckdb/node-api` (novo, N-API) vs `duckdb` (legado) — validar
   empacotamento nos três SOs; plano B: `duckdb-wasm` (mais lento, zero nativo).
2. XLSX: extensão do DuckDB vs conversão prévia (proposta: extensão; fallback conversão).
3. Onde vive o `.duckdb`: `~/.pleiades/analysis/` (proposta — fora do workspace, não
   polui o Git do usuário) vs `.pleiades/` dentro do workspace (portátil com a pasta).
4. Artefatos persistidos no store: política de retenção/tamanho (resultados grandes).
5. O modo análise deve ser uma **persona de sistema** (sinergia F1: "Analista de Dados"
   com system prompt especializado) ou instruções injetadas ad hoc? (proposta: persona
   de sistema — ganha teto de sigilo e aparece na galeria.)
6. Vega-Lite: dar ao modelo exemplos few-shot fixos de specs (barra, linha, pizza,
   heatmap) no prompt da ferramenta? (proposta: sim — melhora muito modelos menores.)
