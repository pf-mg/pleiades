/**
 * analysisEngine — motor de análise de dados por projeto (F4), no processo main do Electron.
 *
 * Faz as operações read-write sobre o DuckDB do projeto (registrar/atualizar/remover views
 * sobre arquivos do workspace). As CONSULTAS do modelo NÃO passam por aqui: rodam num
 * subprocess read-only lançado pelo shim (resources/data-tools/*.mjs) — este módulo só
 * prepara as views e colhe metadados de esquema.
 *
 * A conexão read-write é aberta e FECHADA a cada operação (não segura lock de escrita),
 * para não conflitar com os subprocessos read-only (DuckDB: um escritor / N leitores).
 */
import { existsSync, mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { DataFileSchema, DataFileTable, DataSource } from '@pleiades/contracts';
import { DuckDBInstance } from '@duckdb/node-api';
import { resolveRoot } from '@pleiades/project-store/fs-workspace';

/**
 * Pasta dos scripts de ferramenta de dados. Em produção são copiados via extraResources
 * (electron-builder) para `Resources/data-tools`; em dev ficam em apps/desktop/resources.
 * Mesmo padrão de embeddedPiCliPath() no piRuntime.
 */
export function dataToolsDir(): string {
  const here = path.dirname(fileURLToPath(import.meta.url)); // out/main em prod, src/main via alias em dev
  const candidates = [
    process.resourcesPath ? path.join(process.resourcesPath, 'data-tools') : null,
    path.join(here, '..', '..', 'resources', 'data-tools'), // apps/desktop/resources
    path.join(here, '..', 'resources', 'data-tools'),
  ];
  return candidates.find((p): p is string => !!p && existsSync(p)) ?? candidates[1]!;
}

const FORMAT_BY_EXT: Record<string, DataSource['format']> = {
  '.csv': 'csv',
  '.tsv': 'csv',
  '.txt': 'csv',
  '.parquet': 'parquet',
  '.pq': 'parquet',
  '.xlsx': 'xlsx',
  '.xls': 'xlsx',
  '.sqlite': 'sqlite',
  '.db': 'sqlite',
  '.duckdb': 'sqlite',
};

export function analysisDir(): string {
  const dir = path.join(homedir(), '.pleiades', 'analysis');
  mkdirSync(dir, { recursive: true });
  return dir;
}

export function analysisDbPath(projectId: string): string {
  const safe = projectId.replace(/[^A-Za-z0-9_-]/g, '_');
  return path.join(analysisDir(), `${safe}.duckdb`);
}

/** Diretório absoluto do módulo @duckdb/node-api — passado ao subprocess via env. */
export function duckdbModuleDir(): string {
  // require.resolve segue o hoisting do monorepo em dev e o app.asar.unpacked em produção.
  // entry = .../@duckdb/node-api/lib/index.js → raiz do pacote é dois níveis acima.
  const entry = require.resolve('@duckdb/node-api');
  return path.dirname(path.dirname(entry));
}

function detectFormat(relativePath: string): DataSource['format'] {
  const ext = path.extname(relativePath).toLowerCase();
  const fmt = FORMAT_BY_EXT[ext];
  if (!fmt) {
    throw new Error(`Formato não suportado (${ext || 'sem extensão'}). Use CSV, Parquet, XLSX ou SQLite.`);
  }
  return fmt;
}

function sanitizeViewName(relativePath: string, existing: Set<string>): string {
  const base = path.basename(relativePath, path.extname(relativePath));
  let name = base.toLowerCase().replace(/[^a-z0-9_]/g, '_').replace(/^_+|_+$/g, '') || 'fonte';
  if (/^[0-9]/.test(name)) name = `t_${name}`;
  let candidate = name;
  let i = 2;
  while (existing.has(candidate)) candidate = `${name}_${i++}`;
  return candidate;
}

/** Resolve e valida que o arquivo está dentro do workspace (mesma regra das menções @). */
function resolveInsideWorkspace(rootPath: string, relativePath: string): string {
  const base = resolveRoot(rootPath);
  const abs = path.resolve(base, relativePath);
  if (abs !== base && !abs.startsWith(base + path.sep)) {
    throw new Error('Arquivo fora do workspace do projeto.');
  }
  return abs;
}

function sqlLiteral(value: string): string {
  return value.replace(/'/g, "''");
}

/** Constrói o SELECT que a view expõe, conforme o formato. */
function viewSelect(format: DataSource['format'], absFile: string, csvEncoding?: string): string {
  const lit = sqlLiteral(absFile);
  switch (format) {
    case 'csv':
      return `SELECT * FROM read_csv_auto('${lit}', sample_size=-1${csvEncoding ? `, encoding='${sqlLiteral(csvEncoding)}'` : ''})`;
    case 'parquet':
      return `SELECT * FROM read_parquet('${lit}')`;
    case 'sqlite':
      // SQLite não usa view (múltiplas tabelas por arquivo) — ver registerSqliteSource().
      throw new Error('SQLite é anexado como schema, não como view — chamada inesperada.');
    case 'xlsx':
      // F4 Fase 3 — extensão nativa `excel` do DuckDB (spike confirmou read_xlsx/write_xlsx em
      // 1.5.4, sem dependência de libs Node). Primeira planilha do arquivo; nomes de coluna
      // normalizados (ex. "Nome Completo" → "nome_completo") para funcionar em SQL sem aspas.
      return `SELECT * FROM read_xlsx('${lit}', header=true, normalize_names=true, ignore_errors=true)`;
    default:
      throw new Error(`Formato não suportado: ${format}`);
  }
}

/**
 * Cria/atualiza a view de um arquivo (CSV/Parquet/XLSX) e grava o metadado view → arquivo.
 * CSV: tenta UTF-8 e, se o DuckDB acusar erro de encoding, refaz com Latin-1 (ISO-8859-1) —
 * padrão comum em dados públicos brasileiros (ex.: portais do Governo Federal).
 */
async function createFileView(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
  format: DataSource['format'],
  viewName: string,
  absFile: string,
  relativePath: string,
): Promise<void> {
  const ddl = (csvEncoding?: string): string =>
    `CREATE OR REPLACE VIEW "${viewName.replace(/"/g, '""')}" AS ${viewSelect(format, absFile, csvEncoding)}`;
  try {
    await conn.run(ddl());
  } catch (err) {
    const msg = (err as Error).message;
    if (format === 'csv' && /utf-?8|unicode|encoding/i.test(msg)) {
      await conn.run(ddl('latin-1'));
    } else {
      throw err;
    }
  }
  await recordSourcePath(conn, viewName, relativePath);
}

/** Cláusula ATTACH: SQLite via `sqlite_scanner`; `.duckdb` usa o tipo nativo (sem TYPE). */
function attachClause(ext: string): string {
  return ext === '.duckdb' ? '(READ_ONLY)' : '(TYPE sqlite, READ_ONLY)';
}

/**
 * Garante a extensão `sqlite_scanner` do DuckDB carregada (necessária para `ATTACH ... (TYPE sqlite)`).
 * Mesmo racional de `ensureXlsxExtension`: `INSTALL` baixa uma vez, cache local depois.
 */
async function ensureSqliteExtension(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
): Promise<void> {
  try {
    await conn.run('INSTALL sqlite_scanner;');
    await conn.run('LOAD sqlite_scanner;');
  } catch (err) {
    throw new Error(
      `Não foi possível carregar o suporte a SQLite (extensão "sqlite_scanner" do DuckDB). Isso exige rede na ` +
        `primeira vez que um SQLite é registrado nesta máquina; depois fica em cache local. ` +
        `Detalhe: ${(err as Error).message}`,
    );
  }
}

/**
 * Tabela de metadados view → arquivo de origem. O modelo (e a aba Dados) enxergam views com
 * nomes sanitizados ("vendas-2024.csv" → "vendas_2024"); esta tabela permite que descrever_esquema
 * mostre também o caminho do arquivo, conectando a menção @arquivo à view certa.
 */
async function ensureSourcesTable(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
): Promise<void> {
  await conn.run(
    'CREATE TABLE IF NOT EXISTS __pleiades_sources__ (view_name VARCHAR PRIMARY KEY, relative_path VARCHAR NOT NULL)',
  );
}

async function recordSourcePath(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
  viewName: string,
  relativePath: string,
): Promise<void> {
  await ensureSourcesTable(conn);
  await conn.run(
    `INSERT OR REPLACE INTO __pleiades_sources__ VALUES ('${sqlLiteral(viewName)}', '${sqlLiteral(relativePath)}')`,
  );
}

/**
 * Tabela de metadados que lembra quais arquivos SQLite anexar a cada conexão nova — o `ATTACH`
 * não é persistido pelo DuckDB entre reconexões (cada subprocess read-only reabre o arquivo
 * `.duckdb` do zero), então `_lib.mjs` lê esta tabela e reanexa a cada consulta.
 */
async function ensureAttachmentsTable(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
): Promise<void> {
  await conn.run(
    'CREATE TABLE IF NOT EXISTS __pleiades_sqlite_sources__ (schema_name VARCHAR PRIMARY KEY, file_path VARCHAR NOT NULL, attach_clause VARCHAR NOT NULL)',
  );
}

async function attachSqlite(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
  schemaName: string,
  absFile: string,
  ext: string,
): Promise<void> {
  await conn.run(
    `ATTACH '${sqlLiteral(absFile)}' AS "${schemaName.replace(/"/g, '""')}" ${attachClause(ext)}`,
  );
}

async function detachSqlite(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
  schemaName: string,
): Promise<void> {
  try {
    await conn.run(`DETACH "${schemaName.replace(/"/g, '""')}"`);
  } catch {
    /* best-effort */
  }
}

/** Soma as linhas de todas as tabelas do schema anexado (metadado de `DataSource.row_count`). */
async function countSqliteRows(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
  schemaName: string,
): Promise<number | null> {
  try {
    const reader = await conn.runAndReadAll(
      `SELECT table_name FROM information_schema.tables WHERE table_catalog = '${sqlLiteral(schemaName)}'`,
    );
    const tables = reader.getRowsJS().map((r) => String(r[0]));
    let total = 0;
    for (const t of tables) {
      const cReader = await conn.runAndReadAll(
        `SELECT count(*) FROM "${schemaName.replace(/"/g, '""')}"."${t.replace(/"/g, '""')}"`,
      );
      const v = cReader.getRowsJS()[0]?.[0];
      total += typeof v === 'bigint' ? Number(v) : Number(v);
    }
    return total;
  } catch {
    return null;
  }
}

/**
 * Garante a extensão `excel` do DuckDB carregada na conexão (necessária para `read_xlsx`).
 * `INSTALL` baixa o binário uma única vez (fica em cache local, `~/.duckdb/extensions`); leituras
 * seguintes — inclusive dos subprocessos read-only do F4 — reusam o cache sem rede. Se a máquina
 * estiver offline na primeira vez, falha com uma mensagem acionável em vez do erro cru do DuckDB.
 */
async function ensureXlsxExtension(
  conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>,
): Promise<void> {
  try {
    await conn.run('INSTALL excel;');
    await conn.run('LOAD excel;');
  } catch (err) {
    throw new Error(
      `Não foi possível carregar o suporte a XLSX (extensão "excel" do DuckDB). Isso exige rede na ` +
        `primeira vez que um XLSX é registrado nesta máquina; depois fica em cache local. ` +
        `Alternativa: converta a planilha para CSV. Detalhe: ${(err as Error).message}`,
    );
  }
}

async function withWriteConnection<T>(projectId: string, fn: (conn: Awaited<ReturnType<Awaited<ReturnType<typeof DuckDBInstance.create>>['connect']>>) => Promise<T>): Promise<T> {
  const instance = await DuckDBInstance.create(analysisDbPath(projectId), { access_mode: 'READ_WRITE' });
  const conn = await instance.connect();
  try {
    return await fn(conn);
  } finally {
    // `closeSync()` sozinho não garante que o WAL foi persistido antes do processo continuar —
    // reproduzido: duas chamadas `withWriteConnection` em sequência (ex.: registrar fonte SQLite
    // e depois contar linhas) perdiam a escrita da primeira sem o CHECKPOINT explícito aqui.
    try {
      await conn.run('CHECKPOINT');
    } catch {
      /* best-effort — conexão pode já estar inválida se fn() lançou */
    }
    // A conexão PRECISA ser fechada antes da instância: `instance.closeSync()` com conexão viva
    // NÃO solta o lock de escrita do arquivo (reproduzido), e o DuckDB é um escritor OU N leitores
    // — o lock preso derruba os subprocessos read-only das ferramentas de análise.
    try {
      conn.closeSync();
    } catch {
      /* best-effort */
    }
    try {
      instance.closeSync?.();
    } catch {
      /* best-effort */
    }
  }
}

async function existingViewNames(projectId: string): Promise<Set<string>> {
  return withWriteConnection(projectId, async (conn) => {
    const reader = await conn.runAndReadAll(
      "SELECT table_name FROM information_schema.tables WHERE table_schema NOT IN ('information_schema','pg_catalog')",
    );
    const names = new Set(reader.getRowsJS().map((r) => String(r[0])));
    try {
      await ensureAttachmentsTable(conn);
      const sReader = await conn.runAndReadAll('SELECT schema_name FROM __pleiades_sqlite_sources__');
      for (const r of sReader.getRowsJS()) names.add(String(r[0]));
    } catch {
      /* best-effort */
    }
    return names;
  });
}

async function countRows(projectId: string, viewName: string): Promise<number | null> {
  try {
    return await withWriteConnection(projectId, async (conn) => {
      const reader = await conn.runAndReadAll(`SELECT count(*) FROM "${viewName.replace(/"/g, '""')}"`);
      const v = reader.getRowsJS()[0]?.[0];
      return typeof v === 'bigint' ? Number(v) : Number(v);
    });
  } catch {
    return null;
  }
}

export interface RegisterInput {
  projectId: string;
  rootPath: string;
  relativePath: string;
  viewName?: string;
  sourceId: string;
}

/**
 * Anexa o arquivo SQLite como schema (todas as tabelas de uma vez, FKs preservadas para JOINs)
 * e grava o metadado em `__pleiades_sqlite_sources__` para os subprocessos read-only reanexarem.
 * Devolve a soma de linhas de todas as tabelas do schema.
 */
async function registerSqliteSource(
  projectId: string,
  schemaName: string,
  absFile: string,
  ext: string,
  relativePath: string,
): Promise<number | null> {
  return withWriteConnection(projectId, async (conn) => {
    await ensureSqliteExtension(conn);
    await ensureAttachmentsTable(conn);
    await attachSqlite(conn, schemaName, absFile, ext);
    try {
      const count = await countSqliteRows(conn, schemaName);
      await conn.run(
        `INSERT OR REPLACE INTO __pleiades_sqlite_sources__ VALUES ('${sqlLiteral(schemaName)}', '${sqlLiteral(absFile)}', '${sqlLiteral(attachClause(ext))}')`,
      );
      await recordSourcePath(conn, schemaName, relativePath);
      return count;
    } finally {
      await detachSqlite(conn, schemaName);
    }
  });
}

/** Cria/atualiza a view (ou schema anexado, para SQLite) e devolve os metadados da fonte. */
export async function registerView(input: RegisterInput): Promise<DataSource> {
  const format = detectFormat(input.relativePath);
  const absFile = resolveInsideWorkspace(input.rootPath, input.relativePath);
  const ext = path.extname(input.relativePath).toLowerCase();
  const name = input.viewName ?? sanitizeViewName(input.relativePath, await existingViewNames(input.projectId));

  const rowCount =
    format === 'sqlite'
      ? await registerSqliteSource(input.projectId, name, absFile, ext, input.relativePath)
      : await (async () => {
          await withWriteConnection(input.projectId, async (conn) => {
            if (format === 'xlsx') await ensureXlsxExtension(conn);
            await createFileView(conn, format, name, absFile, input.relativePath);
          });
          return countRows(input.projectId, name);
        })();

  const now = new Date().toISOString();
  return {
    source_id: input.sourceId,
    project_id: input.projectId,
    relative_path: input.relativePath,
    format,
    view_name: name,
    registered_at: now,
    last_refreshed_at: now,
    row_count: rowCount,
  };
}

/** Recria a view/schema (re-inferindo o esquema) e atualiza row_count/last_refreshed_at. */
export async function refreshView(source: DataSource, rootPath: string): Promise<DataSource> {
  const absFile = resolveInsideWorkspace(rootPath, source.relative_path);
  const ext = path.extname(source.relative_path).toLowerCase();

  const rowCount =
    source.format === 'sqlite'
      ? await registerSqliteSource(source.project_id, source.view_name, absFile, ext, source.relative_path)
      : await (async () => {
          await withWriteConnection(source.project_id, async (conn) => {
            if (source.format === 'xlsx') await ensureXlsxExtension(conn);
            await createFileView(conn, source.format, source.view_name, absFile, source.relative_path);
          });
          return countRows(source.project_id, source.view_name);
        })();

  return {
    ...source,
    last_refreshed_at: new Date().toISOString(),
    row_count: rowCount,
  };
}

export async function dropView(projectId: string, viewName: string, format: DataSource['format']): Promise<void> {
  await withWriteConnection(projectId, async (conn) => {
    if (format === 'sqlite') {
      await ensureAttachmentsTable(conn);
      await conn.run(`DELETE FROM __pleiades_sqlite_sources__ WHERE schema_name = '${sqlLiteral(viewName)}'`);
    } else {
      await conn.run(`DROP VIEW IF EXISTS "${viewName.replace(/"/g, '""')}"`);
    }
    await ensureSourcesTable(conn);
    await conn.run(`DELETE FROM __pleiades_sources__ WHERE view_name = '${sqlLiteral(viewName)}'`);
  });
}

/**
 * Estrutura de um arquivo já registrado como view/schema — colunas, tipos e contagem de linhas
 * por tabela. Alimenta o navegador lazy da aba Dados (a UI chama sob demanda ao expandir).
 */
export async function describeFile(source: DataSource, rootPath: string): Promise<DataFileSchema> {
  const absFile = resolveInsideWorkspace(rootPath, source.relative_path);
  const ext = path.extname(source.relative_path).toLowerCase();
  const qname = source.view_name.replace(/"/g, '""');

  const tables = await withWriteConnection(source.project_id, async (conn) => {
    if (source.format === 'sqlite') {
      await ensureSqliteExtension(conn);
      await attachSqlite(conn, source.view_name, absFile, ext);
      try {
        const tReader = await conn.runAndReadAll(
          `SELECT table_name FROM information_schema.tables WHERE table_catalog = '${sqlLiteral(source.view_name)}' ORDER BY table_name`,
        );
        const names = tReader.getRowsJS().map((r) => String(r[0]));
        const out: DataFileTable[] = [];
        for (const t of names) {
          const cReader = await conn.runAndReadAll(
            `SELECT column_name, data_type FROM information_schema.columns WHERE table_catalog = '${sqlLiteral(source.view_name)}' AND table_name = '${sqlLiteral(t)}' ORDER BY ordinal_position`,
          );
          const columns = cReader.getRowsJS().map((r) => ({ name: String(r[0]), type: String(r[1]) }));
          let rowCount: number | null = null;
          try {
            const rReader = await conn.runAndReadAll(
              `SELECT count(*) FROM "${qname}"."${t.replace(/"/g, '""')}"`,
            );
            rowCount = Number(rReader.getRowsJS()[0]?.[0]);
          } catch {
            /* tabela pode ser ilegível — segue sem contagem */
          }
          out.push({ name: `${source.view_name}.${t}`, row_count: rowCount, columns });
        }
        return out;
      } finally {
        await detachSqlite(conn, source.view_name);
      }
    }
    const cReader = await conn.runAndReadAll(
      `SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '${sqlLiteral(source.view_name)}' AND table_schema NOT IN ('information_schema','pg_catalog') ORDER BY ordinal_position`,
    );
    const columns = cReader.getRowsJS().map((r) => ({ name: String(r[0]), type: String(r[1]) }));
    let rowCount: number | null = null;
    try {
      const rReader = await conn.runAndReadAll(`SELECT count(*) FROM "${qname}"`);
      rowCount = Number(rReader.getRowsJS()[0]?.[0]);
    } catch {
      /* arquivo pode ter sumido/ficado ilegível — devolve colunas sem contagem */
    }
    return [{ name: source.view_name, row_count: rowCount, columns }];
  });

  return {
    relative_path: source.relative_path,
    format: source.format,
    view_name: source.view_name,
    tables,
  };
}
