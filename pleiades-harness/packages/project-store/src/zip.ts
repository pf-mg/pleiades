/**
 * Zip mínimo sobre `node:zlib` — sem dependência de terceiros.
 *
 * Motivação (F9 fase 4): o bundle precisa virar um arquivo único para caber em
 * e-mail/Slack/drive corporativo, mas o caminho de instalação de pacotes governados é
 * justamente onde menos se quer código de terceiros. O formato ZIP que precisamos é
 * pequeno: arquivos deflacionados (método 8), sem cifra, sem zip64, sem multi-volume.
 *
 * O que está implementado:
 * - escrita: local file header + central directory + EOCD, deflateRaw, CRC-32, flag de
 *   nome UTF-8 (bit 11);
 * - leitura: EOCD → central directory → local headers, inflateRaw ou stored (método 0).
 *
 * O que NÃO está: zip64 (>4 GB ou >65535 entradas), cifra, symlinks. Um bundle que
 * estoure esses limites é rejeitado com mensagem acionável, não truncado silenciosamente.
 *
 * Segurança: `extractZip` valida cada caminho contra a raiz de destino antes de escrever
 * (zip-slip) e rejeita nomes absolutos, com `..` ou com drive letter do Windows.
 */
import { deflateRawSync, inflateRawSync } from 'node:zlib';
import * as fs from 'node:fs';
import * as path from 'node:path';

/** Um arquivo dentro do zip. `path` usa sempre `/`, como manda o formato. */
export interface ZipEntry {
  path: string;
  data: Buffer;
}

export interface ZipReadLimits {
  maxEntries?: number;
  maxUncompressedBytes?: number;
}

const SIG_LOCAL = 0x04034b50;
const SIG_CENTRAL = 0x02014b50;
const SIG_EOCD = 0x06054b50;
/** bit 11 — nome do arquivo em UTF-8. */
const FLAG_UTF8 = 0x0800;
const METHOD_STORE = 0;
const METHOD_DEFLATE = 8;
const MAX_ENTRIES = 0xffff;
const MAX_SIZE = 0xffffffff;

const CRC_TABLE = ((): Uint32Array => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[i] = c >>> 0;
  }
  return table;
})();

export function crc32(buf: Buffer): number {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]!) & 0xff]! ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/**
 * Data/hora no formato MS-DOS usado pelo ZIP. Fixamos 1980-01-01 para que o mesmo
 * conteúdo produza sempre o mesmo arquivo — bundles reprodutíveis são mais fáceis de
 * comparar e de auditar por hash.
 */
const DOS_TIME = 0;
const DOS_DATE = 0x0021; // 1980-01-01

