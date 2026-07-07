// Lib compartilhado das ferramentas de dados (F4). NÃO é bundlado — roda como .mjs cru
// dentro de um subprocess lançado pelo shim (process.execPath + ELECTRON_RUN_AS_NODE=1).
// Resolve o @duckdb/node-api por caminho absoluto (PLEIADES_DUCKDB_MODULE), pois em build
// empacotada o módulo vive em app.asar.unpacked, longe deste script.
import { createRequire } from 'node:module';
import { assertReadOnlySql } from './sql-guard.mjs';

export { assertReadOnlySql };

// F4 Fase 3 — limites configuráveis via settings.json (repassados como env vars pelo
// piHarness); caem nos mesmos defaults históricos quando a env var não vier definida.
function envInt(name, fallback) {
  const raw = Number(process.env[name]);
  return Number.isFinite(raw) && raw > 0 ? raw : fallback;
}
const ROW_LIMIT = envInt('PLEIADES_ANALYSIS_ROW_LIMIT', 10_000); // teto do artefato que vai à UI
const SAMPLE_LIMIT = envInt('PLEIADES_ANALYSIS_SAMPLE_LIMIT', 200); // amostra que vai ao modelo
const TIMEOUT_MS = envInt('PLEIADES_ANALYSIS_TIMEOUT_MS', 30_000);

let duckdbModulePromise = null;
function loadDuckDB() {
  if (!duckdbModulePromise) {
    const moduleDir = process.env.PLEIADES_DUCKDB_MODULE;
    if (!moduleDir) throw new Error('PLEIADES_DUCKDB_MODULE não definido — não é possível localizar o DuckDB.');
    const require = createRequire(moduleDir.endsWith('/') ? moduleDir : moduleDir + '/');
    duckdbModulePromise = import(require.resolve('@duckdb/node-api'));
  }
  return duckdbModulePromise;
}

function dbPath() {
  const p = process.env.PLEIADES_ANALYSIS_DB;
  if (!p) throw new Error('PLEIADES_ANALYSIS_DB não definido — nenhum banco de análise para este projeto.');
  return p;
}

/** Converte BigInt para número (ou string, se estourar o inteiro seguro) — JSON não serializa BigInt. */
export function jsonSafe(value) {
  if (typeof value === 'bigint') {
    return value <= 9007199254740991n && value >= -9007199254740991n ? Number(value) : value.toString();
  }
  return value;
}

function safeRows(rows) {
  return rows.map((row) => row.map(jsonSafe));
}

/**
 * Reanexa os schemas SQLite registrados pelo analysisEngine (o ATTACH não sobrevive a uma
 * reconexão — este subprocess reabre `PLEIADES_ANALYSIS_DB` do zero a cada chamada de ferramenta).
 * Lê o metadado gravado em `__pleiades_sqlite_sources__` e reexecuta o mesmo ATTACH.
 */
async function attachRegisteredSqliteSources(connection) {
  try {
    const check = await connection.runAndReadAll(
      "SELECT 1 FROM information_schema.tables WHERE table_name = '__pleiades_sqlite_sources__'",
    );
    if (check.getRowsJS().length === 0) return new Map();
  } catch {
    return new Map();
  }
  try {
    await connection.run('INSTALL sqlite_scanner;');
    await connection.run('LOAD sqlite_scanner;');
  } catch {
    return new Map(); // offline sem cache local da extensão — segue sem os schemas SQLite anexados
  }
  const reader = await connection.runAndReadAll(
    'SELECT schema_name, file_path, attach_clause FROM __pleiades_sqlite_sources__',
  );
  const rows = reader.getRowsJS();
  for (const [schemaName, filePath, clause] of rows) {
    try {
      await connection.run(
        `ATTACH '${String(filePath).replace(/'/g, "''")}' AS "${String(schemaName).replace(/"/g, '""')}" ${clause}`,
      );
    } catch {
      /* arquivo pode ter sumido do disco — ignora e segue sem essa fonte */
    }
  }
  return new Map(rows.map(([schemaName, filePath]) => [String(schemaName), String(filePath)]));
}

async function openReadOnly() {
  const { DuckDBInstance } = await loadDuckDB();
  const instance = await DuckDBInstance.create(dbPath(), { access_mode: 'READ_ONLY' });
  const connection = await instance.connect();
  const sqliteSourceFiles = await attachRegisteredSqliteSources(connection);
  return { instance, connection, sqliteSourceFiles };
}

/** Corrida com timeout: a promessa da consulta contra um relógio. */
function withTimeout(promise, ms, onTimeout) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      onTimeout?.();
      reject(new Error(`Consulta excedeu o tempo limite de ${ms / 1000}s.`));
    }, ms);
    promise.then(
      (v) => {
        clearTimeout(timer);
        resolve(v);
      },
      (e) => {
        clearTimeout(timer);
        reject(e);
      },
    );
  });
}

