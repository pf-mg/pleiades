/**
 * Adaptador headless offline para receitas CyberChef JSON.
 *
 * A UI gerenciada continua sendo o CyberChef oficial 11.3.0. Quando o Pack fornece um
 * runtime Node oficial verificado em CYBERCHEF_NODE_ENTRY, ele é o backend preferencial;
 * sem ele, o adaptador local abaixo mantém um subconjunto útil e totalmente portátil.
 * Ambos preservam o formato de receita e aplicam a mesma política offline fail-closed.
 * Algoritmos e defaults foram conferidos contra o CyberChef 11.3.0 (Apache-2.0,
 * Crown Copyright 2016); o código de integração, limites e serialização são do PLEIADES.
 */
import { createHash, createHmac } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { basename, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import {
  deflateRawSync,
  deflateSync,
  gunzipSync,
  gzipSync,
  inflateRawSync,
  inflateSync,
} from 'node:zlib';

export const CYBERCHEF_VERSION = '11.3.0';
export const ADAPTER_VERSION = '2.0.0';
export const MAX_INPUT_BYTES = 1024 * 1024;
export const MAX_OUTPUT_BYTES = 2 * 1024 * 1024;
export const MAX_RECIPE_STEPS = 12;
export const MAX_MODEL_OUTPUT_CHARS = 64 * 1024;
export const MAX_MODEL_TEXT_CHARS = 96 * 1024;
export const MAX_CATALOG_RESULTS = 100;

/** Operações que violam diretamente permissions.network=false. */
export const BLOCKED_OFFLINE_OPERATIONS = new Set(['dnsoverhttps', 'httprequest']);

/**
 * Primeira política oficial: operações determinísticas/offline úteis em CTF, resposta a
 * incidentes e transformação de evidências. O catálogo só anuncia operações presentes
 * simultaneamente nesta lista e no runtime oficial carregado.
 */
export const OFFICIAL_OPERATION_ALLOWLIST = new Set([
  'a1z26cipherdecode', 'a1z26cipherencode', 'addlinenumbers', 'adler32checksum',
  'aesdecrypt', 'aesencrypt', 'analysehash', 'asconhash', 'atbashcipher',
  'baconcipherdecode', 'baconcipherencode', 'blake2b', 'blake2s', 'blake3',
  'blowfishdecrypt', 'blowfishencrypt', 'bzip2compress', 'bzip2decompress',
  'caesarboxcipher', 'chacha', 'crcchecksum', 'csvtojson', 'ctph',
  'defangipaddresses', 'defangurl', 'desdecrypt', 'desencrypt',
  'detectfiletype', 'disassemblearm', 'disassemblex86', 'dropbytes', 'elfinfo',
  'encodebase64', 'entropy', 'escapeunicodecharacters', 'extractdates',
  'extractdomains', 'extractemailaddresses', 'extractfilepaths', 'extracthashes',
  'extractipaddresses', 'extractmacaddresses', 'extracturls', 'fangurl',
  'fletcher16checksum', 'fletcher32checksum', 'fletcher64checksum', 'fletcher8checksum',
  'frequencydistribution', 'frombase', 'frombase32', 'frombase45', 'frombase58',
  'frombase62', 'frombase64', 'frombase85', 'frombase92', 'frombinary',
  'fromcharcode', 'fromdecimal', 'fromhtmlentity', 'fromhex', 'fromhexdump',
  'frommorsecode', 'fromoctal', 'frompunycode', 'fromquotedprintable', 'gunzip',
  'gzip', 'hextoobjectidentifier', 'hextopem', 'hmac', 'htmltotext', 'jsonbeautify',
  'jsonminify', 'jsontocsv', 'jsontoyaml', 'lmhash', 'lzmacompress',
  'lzmadecompress', 'md5', 'murmurhash3', 'nthash', 'pemtohex', 'rawdeflate',
  'rawinflate', 'rc4', 'rc4drop', 'reverse', 'ripemd', 'rot13', 'rot13bruteforce', 'rot47',
  'sha0', 'sha1', 'sha2', 'sha3', 'shake', 'strings', 'striphtmltags',
  'swapendianness', 'tobase', 'tobase32', 'tobase45', 'tobase58', 'tobase62',
  'tobase64', 'tobase85', 'tobase92', 'tobinary', 'tocharcode', 'todecimal',
  'tohtmlentity', 'tohex', 'tohexdump', 'tomorsecode', 'tooctal', 'topunycode',
  'toquotedprintable', 'tolowercase', 'touppercase', 'tripledesdecrypt', 'tripledesencrypt',
  'unescapeunicodecharacters', 'urldecode', 'urlencode', 'vigenredecode',
  'vigenreencode', 'xmlbeautify', 'xmlminify', 'xor', 'xorbruteforce',
  'xorchecksum', 'yamltojson', 'zlibdeflate', 'zlibinflate',
].map((name) => name.toLowerCase()));

const UTF8_FATAL = new TextDecoder('utf-8', { fatal: true });
const STANDARD_BASE64 = 'A-Za-z0-9+/=';
const URL_SAFE_BASE64 = 'A-Za-z0-9-_';
const STANDARD_BASE32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567=';
const HEX_DELIMITERS = new Map([
  ['Space', ' '], ['Percent', '%'], ['Comma', ','], ['Semi-colon', ';'],
  ['Colon', ':'], ['Line feed', '\n'], ['CRLF', '\r\n'], ['0x', '0x'],
  ['0x with comma', '0x'], ['\\x', '\\x'], ['None', ''],
]);

const URL_REGEX = new RegExp(
  '[A-Z]+://[-\\w]+(?:\\.\\w[-\\w]*)+(?::\\d+)?(?:/[^.!,?"<>\\[\\]{}\\s\\x7F-\\xFF]*(?:[.!,?]+[^.!,?"<>\\[\\]{}\\s\\x7F-\\xFF]+)*)?',
  'ig',
);
const DOMAIN_REGEX = /\b((?=[a-z0-9-]{1,63}\.)(xn--)?[a-z0-9]+(-[a-z0-9]+)*\.)+[a-z]{2,63}\b/ig;
const IPV4_REGEX = /(?:(?:\d|[01]?\d\d|2[0-4]\d|25[0-5])\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d|\d)(?:\/\d{1,2})?/g;
const IPV6_REGEX = /((?=.*::)(?!.*::.+::)(::)?([\dA-Fa-f]{1,4}:(:|\b)|){5}|([\dA-Fa-f]{1,4}:){6})((([\dA-Fa-f]{1,4}((?!\3)::|:\b|(?![\dA-Fa-f])))|(?!\2\3)){2}|(((2[0-4]|1\d|[1-9])?\d|25[0-5])\.?\b){4})/g;

function fail(message) {
  throw new Error(message);
}

function textOf(bytes, context = 'operação') {
  try {
    return UTF8_FATAL.decode(bytes);
  } catch {
    return fail(`${context} exige entrada UTF-8 válida.`);
  }
}

function checkedBuffer(value, context) {
  const bytes = Buffer.isBuffer(value) ? value : Buffer.from(value);
  if (bytes.length > MAX_OUTPUT_BYTES) {
    fail(`${context} excedeu o teto de saída de ${MAX_OUTPUT_BYTES} bytes.`);
  }
  return bytes;
}

function decodeHex(value, delimiter = 'Auto') {
  if (delimiter !== 'Auto' && !HEX_DELIMITERS.has(delimiter)) {
    fail(`Delimiter de From Hex não suportado: ${delimiter}`);
  }
  let compact = value;
  if (delimiter === 'Auto') compact = compact.replace(/0x|[^a-f\d]/gi, '');
  else if (delimiter === 'None' || delimiter === 'Space') compact = compact.replace(/\s+/g, '');
  else if (delimiter === 'Percent') compact = compact.replace(/%/g, '');
  else if (delimiter === 'Comma') compact = compact.replace(/,/g, '');
  else if (delimiter === 'Semi-colon') compact = compact.replace(/;/g, '');
  else if (delimiter === 'Colon') compact = compact.replace(/:/g, '');
  else if (delimiter === 'Line feed') compact = compact.replace(/\n/g, '');
  else if (delimiter === 'CRLF') compact = compact.replace(/\r\n/g, '');
  else if (delimiter === '0x with comma') compact = compact.replace(/,?0x/gi, '');
  else if (delimiter === '0x') compact = compact.replace(/0x/gi, '');
  else if (delimiter === '\\x') compact = compact.replace(/\\x/gi, '');
  if (!/^(?:[a-f\d]{2})*$/i.test(compact)) fail('From Hex recebeu conteúdo hexadecimal inválido ou incompleto.');
  return Buffer.from(compact, 'hex');
}

function decodeBase64(value, alphabet = STANDARD_BASE64, removeNonAlphabet = true, strict = false) {
  if (alphabet !== STANDARD_BASE64 && alphabet !== URL_SAFE_BASE64) {
    fail('O fallback v2 aceita apenas os alfabetos Base64 Standard e URL safe do CyberChef.');
  }
  const urlSafe = alphabet === URL_SAFE_BASE64;
  const allowed = urlSafe ? /[^A-Za-z0-9_-]/g : /[^A-Za-z0-9+/=]/g;
  let compact = removeNonAlphabet ? value.replace(allowed, '') : value;
  const valid = urlSafe ? /^[A-Za-z0-9_-]*$/ : /^(?:[A-Za-z0-9+/]*={0,2})$/;
  if (!valid.test(compact)) fail('From Base64 recebeu caracteres ou padding inválidos.');
  if (strict && compact.length % 4 === 1) fail('From Base64 estrito recebeu comprimento 4n+1.');
  if (!urlSafe && strict && compact.includes('=') && compact.length % 4 !== 0) {
    fail('From Base64 estrito exige padding até múltiplo de quatro.');
  }
  if (urlSafe) compact = compact.replace(/-/g, '+').replace(/_/g, '/');
  compact += '='.repeat((4 - compact.length % 4) % 4);
  return Buffer.from(compact, 'base64');
}

function encodeBase64(bytes, alphabet = STANDARD_BASE64) {
  const standard = bytes.toString('base64');
  if (alphabet === STANDARD_BASE64) return standard;
  if (alphabet === URL_SAFE_BASE64) return standard.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
  return fail('O fallback v2 aceita apenas os alfabetos Base64 Standard e URL safe do CyberChef.');
}

function encodeBase32(bytes, alphabet = STANDARD_BASE32) {
  if (alphabet !== STANDARD_BASE32) fail('O fallback aceita apenas o alfabeto Base32 A-Z2-7=.');
  let bits = '';
  for (const byte of bytes) bits += byte.toString(2).padStart(8, '0');
  let output = '';
  for (let offset = 0; offset < bits.length; offset += 5) {
    output += alphabet[Number.parseInt(bits.slice(offset, offset + 5).padEnd(5, '0'), 2)];
  }
  return output.padEnd(Math.ceil(output.length / 8) * 8, '=');
}

function decodeBase32(value, alphabet = STANDARD_BASE32, removeNonAlphabet = true) {
  if (alphabet !== STANDARD_BASE32) fail('O fallback aceita apenas o alfabeto Base32 A-Z2-7=.');
  let compact = value.toUpperCase();
  if (removeNonAlphabet) compact = compact.replace(/[^A-Z2-7=]/g, '');
  if (!/^[A-Z2-7]*={0,6}$/.test(compact)) fail('From Base32 recebeu caracteres ou padding inválidos.');
  compact = compact.replace(/=+$/, '');
  let bits = '';
  for (const char of compact) bits += alphabet.indexOf(char).toString(2).padStart(5, '0');
  const output = [];
  for (let offset = 0; offset + 8 <= bits.length; offset += 8) {
    output.push(Number.parseInt(bits.slice(offset, offset + 8), 2));
  }
  return Buffer.from(output);
}

function delimiterValue(name = 'Space') {
  if (!HEX_DELIMITERS.has(name)) fail(`Delimiter não suportado no fallback: ${name}`);
  return HEX_DELIMITERS.get(name);
}

function fromRadix(value, radix, delimiter = 'Space', chunkLength = 0) {
  const token = delimiterValue(delimiter);
  let parts;
  if (delimiter === 'None') {
    if (!Number.isInteger(chunkLength) || chunkLength < 1 || value.length % chunkLength !== 0) {
      fail('Entrada sem delimiter exige comprimento de bloco válido.');
    }
    parts = value.match(new RegExp(`.{${chunkLength}}`, 'g')) ?? [];
  } else {
    parts = token ? value.split(token) : [value];
  }
  const patterns = { 2: /^[01]+$/, 8: /^[0-7]+$/, 10: /^\d+$/ };
  const pattern = patterns[radix];
  if (!pattern) fail(`Base numérica não suportada no fallback: ${radix}`);
  const output = parts.filter((part) => part.length > 0).map((part) => {
    if (!pattern.test(part)) fail(`Valor base ${radix} inválido no fallback: ${part}`);
    const byte = Number.parseInt(part, radix);
    if (!Number.isInteger(byte) || byte < 0 || byte > 255) fail(`Valor base ${radix} fora de 0..255: ${part}`);
    return byte;
  });
  return Buffer.from(output);
}

function toRadix(bytes, radix, delimiter = 'Space', width = 0) {
  const token = delimiterValue(delimiter);
  return [...bytes].map((byte) => byte.toString(radix).padStart(width, '0')).join(token);
}

function xorBytes(bytes, args) {
  const keyArg = args[0] ?? { string: '', option: 'Hex' };
  const keyText = typeof keyArg === 'object' ? String(keyArg.string ?? '') : String(keyArg);
  const keyEncoding = typeof keyArg === 'object' ? String(keyArg.option ?? 'Hex') : 'Hex';
  let key;
  if (keyEncoding === 'Hex') key = decodeHex(keyText, 'Auto');
  else if (keyEncoding === 'Base64') key = decodeBase64(keyText, STANDARD_BASE64, true, false);
  else if (keyEncoding === 'UTF8') key = Buffer.from(keyText, 'utf8');
  else if (keyEncoding === 'Latin1') key = Buffer.from(keyText, 'latin1');
  else fail(`Codificação de chave XOR não suportada no fallback: ${keyEncoding}`);
  if (key.length === 0) fail('XOR exige chave não vazia.');
  const scheme = args[1] ?? 'Standard';
  const nullPreserving = args[2] ?? false;
  if (scheme !== 'Standard') fail('O fallback de XOR suporta somente Scheme=Standard.');
  return Buffer.from(bytes.map((byte, index) => {
    const keyByte = key[index % key.length];
    return nullPreserving && (byte === 0 || byte === keyByte) ? byte : byte ^ keyByte;
  }));
}

function hmac(bytes, args) {
  const keyArg = args[0] ?? { string: '', option: 'Hex' };
  const keyText = typeof keyArg === 'object' ? String(keyArg.string ?? '') : String(keyArg);
  const keyEncoding = typeof keyArg === 'object' ? String(keyArg.option ?? 'Hex') : 'Hex';
  const encodings = { Hex: 'hex', Base64: 'base64', UTF8: 'utf8', Latin1: 'latin1' };
  if (!encodings[keyEncoding]) fail(`Codificação de chave HMAC não suportada no fallback: ${keyEncoding}`);
  const algorithm = String(args[1] ?? 'SHA256').toLowerCase().replace('/', '-');
  const supported = new Set(['md5', 'sha1', 'sha224', 'sha256', 'sha384', 'sha512', 'sha512-224', 'sha512-256', 'ripemd160']);
  if (!supported.has(algorithm)) fail(`Hash HMAC não suportado no fallback: ${args[1] ?? 'SHA256'}`);
  return createHmac(algorithm, Buffer.from(keyText, encodings[keyEncoding])).update(bytes).digest('hex');
}

function extractStrings(bytes, args) {
  const encoding = args[0] ?? 'Single byte';
  const minLength = Number(args[1] ?? 4);
  if (encoding !== 'Single byte') fail('O fallback de Strings suporta somente Encoding=Single byte.');
  if (!Number.isInteger(minLength) || minLength < 1 || minLength > 4096) fail('Minimum length inválido para Strings.');
  const matches = textOf(bytes, 'Strings').match(new RegExp(`[\\x20-\\x7e]{${minLength},}`, 'g')) ?? [];
  const sorted = args[4] ? [...matches].sort((a, b) => a.localeCompare(b)) : matches;
  const unique = args[5] ? [...new Set(sorted)] : sorted;
  return `${args[3] ? `Total found: ${unique.length}\n\n` : ''}${unique.join('\n')}`;
}

function encodeHex(bytes, delimiter = 'Space', lineSize = 0) {
  if (!HEX_DELIMITERS.has(delimiter)) fail(`Delimiter de To Hex não suportado: ${delimiter}`);
  if (!Number.isInteger(lineSize) || lineSize < 0 || lineSize > 65536) fail('Bytes per line deve ser inteiro entre 0 e 65536.');
  const token = HEX_DELIMITERS.get(delimiter);
  const prepend = delimiter === '0x' || delimiter === '0x with comma' || delimiter === '\\x' || delimiter === 'Percent';
  const extra = delimiter === '0x with comma' ? ',' : '';
  let output = '';
  for (let i = 0; i < bytes.length; i += 1) {
    const hex = bytes[i].toString(16).padStart(2, '0');
    output += prepend ? `${token}${hex}` : `${hex}${token}`;
    output += extra;
    if (lineSize && i !== bytes.length - 1 && (i + 1) % lineSize === 0) output += '\n';
  }
  const trim = extra.length + (prepend ? 0 : token.length);
  return trim ? output.slice(0, -trim) : output;
}

function urlEncode(bytes, encodeAll = false) {
  const safe = encodeAll ? /^[A-Za-z0-9]$/ : /^[A-Za-z0-9:/?#[\]@!$&'()*+,;=%]$/;
  let output = '';
  for (const byte of bytes) {
    const char = String.fromCharCode(byte);
    output += safe.test(char) ? char : `%${byte.toString(16).toUpperCase().padStart(2, '0')}`;
  }
  return output;
}

function rotate(bytes, args) {
  const [lower = true, upper = true, numbers = false, rawAmount = 13] = args;
  if (!Number.isInteger(rawAmount) || Math.abs(rawAmount) > 100000) fail('ROT13 exige Amount inteiro entre -100000 e 100000.');
  let amount = rawAmount;
  let amountNumbers = rawAmount;
  if (amount < 0) {
    amount = 26 - (Math.abs(amount) % 26);
    amountNumbers = 10 - (Math.abs(amountNumbers) % 10);
  }
  const output = Buffer.from(bytes);
  for (let i = 0; i < output.length; i += 1) {
    const chr = output[i];
    if (upper && chr >= 65 && chr <= 90) output[i] = (chr - 65 + amount) % 26 + 65;
    else if (lower && chr >= 97 && chr <= 122) output[i] = (chr - 97 + amount) % 26 + 97;
    else if (numbers && chr >= 48 && chr <= 57) output[i] = (chr - 48 + amountNumbers) % 10 + 48;
  }
  return output;
}

function defangValue(value, dots, http, slashes) {
  if (dots) value = value.replace(/\./g, '[.]');
  if (http) value = value.replace(/http/gi, 'hxxp');
  if (slashes) value = value.replace(/:\/\//g, '[://]');
  return value;
}

function defangUrl(value, args) {
  const [dots = true, http = true, slashes = true, processMode = 'Valid domains and full URLs'] = args;
  if (processMode === 'Everything') return defangValue(value, dots, http, slashes);
  if (processMode === 'Only full URLs') return value.replace(URL_REGEX, (match) => defangValue(match, dots, http, slashes));
  if (processMode === 'Valid domains and full URLs') {
    return value
      .replace(URL_REGEX, (match) => defangValue(match, dots, http, slashes))
      .replace(DOMAIN_REGEX, (match) => defangValue(match, dots, http, slashes));
  }
  return fail(`Modo de Defang URL não suportado: ${processMode}`);
}

function fangUrl(value, args) {
  const [dots = true, http = true, slashes = true] = args;
  if (dots) value = value.replace(/\[\.\]/g, '.');
  if (http) value = value.replace(/hxxp/g, 'http');
  if (slashes) value = value.replace(/\[:\/\/\]/g, '://');
  return value;
}

function sha2(bytes, args) {
  const size = String(args[0] ?? '256');
  const algorithms = new Map([
    ['224', 'sha224'], ['256', 'sha256'], ['384', 'sha384'], ['512', 'sha512'],
    ['512/224', 'sha512-224'], ['512/256', 'sha512-256'],
  ]);
  if (!algorithms.has(size)) fail(`Tamanho SHA2 não suportado: ${size}`);
  const expectedRounds = size === '224' || size === '256' ? 64 : 160;
  const suppliedRounds = size === '224' || size === '256' ? args[1] : args[2];
  if (suppliedRounds !== undefined && suppliedRounds !== expectedRounds) {
    fail(`SHA2 v1 suporta apenas os rounds padrão do CyberChef (${expectedRounds} para SHA-${size}).`);
  }
  return createHash(algorithms.get(size)).update(bytes).digest('hex');
}

const OPERATIONS = new Map();
const OPERATION_ALIASES = new Map();
function operationKey(name) {
  return name.toLowerCase().replace(/[^a-z0-9]/g, '');
}

function register(name, run) {
  OPERATIONS.set(operationKey(name), { name, run });
}

function registerAlias(alias, canonical) {
  OPERATION_ALIASES.set(operationKey(alias), operationKey(canonical));
}

function dropRepeatedInputArgument(bytes, args) {
  if (typeof args[0] === 'string' && args[0] === textOf(bytes, 'argumento repetido')) return args.slice(1);
  return args;
}

register('From Base64', (bytes, args) => decodeBase64(textOf(bytes, 'From Base64'), args[0], args[1] ?? true, args[2] ?? false));
register('To Base64', (bytes, args) => Buffer.from(encodeBase64(bytes, args[0]), 'utf8'));
register('From Base32', (bytes, args) => decodeBase32(textOf(bytes, 'From Base32'), args[0], args[1] ?? true));
register('To Base32', (bytes, args) => Buffer.from(encodeBase32(bytes, args[0]), 'utf8'));
register('From Hex', (bytes, args) => decodeHex(textOf(bytes, 'From Hex'), args[0]));
register('To Hex', (bytes, args) => Buffer.from(encodeHex(bytes, args[0], args[1] ?? 0), 'utf8'));
register('From Binary', (bytes, args) => fromRadix(textOf(bytes, 'From Binary'), 2, args[0] ?? 'Space', args[1] ?? 8));
register('To Binary', (bytes, args) => Buffer.from(toRadix(bytes, 2, args[0] ?? 'Space', args[1] ?? 8), 'utf8'));
register('From Octal', (bytes, args) => fromRadix(textOf(bytes, 'From Octal'), 8, args[0] ?? 'Space', args[1] ?? 3));
register('To Octal', (bytes, args) => Buffer.from(toRadix(bytes, 8, args[0] ?? 'Space', args[1] ?? 3), 'utf8'));
register('From Decimal', (bytes, args) => fromRadix(textOf(bytes, 'From Decimal'), 10, args[0] ?? 'Space', args[1] ?? 3));
register('To Decimal', (bytes, args) => Buffer.from(toRadix(bytes, 10, args[0] ?? 'Space', args[1] ?? 0), 'utf8'));
register('URL Decode', (bytes, args) => {
  const input = (args[0] ?? true) ? textOf(bytes, 'URL Decode').replace(/\+/g, '%20') : textOf(bytes, 'URL Decode');
  try { return Buffer.from(decodeURIComponent(input), 'utf8'); }
  catch { return fail('URL Decode recebeu percent-encoding inválido.'); }
});
register('URL Encode', (bytes, args) => Buffer.from(urlEncode(bytes, args[0] ?? false), 'utf8'));
register('ROT13', (bytes, args) => rotate(bytes, args));
register('Defang URL', (bytes, args) => Buffer.from(defangUrl(textOf(bytes, 'Defang URL'), args), 'utf8'));
register('Fang URL', (bytes, args) => Buffer.from(fangUrl(textOf(bytes, 'Fang URL'), args), 'utf8'));
register('Defang IP Addresses', (bytes) => Buffer.from(
  textOf(bytes, 'Defang IP Addresses')
    .replace(IPV4_REGEX, (match) => match.replace(/\./g, '[.]'))
    .replace(IPV6_REGEX, (match) => match.replace(/:/g, '[:]')),
  'utf8',
));
register('MD5', (bytes) => Buffer.from(createHash('md5').update(bytes).digest('hex'), 'utf8'));
register('SHA1', (bytes) => Buffer.from(createHash('sha1').update(bytes).digest('hex'), 'utf8'));
register('SHA2', (bytes, args) => Buffer.from(sha2(bytes, args), 'utf8'));
register('SHA3', (bytes, args) => {
  const size = String(args[0] ?? '256');
  if (!['224', '256', '384', '512'].includes(size)) fail(`Tamanho SHA3 não suportado: ${size}`);
  return Buffer.from(createHash(`sha3-${size}`).update(bytes).digest('hex'), 'utf8');
});
register('HMAC', (bytes, args) => Buffer.from(hmac(bytes, args), 'utf8'));
register('XOR', (bytes, args) => xorBytes(bytes, args));
register('Gzip', (bytes) => gzipSync(bytes));
register('Gunzip', (bytes) => gunzipSync(bytes));
register('Zlib Deflate', (bytes) => deflateSync(bytes));
register('Zlib Inflate', (bytes) => inflateSync(bytes));
register('Raw Deflate', (bytes) => deflateRawSync(bytes));
register('Raw Inflate', (bytes) => inflateRawSync(bytes));
register('Strings', (bytes, args) => Buffer.from(extractStrings(bytes, args), 'utf8'));
register('Extract URLs', (bytes) => Buffer.from((textOf(bytes, 'Extract URLs').match(URL_REGEX) ?? []).join('\n'), 'utf8'));
register('Extract IP Addresses', (bytes) => Buffer.from([
  ...(textOf(bytes, 'Extract IP Addresses').match(IPV4_REGEX) ?? []),
  ...(textOf(bytes, 'Extract IP Addresses').match(IPV6_REGEX) ?? []),
].join('\n'), 'utf8'));
register('Extract Domains', (bytes) => Buffer.from((textOf(bytes, 'Extract Domains').match(DOMAIN_REGEX) ?? []).join('\n'), 'utf8'));
register('Reverse', (bytes) => Buffer.from(bytes).reverse());
register('To Upper case', (bytes) => Buffer.from(textOf(bytes, 'To Upper case').toUpperCase(), 'utf8'));
register('To Lower case', (bytes) => Buffer.from(textOf(bytes, 'To Lower case').toLowerCase(), 'utf8'));

registerAlias('Base64 From', 'From Base64');
registerAlias('Base64 Decode', 'From Base64');
registerAlias('Decode Base64', 'From Base64');
registerAlias('Base64 To', 'To Base64');
registerAlias('Base64 Encode', 'To Base64');
registerAlias('Encode Base64', 'To Base64');
registerAlias('Base32 From', 'From Base32');
registerAlias('Base32 Decode', 'From Base32');
registerAlias('Decode Base32', 'From Base32');
registerAlias('Base32 To', 'To Base32');
registerAlias('Base32 Encode', 'To Base32');
registerAlias('Encode Base32', 'To Base32');
registerAlias('Hex From', 'From Hex');
registerAlias('Hex Decode', 'From Hex');
registerAlias('Decode Hex', 'From Hex');
registerAlias('Hex To', 'To Hex');
registerAlias('Hex Encode', 'To Hex');
registerAlias('Encode Hex', 'To Hex');

function decodeInput(input, encoding) {
  if (typeof input !== 'string') fail('input deve ser string.');
  if (Buffer.byteLength(input, 'utf8') > MAX_OUTPUT_BYTES) fail('Entrada serializada excede 2 MiB.');
  let bytes;
  if (encoding === 'utf8') bytes = Buffer.from(input, 'utf8');
  else if (encoding === 'hex') bytes = decodeHex(input, 'Auto');
  else if (encoding === 'base64') bytes = decodeBase64(input, STANDARD_BASE64, false, true);
  else fail(`input_encoding não suportado: ${encoding}`);
  if (bytes.length > MAX_INPUT_BYTES) fail(`Entrada decodificada excede ${MAX_INPUT_BYTES} bytes.`);
  return bytes;
}

function renderOutput(bytes, requested) {
  if (requested === 'hex') return { output: bytes.toString('hex'), output_encoding: 'hex' };
  if (requested === 'base64') return { output: bytes.toString('base64'), output_encoding: 'base64' };
  if (requested === 'utf8') return { output: textOf(bytes, 'output_encoding=utf8'), output_encoding: 'utf8' };
  if (requested !== 'auto') fail(`output_encoding não suportado: ${requested}`);
  try { return { output: UTF8_FATAL.decode(bytes), output_encoding: 'utf8' }; }
  catch { return { output: bytes.toString('base64'), output_encoding: 'base64' }; }
}

export function parseRecipe(rawRecipe) {
  let recipe = rawRecipe;
  if (typeof recipe === 'string') {
    if (Buffer.byteLength(recipe, 'utf8') > 16 * 1024) fail('Receita textual excede 16 KiB.');
    try { recipe = JSON.parse(recipe); }
    catch { return fail('recipe textual deve conter um array JSON válido.'); }
  }
  if (!Array.isArray(recipe) || recipe.length < 1 || recipe.length > MAX_RECIPE_STEPS) {
    fail(`recipe deve conter entre 1 e ${MAX_RECIPE_STEPS} operações.`);
  }
  if (Buffer.byteLength(JSON.stringify(recipe), 'utf8') > 16 * 1024) fail('Receita excede 16 KiB.');
  for (let index = 0; index < recipe.length; index += 1) {
    const step = recipe[index];
    if (!step || typeof step !== 'object' || typeof step.op !== 'string' || !step.op.trim()) {
      fail(`Etapa ${index + 1} não possui op válida.`);
    }
    if (BLOCKED_OFFLINE_OPERATIONS.has(operationKey(step.op))) {
      fail(`Operação bloqueada pela política offline: ${step.op}`);
    }
    if (step.args !== undefined && !Array.isArray(step.args) && (typeof step.args !== 'object' || step.args === null)) {
      fail(`args da etapa ${index + 1} deve ser array ou objeto nomeado.`);
    }
  }
  return recipe;
}

export function runRecipe(args = {}) {
  const inputEncoding = args.input_encoding ?? 'utf8';
  const outputEncoding = args.output_encoding ?? 'auto';
  const recipe = parseRecipe(args.recipe);
  const input = decodeInput(args.input, inputEncoding);
  let output = Buffer.from(input);
  const effectiveRecipe = [];
  for (let index = 0; index < recipe.length; index += 1) {
    const step = recipe[index];
    const requestedKey = operationKey(step.op);
    const operation = OPERATIONS.get(OPERATION_ALIASES.get(requestedKey) ?? requestedKey);
    if (!operation) fail(`Operação não suportada pelo fallback v2: ${step.op}`);
    const operationArgs = step.args ?? [];
    if (!Array.isArray(operationArgs)) fail(`args da etapa ${index + 1} deve ser array.`);
    const effectiveArgs = operation.name === 'From Base64' || operation.name === 'From Hex'
      ? dropRepeatedInputArgument(output, operationArgs)
      : operationArgs;
    output = checkedBuffer(operation.run(Buffer.from(output), effectiveArgs), operation.name);
    effectiveRecipe.push({ op: operation.name, args: effectiveArgs });
  }
  const rendered = renderOutput(output, outputEncoding);
  return {
    engine: 'pleiades-cyberchef-compatible-subset',
    adapter_version: ADAPTER_VERSION,
    cyberchef_compatibility: CYBERCHEF_VERSION,
    supported_operations: [...OPERATIONS.values()].map((entry) => entry.name),
    input_encoding: inputEncoding,
    input_size_bytes: input.length,
    recipe: effectiveRecipe,
    output: rendered.output,
    output_encoding: rendered.output_encoding,
    output_size_bytes: output.length,
    network_used: false,
  };
}

function officialNodeEntry() {
  return process.env.CYBERCHEF_NODE_ENTRY
    ?? process.env.PLEIADES_TOOL_CYBERCHEF_OFFLINE_NODE_ENTRY
    ?? null;
}

async function loadOfficialEngine() {
  const entry = officialNodeEntry();
  if (!entry) return null;
  if (!existsSync(entry)) fail(`Runtime Node oficial do CyberChef não encontrado: ${entry}`);
  let chef;
  try {
    chef = await import(pathToFileURL(entry).href);
  } catch (error) {
    fail(`Runtime Node oficial do CyberChef não pôde ser carregado: ${error instanceof Error ? error.message : String(error)}`);
  }
  if (typeof chef.bake !== 'function' || !Array.isArray(chef.operations)) {
    fail('Runtime Node oficial do CyberChef não expõe bake() e operations[].');
  }
  return chef;
}

function officialOperations(chef) {
  return chef.operations
    .filter((op) => typeof op?.opName === 'string')
    .filter((op) => OFFICIAL_OPERATION_ALLOWLIST.has(operationKey(op.opName)))
    .filter((op) => !BLOCKED_OFFLINE_OPERATIONS.has(operationKey(op.opName)));
}

function compactDescription(value) {
  return String(value ?? '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 500);
}

export async function catalogOperations(args = {}, engine = undefined) {
  const chef = engine === undefined ? await loadOfficialEngine() : engine;
  const query = String(args.query ?? '').trim().toLowerCase();
  const requestedLimit = Number(args.limit ?? 50);
  if (!Number.isInteger(requestedLimit) || requestedLimit < 1 || requestedLimit > MAX_CATALOG_RESULTS) {
    fail(`limit deve ser inteiro entre 1 e ${MAX_CATALOG_RESULTS}.`);
  }

  if (!chef) {
    const allowed = [...OPERATIONS.values()]
      .map((operation) => ({ name: operation.name, args_style: 'positional_array' }));
    const operations = allowed.filter((operation) => !query || operation.name.toLowerCase().includes(query));
    return {
      engine: 'pleiades-cyberchef-compatible-subset',
      official_runtime: false,
      total_allowed_operations: allowed.length,
      matched_operations: operations.length,
      returned_operations: operations.slice(0, requestedLimit),
      truncated: operations.length > requestedLimit,
      blocked_operations: ['DNS over HTTPS', 'HTTP request'],
      network_used: false,
    };
  }

  const allowed = officialOperations(chef).map((operation) => {
    const config = typeof chef.help === 'function' ? chef.help(operation)?.[0] : null;
    return {
      name: operation.opName,
      description: compactDescription(config?.description),
      args: operation.args ?? {},
    };
  });
  const filtered = allowed.filter((operation) => !query
    || operation.name.toLowerCase().includes(query)
    || operation.description.toLowerCase().includes(query));
  return {
    engine: 'gchq-cyberchef-node',
    official_runtime: true,
    total_allowed_operations: allowed.length,
    matched_operations: filtered.length,
    returned_operations: filtered.slice(0, requestedLimit),
    truncated: filtered.length > requestedLimit,
    blocked_operations: ['DNS over HTTPS', 'HTTP request'],
    network_used: false,
  };
}

function bytesFromOfficialDish(dish) {
  let value;
  try {
    value = dish.presentAs('byteArray');
  } catch (error) {
    fail(`Saída oficial não pôde ser convertida em bytes: ${error instanceof Error ? error.message : String(error)}`);
  }
  if (Buffer.isBuffer(value)) return checkedBuffer(value, 'CyberChef oficial');
  if (value instanceof ArrayBuffer) return checkedBuffer(Buffer.from(value), 'CyberChef oficial');
  if (ArrayBuffer.isView(value)) {
    return checkedBuffer(Buffer.from(value.buffer, value.byteOffset, value.byteLength), 'CyberChef oficial');
  }
  if (Array.isArray(value)) return checkedBuffer(Buffer.from(value), 'CyberChef oficial');
  return fail('CyberChef oficial devolveu um tipo de saída não suportado pelo adaptador.');
}

export async function runOfficialRecipe(args = {}, engine = undefined) {
  const chef = engine === undefined ? await loadOfficialEngine() : engine;
  if (!chef) return null;
  const recipe = parseRecipe(args.recipe);
  const allowed = new Map(officialOperations(chef).map((operation) => [operationKey(operation.opName), operation]));
  const canonicalRecipe = recipe.map((step, index) => {
    const operation = allowed.get(operationKey(step.op));
    if (!operation) fail(`Operação não permitida no headless oficial (etapa ${index + 1}): ${step.op}`);
    return step.args === undefined ? { op: operation.opName } : { op: operation.opName, args: step.args };
  });
  const inputEncoding = args.input_encoding ?? 'utf8';
  const outputEncoding = args.output_encoding ?? 'auto';
  const input = decodeInput(args.input, inputEncoding);
  let dish;
  try {
    dish = await chef.bake(Buffer.from(input), canonicalRecipe);
  } catch (error) {
    fail(`CyberChef oficial falhou: ${error instanceof Error ? error.message : String(error)}`);
  }
  const outputBytes = bytesFromOfficialDish(dish);
  const rendered = renderOutput(outputBytes, outputEncoding);
  return {
    engine: 'gchq-cyberchef-node',
    adapter_version: ADAPTER_VERSION,
    cyberchef_compatibility: CYBERCHEF_VERSION,
    supported_operation_count: allowed.size,
    input_encoding: inputEncoding,
    input_size_bytes: input.length,
    recipe: canonicalRecipe,
    output: rendered.output,
    output_encoding: rendered.output_encoding,
    output_size_bytes: outputBytes.length,
    network_used: false,
  };
}

function modelEnvelope(result, managedEntry) {
  const outputTruncated = typeof result.output === 'string' && result.output.length > MAX_MODEL_OUTPUT_CHARS;
  const output = outputTruncated
    ? result.output.slice(0, MAX_MODEL_OUTPUT_CHARS)
    : result.output;
  const body = {
    status: 'success',
    ...result,
    ...(typeof result.output === 'string' ? { output } : {}),
    output_truncated: outputTruncated,
    output_limit_chars: MAX_MODEL_OUTPUT_CHARS,
    managed_ui_asset: basename(managedEntry),
  };
  let modelText = JSON.stringify(body);
  if (Array.isArray(body.returned_operations)) {
    while (modelText.length > MAX_MODEL_TEXT_CHARS && body.returned_operations.length > 0) {
      body.returned_operations.pop();
      body.truncated = true;
      body.response_truncated = true;
      modelText = JSON.stringify(body);
    }
  }
  if (modelText.length > MAX_MODEL_TEXT_CHARS) {
    fail(`Resposta estruturada excedeu o teto de ${MAX_MODEL_TEXT_CHARS} caracteres.`);
  }
  return { model_text: modelText };
}

export async function execute(payload) {
  const managedEntry = process.env.CYBERCHEF_ENTRY;
  if (!managedEntry || !existsSync(managedEntry)) {
    fail('CyberChef gerenciado não está ativado; reimporte o pack e ative as dependências.');
  }
  const args = payload.arguments ?? {};
  const action = args.action ?? 'bake';
  if (action === 'catalog') return modelEnvelope(await catalogOperations(args), managedEntry);
  if (action !== 'bake') fail(`action não suportada: ${action}`);
  const result = await runOfficialRecipe(args) ?? runRecipe(args);
  return modelEnvelope(result, managedEntry);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    process.stdout.write(JSON.stringify(await execute(JSON.parse(readFileSync(0, 'utf8')))));
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  }
}
