/**
 * Ponte entre o fluxo npm do monorepo e o MkDocs, que é Python.
 *
 * Existe para que ninguém precise saber que a documentação usa outro runtime:
 * `npm run docs:serve` provisiona o venv na primeira vez e funciona igual aos
 * demais comandos. O venv fica em .venv-docs/ (gitignorado) e as versões vêm
 * fixadas de requirements-docs.txt.
 */
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const venv = join(root, '.venv-docs');
const mkdocs = join(venv, 'bin', process.platform === 'win32' ? 'mkdocs.exe' : 'mkdocs');
const config = join(root, 'mkdocs.yml');

function run(cmd, args) {
  const r = spawnSync(cmd, args, { cwd: root, stdio: 'inherit' });
  if (r.error) {
    console.error(`docs: falha ao executar ${cmd} — ${r.error.message}`);
    process.exit(1);
  }
  return r.status ?? 1;
}

if (!existsSync(mkdocs)) {
  console.log('docs: provisionando .venv-docs/ (só na primeira vez)…');
  const py = process.platform === 'win32' ? 'python' : 'python3';
  if (run(py, ['-m', 'venv', '.venv-docs']) !== 0) {
    console.error('docs: não foi possível criar o venv. É preciso Python 3 no PATH.');
    process.exit(1);
  }
  const pip = join(venv, 'bin', process.platform === 'win32' ? 'pip.exe' : 'pip');
  if (run(pip, ['install', '-q', '-r', 'requirements-docs.txt']) !== 0) {
    console.error('docs: falha ao instalar as dependências de requirements-docs.txt.');
    process.exit(1);
  }
}

const mode = process.argv[2] ?? 'serve';

// --strict no build: falha em link interno quebrado e em página fora do nav. É a
// mesma checagem estrutural que validar_wiki_okf faz na fonte, aplicada na saída.
const args =
  mode === 'build'
    ? ['build', '-f', config, '--strict']
    : ['serve', '-f', config, '--dev-addr', '127.0.0.1:8123'];

process.exit(run(mkdocs, args));