/**
 * Lista tabelas/views com colunas, tipos e nº de linhas. Retorna texto compacto para o modelo.
 * Fontes SQLite entram como um catálogo à parte (uma por arquivo anexado via ATTACH) — os nomes
 * aparecem qualificados (`schema.tabela`) e, quando disponível, o DDL original do SQLite
 * (`CREATE TABLE ...`) é incluído para o modelo identificar chaves estrangeiras e montar JOINs
 * entre tabelas relacionadas sem inventar relação por nome de coluna.
 */
const INTERNAL_TABLES = ['__pleiades_sqlite_sources__', '__pleiades_sources__'];

/** Mapa view/schema → arquivo de origem no workspace (gravado pelo analysisEngine ao registrar). */
async function loadSourcePaths(connection) {
  try {
    const reader = await connection.runAndReadAll('SELECT view_name, relative_path FROM __pleiades_sources__');
    return new Map(reader.getRowsJS().map(([v, p]) => [String(v), String(p)]));
  } catch {
    return new Map(); // banco antigo sem a tabela de metadados — segue sem os caminhos
  }
}

export async function describeSchema() {
  const { connection, sqliteSourceFiles } = await openReadOnly();
  const mainReader = await connection.runAndReadAll('SELECT current_database()');
  const mainCatalog = String(mainReader.getRowsJS()[0][0]);
  const sourcePaths = await loadSourcePaths(connection);

  // duckdb_tables() NÃO inclui views — e toda fonte CSV/Parquet/XLSX é registrada como VIEW.
  // Une com duckdb_views() (sem as internas do catálogo) para listar as duas coisas.
  const tablesReader = await connection.runAndReadAll(
    "SELECT database_name, table_name FROM duckdb_tables() WHERE database_name != 'system' " +
      "UNION ALL SELECT database_name, view_name FROM duckdb_views() WHERE NOT internal AND database_name != 'system' " +
      'ORDER BY 1, 2',
  );
  const entries = tablesReader
    .getRowsJS()
    .map((r) => ({ db: String(r[0]), table: String(r[1]) }))
    .filter((e) => !(e.db === mainCatalog && INTERNAL_TABLES.includes(e.table)));

  const lines = [];
  for (const { db, table } of entries) {
    const qualifiedIdent = db === mainCatalog ? `"${table}"` : `"${db}"."${table}"`;
    const displayName = db === mainCatalog ? table : `${db}.${table}`;
    const colReader = await connection.runAndReadAll(
      `SELECT column_name, data_type FROM information_schema.columns WHERE table_catalog = '${db.replace(/'/g, "''")}' AND table_name = '${table.replace(/'/g, "''")}' ORDER BY ordinal_position`,
    );
    const cols = colReader.getRowsJS().map((r) => `${r[0]} ${r[1]}`);
    let count = null;
    try {
      const cReader = await connection.runAndReadAll(`SELECT count(*) FROM ${qualifiedIdent}`);
      count = jsonSafe(cReader.getRowsJS()[0][0]);
    } catch {
      /* view pode falhar se a fonte sumiu */
    }
    let ddl = null;
    const sqliteFile = sqliteSourceFiles?.get(db);
    if (sqliteFile) {
      try {
        const ddlReader = await connection.runAndReadAll(
          `SELECT sql FROM sqlite_scan('${sqliteFile.replace(/'/g, "''")}', 'sqlite_master') WHERE type = 'table' AND name = '${table.replace(/'/g, "''")}'`,
        );
        ddl = ddlReader.getRowsJS()[0]?.[0] ?? null;
      } catch {
        /* best-effort — segue sem o DDL se a leitura de sqlite_master falhar */
      }
    }
    // Caminho do arquivo de origem: conecta a view ao arquivo que o usuário citou (@arquivo).
    const sourcePath = sourcePaths.get(db === mainCatalog ? table : db);
    lines.push(
      `- ${displayName}${sourcePath ? ` (arquivo "${sourcePath}")` : ''}${count != null ? ` (${count} linhas)` : ''}: ${cols.join(', ')}` +
        (ddl ? `\n  DDL original (chaves estrangeiras): ${String(ddl).replace(/\s+/g, ' ').trim()}` : ''),
    );
  }
  const text = entries.length
    ? `Tabelas/views disponíveis (fontes SQLite usam nome qualificado "schema.tabela" — use-o em JOINs entre tabelas relacionadas):\n${lines.join('\n')}`
    : 'Nenhuma fonte de dados disponível neste projeto ainda. Peça ao usuário para citar o arquivo tabular com @ na conversa (o registro é automático) ou para adicionar um CSV/Parquet/XLSX/SQLite à pasta do projeto.';
  return { model_text: text, artifact: null };
}

/** Primeiras N linhas de uma tabela (N ≤ 50). */
export async function sampleRows(table, n) {
  if (typeof table !== 'string' || !/^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?$/.test(table)) {
    throw new Error(`Nome de tabela inválido: ${table}`);
  }
  const limit = Math.min(Math.max(1, Number(n) || 10), 50);
  const ident = table.split('.').map((p) => `"${p}"`).join('.');
  const { connection } = await openReadOnly();
  const reader = await connection.runAndReadAll(`SELECT * FROM ${ident} LIMIT ${limit}`);
  const columns = reader.columnNames().map((name, i) => ({ name, type: String(reader.columnTypes()[i]) }));
  const rows = safeRows(reader.getRowsJS());
  const text = markdownTable(columns.map((c) => c.name), rows);
  return { model_text: `Amostra de ${rows.length} linha(s) de ${table}:\n\n${text}`, artifact: null };
}

