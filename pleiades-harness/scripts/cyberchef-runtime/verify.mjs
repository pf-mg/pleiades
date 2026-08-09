#!/usr/bin/env node
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export async function verifyRuntime(entryPath) {
  const entry = resolve(entryPath);
  if (!existsSync(entry)) throw new Error(`Entry oficial não encontrado: ${entry}`);
  // Não use query de cache-busting: NodeRecipe importa index.mjs circularmente sem query;
  // duas URLs distintas criariam duas instâncias do módulo e disparariam TDZ em apiUtils.
  const chef = await import(pathToFileURL(entry).href);
  if (typeof chef.bake !== 'function' || typeof chef.help !== 'function' || !Array.isArray(chef.operations)) {
    throw new Error('Runtime não expõe bake(), help() e operations[].');
  }
  if (chef.operations.length < 500) {
    throw new Error(`Catálogo oficial incompleto: ${chef.operations.length} operações.`);
  }
  const dish = await chef.bake('UExFSUFERVM=', [{ op: 'From Base64', args: [] }]);
  if (dish.toString() !== 'PLEIADES') throw new Error(`Smoke test Base64 divergiu: ${dish.toString()}`);
  const names = new Set(chef.operations.map((operation) => operation.opName));
  for (const required of ['AESDecrypt', 'FromBase64', 'Gunzip', 'XOR']) {
    if (!names.has(required)) throw new Error(`Operação oficial obrigatória ausente: ${required}`);
  }
  return {
    cyberchef_version: '11.3.0',
    operation_count: chef.operations.length,
    smoke_output: dish.toString(),
  };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const entry = process.argv[2];
    if (!entry) throw new Error('Uso: node verify.mjs <caminho/src/node/index.mjs>');
    process.stdout.write(`${JSON.stringify(await verifyRuntime(entry), null, 2)}\n`);
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exitCode = 1;
  }
}
