import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, isAbsolute, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const MAX_OUTPUT = 10 * 1024 * 1024;

function inside(root, value) {
  if (!value || isAbsolute(value)) throw new Error('Informe um caminho relativo ao workspace.');
  const target = resolve(root, value);
  const rel = relative(resolve(root), target);
  if (!rel || rel.startsWith('..') || isAbsolute(rel)) throw new Error(`Caminho fora do workspace bloqueado: ${value}`);
  if (!existsSync(target)) throw new Error(`Caminho não encontrado: ${value}`);
  return target;
}

export async function execute(payload) {
  const root = payload.workspace_root;
  const args = payload.arguments ?? {};
  const target = inside(root, args.alvo);
  const rules = args.regras ? inside(root, args.regras) : resolve(here, 'rules', 'starter.yar');
  const binary = process.env.YARA_X_BIN;
  if (!binary || !existsSync(binary)) throw new Error('YARA-X gerenciado não está disponível; reimporte o pack.');
  const argv = ['scan', '--output-format=json', '--print-meta', '--print-tags'];
  if (args.mostrar_strings) argv.push('--print-strings=120');
  argv.push(rules, target);

  const { code, stdout, stderr } = await new Promise((done, reject) => {
    const child = spawn(binary, argv, { cwd: root, env: { PATH: '', HOME: process.env.HOME ?? '', LANG: process.env.LANG ?? '' } });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk;
      if (stdout.length > MAX_OUTPUT) child.kill('SIGKILL');
    });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('error', reject);
    child.on('close', (code) => done({ code, stdout, stderr }));
  });
  if (stdout.length > MAX_OUTPUT) throw new Error('Saída do YARA-X excedeu 10 MB; restrinja o alvo/regras.');
  if (code !== 0) throw new Error(`YARA-X falhou (exit ${code}): ${stderr.slice(-2000) || 'sem stderr'}`);
  const result = stdout.trim() ? JSON.parse(stdout) : {};
  const text = JSON.stringify(result);
  const matchCount = (text.match(/"rule"/g) ?? []).length;
  return {
    model_text: `YARA-X concluiu a varredura de ${args.alvo}: ${matchCount} match(es) serializado(s). Regras: ${args.regras || 'starter.yar do pacote'}. Detecção é indício; ausência de match não prova benignidade.`,
    artifact: { tool: 'YARA-X', target: args.alvo, rules: args.regras || 'starter.yar', result },
  };
}

function readStdin() {
  return readFileSync(0, 'utf8');
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  execute(JSON.parse(readStdin())).then(
    (result) => process.stdout.write(JSON.stringify(result)),
    (error) => { process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`); process.exit(1); },
  );
}
