// Guarda de somente-leitura para o SQL gerado pelo modelo (F4 §3.2 / §5).
// Fonte única: importada pelo _lib.mjs (subprocess) e pelos testes vitest. Sem dependências
// nativas, para ser testável isoladamente. Defesa em profundidade — a conexão DuckDB do
// executar_sql também é aberta em modo READ_ONLY.

const ALLOWED_FIRST_KEYWORDS = new Set(['SELECT', 'WITH', 'DESCRIBE', 'SHOW', 'EXPLAIN', 'TABLE', 'FROM', 'PIVOT']);
const FORBIDDEN_KEYWORDS = /\b(ATTACH|DETACH|COPY|INSTALL|LOAD|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|REPLACE|GRANT|REVOKE|PRAGMA|SET|CALL|EXPORT|IMPORT|VACUUM|CHECKPOINT)\b/i;

/** Remove comentários (`--` linha e `/* *\/` bloco) e literais de string, preservando estrutura. */
function stripCommentsAndStrings(sql) {
  return sql
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/--[^\n]*/g, ' ')
    .replace(/'(?:[^']|'')*'/g, "''")
    .replace(/"(?:[^"]|"")*"/g, '""');
}

/**
 * Lança se o SQL não for uma consulta somente-leitura. Aceita apenas statements cujo
 * primeiro keyword ∈ {SELECT, WITH, DESCRIBE, SHOW, EXPLAIN, ...} e rejeita qualquer
 * keyword mutador em qualquer posição.
 */
export function assertReadOnlySql(sql) {
  if (typeof sql !== 'string' || !sql.trim()) {
    throw new Error('SQL vazio.');
  }
  const cleaned = stripCommentsAndStrings(sql);

  if (FORBIDDEN_KEYWORDS.test(cleaned)) {
    const match = cleaned.match(FORBIDDEN_KEYWORDS);
    throw new Error(
      `Consulta bloqueada: apenas leitura é permitida (encontrado "${match[0].toUpperCase()}"). Reformule como SELECT.`,
    );
  }

  const statements = cleaned.split(';').map((s) => s.trim()).filter(Boolean);
  if (statements.length === 0) {
    throw new Error('SQL vazio.');
  }
  for (const stmt of statements) {
    const first = stmt.split(/\s+/)[0]?.toUpperCase() ?? '';
    if (!ALLOWED_FIRST_KEYWORDS.has(first)) {
      throw new Error(
        `Consulta bloqueada: statement iniciado por "${first}" não é somente-leitura. Use SELECT/WITH/DESCRIBE/SHOW/EXPLAIN.`,
      );
    }
  }
}
