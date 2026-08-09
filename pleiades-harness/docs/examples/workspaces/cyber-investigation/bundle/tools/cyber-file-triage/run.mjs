/** Triagem local read-only de arquivos, sem bibliotecas externas. */
import {
  closeSync,
  fstatSync,
  openSync,
  readSync,
  realpathSync,
} from 'node:fs';
import { createHash } from 'node:crypto';
import { isAbsolute, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const CHUNK_SIZE = 1024 * 1024;

export function identifyMagic(header) {
  const hex = header.toString('hex');
  if (hex.startsWith('4d5a')) return { type: 'pe', description: 'Executável PE/COFF (MZ)' };
  if (hex.startsWith('7f454c46')) return { type: 'elf', description: 'Executável ELF' };
  if (hex.startsWith('25504446')) return { type: 'pdf', description: 'Documento PDF' };
  if (hex.startsWith('504b0304') || hex.startsWith('504b0506') || hex.startsWith('504b0708')) return { type: 'zip', description: 'Contêiner ZIP' };
  if (hex.startsWith('89504e470d0a1a0a')) return { type: 'png', description: 'Imagem PNG' };
  if (hex.startsWith('ffd8ff')) return { type: 'jpeg', description: 'Imagem JPEG' };
  if (hex.startsWith('1f8b08')) return { type: 'gzip', description: 'Arquivo GZIP' };
  if (['d4c3b2a1', 'a1b2c3d4', '4d3cb2a1', 'a1b23c4d'].some((magic) => hex.startsWith(magic))) return { type: 'pcap', description: 'Captura PCAP' };
  if (hex.startsWith('0a0d0d0a')) return { type: 'pcapng', description: 'Captura PCAP-NG' };
  return { type: 'unknown', description: 'Formato não reconhecido pela tabela curta de assinaturas' };
}

export function shannonEntropy(counts, total) {
  if (!total) return 0;
  let entropy = 0;
  for (const count of counts) {
    if (!count) continue;
    const probability = count / total;
    entropy -= probability * Math.log2(probability);
  }
  return entropy;
}

function resolveEvidence(workspaceRoot, relativePath) {
  if (!workspaceRoot) throw new Error('O harness não informou workspace_root.');
  if (!relativePath || isAbsolute(relativePath)) throw new Error('Informe um caminho relativo dentro do workspace.');
  const root = realpathSync(workspaceRoot);
  const target = realpathSync(resolve(root, relativePath));
  const rel = relative(root, target);
  if (rel === '' || rel.startsWith('..') || isAbsolute(rel)) throw new Error('Caminho fora do workspace bloqueado.');
  return { root, target, relativePath: rel };
}

export function analyzeFile(workspaceRoot, relativePath, options = {}) {
  const minLength = Math.max(4, Math.min(64, Number(options.min_string_length ?? 6)));
  const maxStrings = Math.max(1, Math.min(500, Number(options.max_strings ?? 100)));
  const resolved = resolveEvidence(workspaceRoot, relativePath);
  const fd = openSync(resolved.target, 'r');
  const stat = fstatSync(fd);
  if (!stat.isFile()) {
    closeSync(fd);
    throw new Error('O caminho indicado não é um arquivo regular.');
  }

  const hashes = {
    md5: createHash('md5'),
    sha1: createHash('sha1'),
    sha256: createHash('sha256'),
  };
  const counts = new Float64Array(256);
  const strings = [];
  let current = '';
  let total = 0;
  let header = Buffer.alloc(0);
  const buffer = Buffer.alloc(CHUNK_SIZE);

  try {
    for (;;) {
      const size = readSync(fd, buffer, 0, buffer.length, null);
      if (size <= 0) break;
      const chunk = buffer.subarray(0, size);
      if (header.length < 16) header = Buffer.concat([header, chunk.subarray(0, 16 - header.length)]);
      total += size;
      for (const hash of Object.values(hashes)) hash.update(chunk);
      for (const byte of chunk) {
        counts[byte] += 1;
        if (byte >= 32 && byte <= 126) {
          if (current.length < 4096) current += String.fromCharCode(byte);
        } else {
          if (current.length >= minLength && strings.length < maxStrings) strings.push(current);
          current = '';
        }
      }
    }
    if (current.length >= minLength && strings.length < maxStrings) strings.push(current);
  } finally {
    closeSync(fd);
  }

  return {
    arquivo: resolved.relativePath,
    size_bytes: stat.size,
    magic: identifyMagic(header),
    hashes: Object.fromEntries(Object.entries(hashes).map(([name, hash]) => [name, hash.digest('hex')])),
    entropy_bits_per_byte: Number(shannonEntropy(counts, total).toFixed(4)),
    strings,
    strings_truncated: strings.length >= maxStrings,
  };
}

export function execute(payload) {
  const args = payload?.arguments ?? {};
  const analysis = analyzeFile(payload?.workspace_root, args.arquivo, args);
  const model_text = [
    `Triagem local read-only de ${analysis.arquivo}.`,
    `Tamanho: ${analysis.size_bytes} bytes.`,
    `Formato indicado: ${analysis.magic.description}.`,
    `SHA-256: ${analysis.hashes.sha256}.`,
    `Entropia: ${analysis.entropy_bits_per_byte} bits/byte.`,
    `Strings ASCII amostradas: ${analysis.strings.length}${analysis.strings_truncated ? ' (limite atingido)' : ''}.`,
    'A ausência de detecções nesta triagem não demonstra que o arquivo seja benigno.',
  ].join('\n');
  return { model_text, analysis };
}

function readStdin() {
  const chunks = [];
  const buffer = Buffer.alloc(65_536);
  for (;;) {
    let size;
    try {
      size = readSync(0, buffer, 0, buffer.length, null);
    } catch (error) {
      if (error.code === 'EAGAIN') continue;
      break;
    }
    if (size <= 0) break;
    chunks.push(Buffer.from(buffer.subarray(0, size)));
  }
  return Buffer.concat(chunks).toString('utf8');
}

function main() {
  try {
    const payload = JSON.parse(readStdin());
    process.stdout.write(JSON.stringify(execute(payload)));
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
