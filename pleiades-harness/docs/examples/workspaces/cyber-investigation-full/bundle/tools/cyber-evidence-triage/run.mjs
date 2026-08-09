import { closeSync, fstatSync, openSync, readFileSync, readSync, realpathSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { isAbsolute, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export function identify(header) {
  const h = header.toString('hex');
  const table = [
    ['4d5a', 'pe', 'Executável PE/COFF'], ['7f454c46', 'elf', 'Executável ELF'],
    ['feedface', 'mach-o', 'Executável Mach-O'], ['feedfacf', 'mach-o', 'Executável Mach-O 64-bit'],
    ['cafebabe', 'mach-o-fat/class', 'Mach-O universal ou Java class'], ['25504446', 'pdf', 'Documento PDF'],
    ['504b0304', 'zip', 'Contêiner ZIP/Office/JAR/APK'], ['d0cf11e0a1b11ae1', 'ole', 'Documento OLE/Compound File'],
    ['89504e470d0a1a0a', 'png', 'Imagem PNG'], ['ffd8ff', 'jpeg', 'Imagem JPEG'],
    ['1f8b08', 'gzip', 'Arquivo GZIP'], ['0a0d0d0a', 'pcapng', 'Captura PCAP-NG'],
    ['d4c3b2a1', 'pcap', 'Captura PCAP'], ['a1b2c3d4', 'pcap', 'Captura PCAP'],
  ];
  const found = table.find(([magic]) => h.startsWith(magic));
  return found ? { type: found[1], description: found[2] } : { type: 'unknown', description: 'Assinatura não reconhecida' };
}

function targetInside(root, value) {
  if (!value || isAbsolute(value)) throw new Error('Informe um arquivo relativo ao workspace.');
  const realRoot = realpathSync(root);
  const target = realpathSync(resolve(realRoot, value));
  const rel = relative(realRoot, target);
  if (!rel || rel.startsWith('..') || isAbsolute(rel)) throw new Error('Caminho fora do workspace bloqueado.');
  return { target, rel };
}

export function analyze(payload) {
  const args = payload.arguments ?? {};
  const { target, rel } = targetInside(payload.workspace_root, args.arquivo);
  const maxStrings = Math.max(1, Math.min(1000, Number(args.max_strings ?? 200)));
  const fd = openSync(target, 'r');
  const stat = fstatSync(fd);
  if (!stat.isFile()) { closeSync(fd); throw new Error('O alvo não é um arquivo regular.'); }
  const hashes = { md5: createHash('md5'), sha1: createHash('sha1'), sha256: createHash('sha256') };
  const counts = new Float64Array(256);
  const strings = [];
  let ascii = '';
  let utf16 = '';
  let header = Buffer.alloc(0);
  let total = 0;
  const buffer = Buffer.alloc(1024 * 1024);
  try {
    for (;;) {
      const n = readSync(fd, buffer, 0, buffer.length, null);
      if (!n) break;
      const chunk = buffer.subarray(0, n);
      if (header.length < 32) header = Buffer.concat([header, chunk.subarray(0, 32 - header.length)]);
      total += n;
      Object.values(hashes).forEach((hash) => hash.update(chunk));
      for (let i = 0; i < chunk.length; i += 1) {
        const byte = chunk[i]; counts[byte] += 1;
        if (byte >= 32 && byte <= 126) ascii += String.fromCharCode(byte);
        else { if (ascii.length >= 6 && strings.length < maxStrings) strings.push({ encoding: 'ascii', value: ascii.slice(0, 4096) }); ascii = ''; }
        if (i + 1 < chunk.length && chunk[i + 1] === 0 && byte >= 32 && byte <= 126) { utf16 += String.fromCharCode(byte); i += 1; }
        else { if (utf16.length >= 6 && strings.length < maxStrings) strings.push({ encoding: 'utf16le', value: utf16.slice(0, 4096) }); utf16 = ''; }
      }
    }
  } finally { closeSync(fd); }
  if (ascii.length >= 6 && strings.length < maxStrings) strings.push({ encoding: 'ascii', value: ascii.slice(0, 4096) });
  let entropy = 0;
  for (const count of counts) if (count) { const p = count / total; entropy -= p * Math.log2(p); }
  const analysis = {
    file: rel, size_bytes: stat.size, magic: identify(header),
    hashes: Object.fromEntries(Object.entries(hashes).map(([name, hash]) => [name, hash.digest('hex')])),
    entropy_bits_per_byte: Number(entropy.toFixed(4)), strings, strings_truncated: strings.length >= maxStrings,
  };
  return {
    model_text: `Triagem read-only de ${rel}. SHA-256: ${analysis.hashes.sha256}. ${analysis.magic.description}; ${stat.size} bytes; entropia ${analysis.entropy_bits_per_byte}; ${strings.length} string(s) amostrada(s). Ausência de achados não prova benignidade.`,
    artifact: analysis,
  };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { process.stdout.write(JSON.stringify(analyze(JSON.parse(readFileSync(0, 'utf8'))))); }
  catch (error) { process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`); process.exit(1); }
}