/** Serializa as entradas num Buffer .zip. */
export function buildZip(entries: ZipEntry[]): Buffer {
  if (entries.length > MAX_ENTRIES) {
    throw new Error(`O pacote tem ${entries.length} arquivos; o limite deste formato é ${MAX_ENTRIES}.`);
  }

  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;

  for (const entry of entries) {
    const name = Buffer.from(normalizeZipPath(entry.path), 'utf8');
    const raw = entry.data;
    if (raw.length > MAX_SIZE) {
      throw new Error(`O arquivo "${entry.path}" excede o limite de 4 GB deste formato.`);
    }

    // Só comprime se compensar: arquivos já comprimidos (png, pdf) costumam crescer.
    const deflated = deflateRawSync(raw, { level: 9 });
    const useDeflate = deflated.length < raw.length;
    const payload = useDeflate ? deflated : raw;
    const method = useDeflate ? METHOD_DEFLATE : METHOD_STORE;
    const crc = crc32(raw);

    const local = Buffer.alloc(30);
    local.writeUInt32LE(SIG_LOCAL, 0);
    local.writeUInt16LE(20, 4); // versão mínima
    local.writeUInt16LE(FLAG_UTF8, 6);
    local.writeUInt16LE(method, 8);
    local.writeUInt16LE(DOS_TIME, 10);
    local.writeUInt16LE(DOS_DATE, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(payload.length, 18);
    local.writeUInt32LE(raw.length, 22);
    local.writeUInt16LE(name.length, 26);
    local.writeUInt16LE(0, 28); // extra field
    locals.push(local, name, payload);

    const central = Buffer.alloc(46);
    central.writeUInt32LE(SIG_CENTRAL, 0);
    central.writeUInt16LE(20, 4); // versão de criação
    central.writeUInt16LE(20, 6); // versão mínima
    central.writeUInt16LE(FLAG_UTF8, 8);
    central.writeUInt16LE(method, 10);
    central.writeUInt16LE(DOS_TIME, 12);
    central.writeUInt16LE(DOS_DATE, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(payload.length, 20);
    central.writeUInt32LE(raw.length, 24);
    central.writeUInt16LE(name.length, 28);
    central.writeUInt16LE(0, 30); // extra
    central.writeUInt16LE(0, 32); // comentário
    central.writeUInt16LE(0, 34); // disco
    central.writeUInt16LE(0, 36); // atributos internos
    central.writeUInt32LE(0, 38); // atributos externos
    central.writeUInt32LE(offset, 42);
    centrals.push(central, name);

    offset += local.length + name.length + payload.length;
  }

  const centralBuf = Buffer.concat(centrals);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(SIG_EOCD, 0);
  eocd.writeUInt16LE(0, 4); // disco
  eocd.writeUInt16LE(0, 6); // disco do início do diretório
  eocd.writeUInt16LE(entries.length, 8);
  eocd.writeUInt16LE(entries.length, 10);
  eocd.writeUInt32LE(centralBuf.length, 12);
  eocd.writeUInt32LE(offset, 16);
  eocd.writeUInt16LE(0, 20); // comentário

  return Buffer.concat([...locals, centralBuf, eocd]);
}

/** Lê as entradas de um Buffer .zip. Lança Error acionável se o arquivo não for um zip. */
export function readZip(buf: Buffer, limits: ZipReadLimits = {}): ZipEntry[] {
  const eocdOffset = findEocd(buf);
  if (eocdOffset < 0) throw new Error('O arquivo não é um .zip válido (fim do diretório central não encontrado).');

  const count = buf.readUInt16LE(eocdOffset + 10);
  if (limits.maxEntries != null && count > limits.maxEntries) {
    throw new Error(`O .zip tem ${count} entradas; o limite permitido é ${limits.maxEntries}.`);
  }
  let ptr = buf.readUInt32LE(eocdOffset + 16);
  const entries: ZipEntry[] = [];
  let totalUncompressed = 0;

  for (let i = 0; i < count; i++) {
    if (ptr + 46 > buf.length || buf.readUInt32LE(ptr) !== SIG_CENTRAL) {
      throw new Error('O .zip está corrompido (diretório central inconsistente).');
    }
    const method = buf.readUInt16LE(ptr + 10);
    const expectedCrc = buf.readUInt32LE(ptr + 16);
    const compressedSize = buf.readUInt32LE(ptr + 20);
    const uncompressedSize = buf.readUInt32LE(ptr + 24);
    totalUncompressed += uncompressedSize;
    if (limits.maxUncompressedBytes != null && totalUncompressed > limits.maxUncompressedBytes) {
      throw new Error(`O conteúdo expandido do .zip excede o limite de ${limits.maxUncompressedBytes} bytes.`);
    }
    const nameLen = buf.readUInt16LE(ptr + 28);
    const extraLen = buf.readUInt16LE(ptr + 30);
    const commentLen = buf.readUInt16LE(ptr + 32);
    const localOffset = buf.readUInt32LE(ptr + 42);
    const name = buf.subarray(ptr + 46, ptr + 46 + nameLen).toString('utf8');
    ptr += 46 + nameLen + extraLen + commentLen;

    // Diretórios entram no zip como entradas terminadas em "/" e sem conteúdo.
    if (name.endsWith('/')) continue;

    if (localOffset + 30 > buf.length || buf.readUInt32LE(localOffset) !== SIG_LOCAL) {
      throw new Error(`O .zip está corrompido (cabeçalho local de "${name}" inválido).`);
    }
    const localNameLen = buf.readUInt16LE(localOffset + 26);
    const localExtraLen = buf.readUInt16LE(localOffset + 28);
    const start = localOffset + 30 + localNameLen + localExtraLen;
    const payload = buf.subarray(start, start + compressedSize);

    let data: Buffer;
    if (method === METHOD_STORE) {
      data = Buffer.from(payload);
    } else if (method === METHOD_DEFLATE) {
      try {
        data = inflateRawSync(payload, { maxOutputLength: uncompressedSize });
      } catch {
        throw new Error(`Falha ao descomprimir "${name}" — o .zip pode estar corrompido.`);
      }
    } else {
      throw new Error(`O arquivo "${name}" usa um método de compressão não suportado (${method}).`);
    }

    if (data.length !== uncompressedSize || crc32(data) !== expectedCrc) {
      throw new Error(`O .zip está corrompido (tamanho ou CRC de "${name}" não confere).`);
    }

    entries.push({ path: name, data });
  }

  return entries;
}

/**
 * O EOCD fica no fim do arquivo, mas pode ser seguido por um comentário de até 64 KB.
 * Varremos de trás para frente na janela possível.
 */
function findEocd(buf: Buffer): number {
  const min = Math.max(0, buf.length - (22 + 0xffff));
  for (let i = buf.length - 22; i >= min; i--) {
    if (buf.readUInt32LE(i) === SIG_EOCD) return i;
  }
  return -1;
}

/** Normaliza para separador `/` e rejeita caminhos que escapam da raiz do zip. */
export function normalizeZipPath(p: string): string {
  const unix = p.replace(/\\/g, '/').replace(/^\/+/, '');
  if (!unix || unix.includes('\0')) throw new Error(`Caminho inválido no pacote: "${p}".`);
  if (/^[a-zA-Z]:/.test(unix)) throw new Error(`Caminho absoluto não é permitido no pacote: "${p}".`);
  if (unix.split('/').some((seg) => seg === '..')) {
    throw new Error(`Caminho com ".." não é permitido no pacote: "${p}".`);
  }
  return unix;
}

/** Percorre uma pasta e devolve as entradas relativas a ela, prontas para `buildZip`. */
export function zipEntriesFromDir(dir: string, prefix = ''): ZipEntry[] {
  const out: ZipEntry[] = [];
  const walk = (rel: string): void => {
    let dirents: fs.Dirent[];
    try {
      dirents = fs.readdirSync(path.join(dir, rel), { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of dirents) {
      const childRel = rel ? `${rel}/${e.name}` : e.name;
      if (e.isDirectory()) {
        walk(childRel);
      } else if (e.isFile()) {
        out.push({
          path: prefix ? `${prefix}/${childRel}` : childRel,
          data: fs.readFileSync(path.join(dir, childRel)),
        });
      }
      // Symlinks e outros tipos são ignorados de propósito: um bundle deve carregar
      // conteúdo, não referências ao sistema de arquivos de origem.
    }
  };
  walk('');
  return out.sort((a, b) => a.path.localeCompare(b.path));
}

/**
 * Extrai as entradas em `destDir`, criando as pastas necessárias. Cada destino é
 * validado contra a raiz: uma entrada forjada nunca escreve fora de `destDir`.
 */
export function extractZip(entries: ZipEntry[], destDir: string): void {
  const root = path.resolve(destDir);
  for (const entry of entries) {
    const rel = normalizeZipPath(entry.path);
    const target = path.resolve(root, rel);
    const relCheck = path.relative(root, target);
    if (relCheck === '' || relCheck.startsWith('..') || path.isAbsolute(relCheck)) {
      throw new Error(`O pacote tenta escrever fora da pasta de destino: "${entry.path}".`);
    }
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, entry.data);
  }
}
