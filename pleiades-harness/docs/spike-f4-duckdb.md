# Spike F4 — DuckDB + canal de artefatos (Fase 1)

**Data:** 2026-07-04
**Veredito: GO** para ambos os riscos.

## Spike A — @duckdb/node-api em subprocess ELECTRON_RUN_AS_NODE — ✅ GO

`@duckdb/node-api` 1.5.4 instalado (binding nativo `@duckdb/node-bindings-darwin-arm64/duckdb.node`). Validado:

- Um `.mjs` lançado como `process.execPath <script>` com `ELECTRON_RUN_AS_NODE=1`, com `cwd` = pasta de projeto arbitrária (não a do app), **carrega o DuckDB** resolvendo o módulo por caminho absoluto: `createRequire(PLEIADES_DUCKDB_MODULE)` + `import(require.resolve('@duckdb/node-api'))`.
- `read_csv_auto`, `CREATE VIEW`, agregações e `access_mode: 'READ_ONLY'` (sobre arquivo) funcionam.
- **Aprendizados aplicados ao `_lib.mjs`:** (a) DuckDB devolve `sum()`/contagens como **BigInt** → serialização precisa de replacer (`jsonSafe`); (b) tipos de coluna via `String(reader.columnTypes()[i])` (→ "VARCHAR", "HUGEINT"); (c) fluxo read-write (criar view) → fechar → read-only (consultar) funciona entre instâncias separadas do mesmo arquivo.
- **Empacotado:** follow-up (asarUnpack `@duckdb/**` + validação no afterPack já configurados; o smoke test do DMG é o gate final — critério §9).

Validação de ponta a ponta dos scripts reais (`descrever_esquema`, `executar_sql`) contra um DuckDB com view sobre CSV: esquema correto, `model_text` compacto + artefato `data_table` completo, e a guarda de SQL rejeitando `DROP/UPDATE/DELETE/ATTACH`.

## Spike B — passthrough do artefato via `details` — ✅ GO (por precedente + inspeção)

Objetivo: confirmar que `{ model_text, artifact }` do subprocess chega à UI via `tool_execution_end.result.details` sem inflar o contexto do modelo, e medir o teto de tamanho.

- O **spike do F7** já confirmou que o Pi **preserva `result.details`** no `tool_execution_end` (visto no payload: `"result": { "content": [...], "details": {} }`).
- **Inspeção do `piHarness`:** o leitor de linha (`stdoutBuffer += chunk; indexOf('\n')`) acumula até o `\n` **sem limite de buffer** — só o log de debug trunca em 1200 chars; a linha real vai inteira ao `JSON.parse`. Nenhum cap de tamanho de resultado encontrado no `agent-loop.js` do Pi.
- O artefato de 10k linhas mede ~457 KB de JSON — trivial para pipe/JSON/memória.
- A tentativa de round-trip ao vivo ficou bloqueada por instabilidade dos modelos disponíveis no momento (OpenRouter travando; modelo local 30b lento demais para o loop de tool call). **A prova definitiva fica no E2E integrado** (tarefa de verificação): o modelo chama `executar_sql`, a tabela aparece na conversa e o `model_text` (não as 10k linhas) é o que vai ao contexto.

**Decisão:** adotado o **passthrough** (mais simples). Fallback documentado caso o E2E revele truncamento: ref por arquivo temporário (`details.pleiades_artifact_ref` → piHarness lê+unlink).
