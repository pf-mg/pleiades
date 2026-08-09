/**
 * Adaptador headless offline para receitas CyberChef JSON.
 *
 * A UI gerenciada continua sendo o CyberChef oficial 11.3.0. Embora o Harness já embarque
 * Node 24, a API Node oficial ainda exige sua árvore npm completa, que não faz parte do
 * artefato HTML gerenciado. Este adaptador implementa deliberadamente apenas as operações
 * abaixo, preservando nomes, argumentos posicionais e comportamento relevante do formato.
 * Algoritmos e defaults foram conferidos contra o CyberChef 11.3.0 (Apache-2.0,
 * Crown Copyright 2016); o código de integração, limites e serialização são do PLEIADES.
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { basename, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const CYBERCHEF_VERSION = '11.3.0';
export const ADAPTER_VERSION = '1.2.0';
export const MAX_INPUT_BYTES = 1024 * 1024;
export const MAX_OUTPUT_BYTES = 2 * 1024 * 1024;
export const MAX_RECIPE_STEPS = 12;
export const MAX_MODEL_OUTPUT_CHARS = 64 * 1024;

const UTF8_FATAL = new TextDecoder('utf-8', { fatal: true });
const STANDARD_BASE64 = 'A-Za-z0-9+/=';
const URL_SAFE_BASE64 = 'A-Za-z0-9-_';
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
    fail('A API v1 aceita apenas os alfabetos Base64 Standard e URL safe do CyberChef.');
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
  return fail('A API v1 aceita apenas os alfabetos Base64 Standard e URL safe do CyberChef.');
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
register('From Hex', (bytes, args) => decodeHex(textOf(bytes, 'From Hex'), args[0]));
register('To Hex', (bytes, args) => Buffer.from(encodeHex(bytes, args[0], args[1] ?? 0), 'utf8'));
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
register('SHA2', (bytes, args) => Buffer.from(sha2(bytes, args), 'utf8'));

registerAlias('Base64 From', 'From Base64');
registerAlias('Base64 Decode', 'From Base64');
registerAlias('Decode Base64', 'From Base64');
registerAlias('Base64 To', 'To Base64');
registerAlias('Base64 Encode', 'To Base64');
registerAlias('Encode Base64', 'To Base64');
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

export function runRecipe(args = {}) {
  const inputEncoding = args.input_encoding ?? 'utf8';
  const outputEncoding = args.output_encoding ?? 'auto';
  let recipe = args.recipe;
  if (typeof recipe === 'string') {
    if (Buffer.byteLength(recipe, 'utf8') > 16 * 1024) fail('Receita textual excede 16 KiB.');
    try { recipe = JSON.parse(recipe); }
    catch { return fail('recipe textual deve conter um array JSON válido.'); }
  }
  if (!Array.isArray(recipe) || recipe.length < 1 || recipe.length > MAX_RECIPE_STEPS) {
    fail(`recipe deve conter entre 1 e ${MAX_RECIPE_STEPS} operações.`);
  }
  if (Buffer.byteLength(JSON.stringify(recipe), 'utf8') > 16 * 1024) fail('Receita excede 16 KiB.');
  const input = decodeInput(args.input, inputEncoding);
  let output = Buffer.from(input);
  const effectiveRecipe = [];
  for (let index = 0; index < recipe.length; index += 1) {
    const step = recipe[index];
    if (!step || typeof step !== 'object' || typeof step.op !== 'string') fail(`Etapa ${index + 1} não possui op válida.`);
    const requestedKey = operationKey(step.op);
    const operation = OPERATIONS.get(OPERATION_ALIASES.get(requestedKey) ?? requestedKey);
    if (!operation) fail(`Operação não suportada na API v1: ${step.op}`);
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

export function execute(payload) {
  const managedEntry = process.env.CYBERCHEF_ENTRY;
  if (!managedEntry || !existsSync(managedEntry)) {
    fail('CyberChef gerenciado não está ativado; reimporte o pack e ative as dependências.');
  }
  const result = runRecipe(payload.arguments ?? {});
  const outputTruncated = result.output.length > MAX_MODEL_OUTPUT_CHARS;
  const output = outputTruncated
    ? result.output.slice(0, MAX_MODEL_OUTPUT_CHARS)
    : result.output;
  return {
    model_text: JSON.stringify({
      status: 'success',
      engine: result.engine,
      adapter_version: result.adapter_version,
      cyberchef_compatibility: result.cyberchef_compatibility,
      recipe: result.recipe,
      output,
      output_encoding: result.output_encoding,
      output_size_bytes: result.output_size_bytes,
      output_truncated: outputTruncated,
      output_limit_chars: MAX_MODEL_OUTPUT_CHARS,
      network_used: result.network_used,
      managed_ui_asset: basename(managedEntry),
    }),
  };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    process.stdout.write(JSON.stringify(execute(JSON.parse(readFileSync(0, 'utf8')))));
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  }
}
