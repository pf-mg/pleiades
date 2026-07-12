/**
 * obsidian_links_pendentes — spike F12 Fase 0 (adaptador genérico sobre o protocolo stdin
 * JSON da F7; ver feature-f12-importacao-de-clis.md §14).
 *
 * A CLI do Obsidian usa argumentos `chave=valor` e conversa com o APLICATIVO em execução
 * (app bridge): binário presente não basta — o app precisa estar aberto. O vault vem da
 * configuração da ferramenta (injetado pelo harness); o modelo nunca escolhe outro vault.
 * Somente leitura: nenhum comando de escrita é exposto por este pacote.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, readSync } from 'node:fs';

const MAX_STDOUT = 2 * 1024 * 1024;
const CLI_TIMEOUT_MS = 40_000;
const MAX_ROWS = 500;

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

/* ── comando: unresolved ── */

function main() {
  let input;
  try {
    input = JSON.parse(readStdin());
  } catch {
    fail('Entrada inválida: o harness deve enviar JSON via stdin.');
  }
  const config = input.config ?? {};

  const vault = typeof config.vault === 'string' ? config.vault.trim() : '';
  if (!vault) fail('Configure o nome do vault na ferramenta (aba Ferramentas → Configurar).');

  const binary = resolveBinary(config);
  const argv = ['unresolved', 'verbose', `vault=${vault}`, 'format=json'];
  const stdout = runObsidian(binary, argv);
  // "unresolved" pode legitimamente não ter itens, mas a ponte quebrada também responde
  // vazio; distingue-se pelo formato: JSON válido (mesmo vazio) = ponte ok.
  if (!stdout) failEmptyBridge(vault);

  let parsed;
  try {
    parsed = JSON.parse(stdout);
  } catch {
    fail(`A CLI declarou JSON mas produziu outra coisa: ${stdout.slice(0, 300)}`);
  }

  const items = Array.isArray(parsed)
    ? parsed
    : parsed && typeof parsed === 'object'
      ? Object.entries(parsed).map(([link, origem]) => ({ link, origem }))
      : [];
  const objects = items.map((item) => (item && typeof item === 'object' ? item : { link: String(item) }));
  const truncated = objects.length > MAX_ROWS;
  const kept = truncated ? objects.slice(0, MAX_ROWS) : objects;
  const columnNames = kept.length > 0 ? Object.keys(kept[0]) : ['link'];
  const rows = kept.map((o) => columnNames.map((c) => (typeof o[c] === 'object' ? JSON.stringify(o[c]) : (o[c] ?? null))));
  const commandLabel = `obsidian ${argv.join(' ')}`;

  const preview = kept
    .slice(0, 15)
    .map((o) => `- ${String(o.link ?? Object.values(o)[0] ?? '')}`)
    .join('\n');
  const model_text =
    objects.length === 0
      ? `O vault "${vault}" não tem links pendentes.`
      : `${objects.length} link(s) pendente(s) no vault "${vault}"` +
        (objects.length > 15 ? ' (primeiros 15 abaixo; tabela completa na conversa):' : ':') +
        `\n${preview}`;

  const artifact =
    kept.length === 0
      ? null
      : {
          kind: 'data_table',
          artifact_id: `art_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`,
          columns: columnNames.map((name) => ({ name, type: 'text' })),
          rows,
          total_rows: kept.length,
          truncated,
          sql: commandLabel,
          source_ids: [],
        };

  process.stdout.write(JSON.stringify({ model_text, ...(artifact ? { artifact } : {}) }));
}

main();