/**
 * Executa uma consulta somente-leitura. Retorna ao modelo uma amostra ≤200 linhas + metadados;
 * o artefato completo (≤10k) vai para a UI via o campo `artifact`.
 */
export async function runQuery(sql, finalidade, sourceIds = []) {
  assertReadOnlySql(sql);
  const { instance, connection } = await openReadOnly();
  const wrapped = `SELECT * FROM (${sql.replace(/;\s*$/, '')}) AS _pleiades_q LIMIT ${ROW_LIMIT + 1}`;
  const reader = await withTimeout(connection.runAndReadAll(wrapped), TIMEOUT_MS, () => {
    try {
      instance.closeSync?.();
    } catch {
      /* best-effort */
    }
  });
  const columns = reader.columnNames().map((name, i) => ({ name, type: String(reader.columnTypes()[i]) }));
  const allRows = safeRows(reader.getRowsJS());
  const truncated = allRows.length > ROW_LIMIT;
  const rows = truncated ? allRows.slice(0, ROW_LIMIT) : allRows;
  const totalRows = rows.length; // nota: total real ≥ este quando truncado

  const sample = rows.slice(0, SAMPLE_LIMIT);
  const sampleText = markdownTable(columns.map((c) => c.name), sample);
  const model_text = [
    finalidade ? `Consulta (${finalidade}):` : 'Consulta executada:',
    '```sql',
    sql.trim(),
    '```',
    truncated
      ? `Resultado truncado no limite de ${ROW_LIMIT} linhas (a tabela na conversa mostra até esse limite).`
      : `${totalRows} linha(s) no total.` + (totalRows > SAMPLE_LIMIT ? ` Mostrando as primeiras ${SAMPLE_LIMIT}.` : ''),
    '',
    sampleText,
  ].join('\n');

  const artifact = {
    kind: 'data_table',
    artifact_id: `art_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`,
    columns,
    rows,
    total_rows: truncated ? ROW_LIMIT : totalRows,
    truncated,
    sql: sql.trim(),
    source_ids: sourceIds,
  };
  return { model_text, artifact };
}

/** Roda o SQL e injeta as linhas (como objetos) em `spec.data.values` de uma spec Vega-Lite (fase 2). */
export async function buildChart(sql, vegaLiteSpec, finalidade) {
  assertReadOnlySql(sql);
  const { connection } = await openReadOnly();
  const wrapped = `SELECT * FROM (${sql.replace(/;\s*$/, '')}) AS _pleiades_q LIMIT ${ROW_LIMIT}`;
  const reader = await withTimeout(connection.runAndReadAll(wrapped), TIMEOUT_MS);
  const names = reader.columnNames();
  const rows = safeRows(reader.getRowsJS());
  const values = rows.map((row) => Object.fromEntries(names.map((n, i) => [n, row[i]])));
  const spec = { ...(vegaLiteSpec || {}), data: { values } };
  const artifact = {
    kind: 'chart',
    artifact_id: `art_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`,
    vega_lite_spec: spec,
    sql: sql.trim(),
  };
  return {
    model_text: `Gráfico gerado a partir de ${values.length} linha(s)${finalidade ? ` (${finalidade})` : ''}.`,
    artifact,
  };
}

function markdownTable(headers, rows) {
  if (rows.length === 0) return '_(sem linhas)_';
  const head = `| ${headers.join(' | ')} |`;
  const sep = `| ${headers.map(() => '---').join(' | ')} |`;
  const body = rows
    .map((r) => `| ${r.map((c) => (c == null ? '' : String(c)).replace(/\|/g, '\\|')).join(' | ')} |`)
    .join('\n');
  return `${head}\n${sep}\n${body}`;
}

/** Lê o payload JSON `{arguments, workspace_root}` do stdin. */
export function readStdin() {
  return new Promise((resolve, reject) => {
    let data = '';
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', (c) => (data += c));
    process.stdin.on('end', () => {
      try {
        resolve(data ? JSON.parse(data) : {});
      } catch (e) {
        reject(new Error(`stdin não é JSON válido: ${e.message}`));
      }
    });
    process.stdin.on('error', reject);
  });
}

/** Emite o envelope `{model_text, artifact}` no stdout e encerra. Erros vão para o stderr + exit 1. */
export async function runTool(fn) {
  try {
    const payload = await readStdin();
    const result = await fn(payload.arguments ?? {}, payload);
    process.stdout.write(JSON.stringify(result, (_k, v) => jsonSafe(v)));
    process.exit(0);
  } catch (err) {
    process.stderr.write(String(err?.stack || err?.message || err));
    process.exit(1);
  }
}
