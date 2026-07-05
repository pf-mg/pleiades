import { describe, expect, it } from 'vitest';
import { assertReadOnlySql } from './sql-guard.mjs';

describe('assertReadOnlySql', () => {
  const ok = ['SELECT * FROM t', 'select a, b from t where x > 1', 'WITH c AS (SELECT 1) SELECT * FROM c', 'DESCRIBE t', 'SHOW TABLES', 'EXPLAIN SELECT 1'];
  for (const sql of ok) {
    it(`aceita: ${sql}`, () => expect(() => assertReadOnlySql(sql)).not.toThrow());
  }

  const bad = ['UPDATE t SET x=1', 'DELETE FROM t', 'DROP TABLE t', 'INSERT INTO t VALUES (1)', 'ATTACH \'x.db\'', 'COPY t TO \'x.csv\'', 'INSTALL spatial', 'LOAD spatial', 'CREATE TABLE t (a int)', 'PRAGMA database_list'];
  for (const sql of bad) {
    it(`rejeita: ${sql}`, () => expect(() => assertReadOnlySql(sql)).toThrow());
  }

  it('rejeita statement mutador escondido após um SELECT', () => {
    expect(() => assertReadOnlySql('SELECT 1; DELETE FROM t')).toThrow();
  });

  it('não é enganado por palavra-chave dentro de string literal', () => {
    expect(() => assertReadOnlySql("SELECT 'DROP TABLE' AS aviso")).not.toThrow();
  });

  it('rejeita SQL vazio', () => {
    expect(() => assertReadOnlySql('   ')).toThrow(/vazio/);
  });
});
