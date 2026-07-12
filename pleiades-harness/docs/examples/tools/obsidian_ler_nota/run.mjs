/**
 * obsidian_ler_nota — spike F12 Fase 0 (adaptador genérico sobre o protocolo stdin JSON
 * da F7; ver feature-f12-importacao-de-clis.md §14).
 *
 * A CLI do Obsidian usa argumentos `chave=valor` e conversa com o APLICATIVO em execução
 * (app bridge): binário presente não basta — o app precisa estar aberto. O vault vem da
 * configuração da ferramenta (injetado pelo harness); o modelo nunca escolhe outro vault.
 * Somente leitura: nenhum comando de escrita é exposto por este pacote.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, readSync } from 'node:fs';

const MAX_STDOUT = 2 * 1024 * 1024;
const CLI_TIMEOUT_MS = 25_000;
const MAX_CONTENT_CHARS = 60_000;

/* ── infraestrutura comum do adaptador (duplicada nos pacotes obsidian_*) ── */

function readStdin() {
  const chunks = [];
  const fd = 0;
  const buf = Buffer.alloc(65536);
  for (;;) {
    let n;
    try {
      n = readSync(fd, buf, 0, buf.length, null);
    } catch (err) {
      if (err.code === 'EAGAIN') continue;
      break;
    }
    if (n <= 0) break;
    chunks.push(Buffer.from(buf.subarray(0, n)));
  }
  return Buffer.concat(chunks).toString('utf8');
}

function fail(message) {
  process.stderr.write(`${message}\n`);
  process.exit(1);
}

function resolveBinary(config) {
  const candidates = [];
  if (typeof config?.binario === 'string' && config.binario.trim()) candidates.push(config.binario.trim());
  candidates.push('obsidian');
  if (process.platform === 'darwin') candidates.push('/Applications/Obsidian.app/Contents/MacOS/Obsidian');
  for (const bin of candidates) {
    if (bin.includes('/') || bin.includes('\\')) {
      if (existsSync(bin)) return bin;
      continue;
    }
    const probe = spawnSync(bin, ['help'], { shell: false, timeout: 8000, encoding: 'utf8' });
    if (!probe.error) return bin;
  }
  fail(
    'CLI do Obsidian não encontrada. Instale o Obsidian (obsidian.md), habilite a CLI nas ' +
      'configurações do app ou informe o caminho do executável no campo "binario" da ferramenta.',
  );
}

/** Remove o boilerplate que a CLI mistura à saída (log do asar + aviso de instalador). */
function cleanOutput(text) {
  return (text ?? '')
    .split(/\r?\n/)
    .filter((line) => !/Loading updated app package|installer is out of date/i.test(line))
    .join('\n')
    .trim();
}

function runObsidian(binary, args) {
  const res = spawnSync(binary, args, {
    shell: false,
    timeout: CLI_TIMEOUT_MS,
    maxBuffer: MAX_STDOUT,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  if (res.error) {
    if (res.error.code === 'ETIMEDOUT') {
      fail(`A CLI do Obsidian não respondeu em ${Math.round(CLI_TIMEOUT_MS / 1000)}s. Verifique se o aplicativo Obsidian está aberto e responsivo.`);
    }
    fail(`Não foi possível executar a CLI do Obsidian: ${res.error.message}`);
  }
  const stdout = cleanOutput(res.stdout);
  const stderr = cleanOutput(res.stderr);
  if (res.status !== 0) {
    fail(`A CLI do Obsidian falhou (exit ${res.status}): ${stderr || stdout || 'sem detalhes'}`);
  }
  return stdout;
}

/** Saída vazia da ponte CLI↔app: o diagnóstico mais comum e mais confuso — erro acionável. */
function failEmptyBridge(vault) {
  fail(
    `A CLI do Obsidian respondeu vazio para o vault "${vault}". Verifique: ` +
      '(1) o aplicativo Obsidian está aberto, com esse vault carregado; ' +
      '(2) o nome do vault na configuração da ferramenta está exato (comando "vaults" lista os conhecidos); ' +
      '(3) o instalador do Obsidian está atualizado — instaladores antigos têm suporte incompleto à CLI ' +
      '(baixe em obsidian.md/download e reinstale o app; o conteúdo do vault não é afetado).',
  );
}

/* ── comando: read ── */

function main() {
  let input;
  try {
    input = JSON.parse(readStdin());
  } catch {
    fail('Entrada inválida: o harness deve enviar JSON via stdin.');
  }
  const args = input.arguments ?? {};
  const config = input.config ?? {};

  const vault = typeof config.vault === 'string' ? config.vault.trim() : '';
  if (!vault) fail('Configure o nome do vault na ferramenta (aba Ferramentas → Configurar).');
  const nota = typeof args.nota === 'string' ? args.nota.trim() : '';
  const caminho = typeof args.caminho === 'string' ? args.caminho.trim() : '';
  if (!nota && !caminho) fail('Informe o nome da nota ("nota") ou o caminho exato ("caminho").');
  if (caminho && (caminho.includes('..') || caminho.startsWith('/'))) {
    fail('O caminho deve ser relativo ao vault, sem ".." nem barra inicial.');
  }

  const binary = resolveBinary(config);
  const argv = ['read', caminho ? `path=${caminho}` : `file=${nota}`, `vault=${vault}`];
  const stdout = runObsidian(binary, argv);
  if (!stdout) failEmptyBridge(vault);

  const truncated = stdout.length > MAX_CONTENT_CHARS;
  const content = truncated ? stdout.slice(0, MAX_CONTENT_CHARS) : stdout;
  const label = caminho || nota;
  const model_text =
    `Conteúdo de "${label}" (vault "${vault}")` +
    (truncated ? ` — truncado em ${MAX_CONTENT_CHARS.toLocaleString('pt-BR')} caracteres:` : ':') +
    `\n\n${content}`;

  process.stdout.write(JSON.stringify({ model_text }));
}

main();
