/**
 * validar_identificadores — ferramenta F7 onda A' (propostas-servidores-publicos.md §3.1).
 *
 * Validação determinística de dígitos verificadores de identificadores brasileiros.
 * Puro cálculo: não lê arquivo, não usa rede, não escreve nada (`filesystem: none`).
 * Complementa `extrair_entidades_indicadores`: a extração acha candidatos; esta
 * ferramenta separa válidos de inválidos/digitados errado.
 *
 * Entrada (stdin): {"arguments": {"valores": [...], "tipo": "auto|cpf|..."}}
 * Saída (stdout): { model_text, artifact } — artefato data_table (F4 §3.3).
 */
import { readSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/* ── utilitários ── */

/** Remove a formatação usual (pontos, traços, barras, espaços), preservando letras (CNPJ alfanumérico). */
export function limpar(valor) {
  return String(valor ?? '')
    .toUpperCase()
    .replace(/[.\-/\s]/g, '');
}

const soDigitos = (s) => /^\d+$/.test(s);
const todosIguais = (s) => s.length > 0 && s.split('').every((c) => c === s[0]);

/* ── validadores (cada um recebe o valor já limpo e devolve { valido, detalhe }) ── */

export function validarCpf(v) {
  if (!soDigitos(v) || v.length !== 11) return { valido: false, detalhe: 'CPF deve ter 11 dígitos' };
  if (todosIguais(v)) return { valido: false, detalhe: 'sequência repetida não é CPF válido' };
  const d = [...v].map(Number);
  for (const [inicio, pos] of [[10, 9], [11, 10]]) {
    let soma = 0;
    for (let i = 0; i < pos; i++) soma += d[i] * (inicio - i);
    const dv = (soma * 10) % 11 % 10;
    if (dv !== d[pos]) return { valido: false, detalhe: `dígito verificador incorreto (posição ${pos + 1})` };
  }
  return { valido: true, detalhe: '' };
}

const PESOS_CNPJ_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
const PESOS_CNPJ_2 = [6, ...PESOS_CNPJ_1];

export function validarCnpj(v) {
  // CNPJ alfanumérico (IN RFB nº 2.229/2024): 12 posições [0-9A-Z] + 2 DVs numéricos;
  // o valor de cada caractere é seu código ASCII menos 48.
  if (!/^[0-9A-Z]{12}\d{2}$/.test(v)) {
    return { valido: false, detalhe: 'CNPJ deve ter 14 posições (12 alfanuméricas + 2 dígitos verificadores)' };
  }
  if (todosIguais(v)) return { valido: false, detalhe: 'sequência repetida não é CNPJ válido' };
  const val = [...v].map((c) => c.charCodeAt(0) - 48);
  for (const [pesos, pos] of [[PESOS_CNPJ_1, 12], [PESOS_CNPJ_2, 13]]) {
    let soma = 0;
    for (let i = 0; i < pos; i++) soma += val[i] * pesos[i + pesos.length - pos];
    const resto = soma % 11;
    const dv = resto < 2 ? 0 : 11 - resto;
    if (dv !== val[pos]) return { valido: false, detalhe: `dígito verificador incorreto (posição ${pos + 1})` };
  }
  const alfanumerico = /[A-Z]/.test(v);
  return { valido: true, detalhe: alfanumerico ? 'CNPJ alfanumérico' : '' };
}

const PESOS_PIS = [3, 2, 9, 8, 7, 6, 5, 4, 3, 2];

export function validarPis(v) {
  if (!soDigitos(v) || v.length !== 11) return { valido: false, detalhe: 'PIS/NIT deve ter 11 dígitos' };
  if (todosIguais(v)) return { valido: false, detalhe: 'sequência repetida não é PIS válido' };
  const d = [...v].map(Number);
  let soma = 0;
  for (let i = 0; i < 10; i++) soma += d[i] * PESOS_PIS[i];
  let dv = 11 - (soma % 11);
  if (dv >= 10) dv = 0;
  if (dv !== d[10]) return { valido: false, detalhe: 'dígito verificador incorreto' };
  return { valido: true, detalhe: '' };
}

export function validarTitulo(v) {
  if (!soDigitos(v) || v.length !== 12) return { valido: false, detalhe: 'título de eleitor deve ter 12 dígitos' };
  const d = [...v].map(Number);
  const uf = d[8] * 10 + d[9];
  if (uf < 1 || uf > 28) return { valido: false, detalhe: `código de UF inválido (${String(uf).padStart(2, '0')})` };
  // Exceção histórica do TSE: em SP (01) e MG (02), resto 0 vira dígito 1.
  const ajustar = (resto) => {
    if (resto === 10) return 0;
    if (resto === 0 && (uf === 1 || uf === 2)) return 1;
    return resto;
  };
  let soma = 0;
  for (let i = 0; i < 8; i++) soma += d[i] * (i + 2);
  if (ajustar(soma % 11) !== d[10]) return { valido: false, detalhe: 'primeiro dígito verificador incorreto' };
  const soma2 = d[8] * 7 + d[9] * 8 + d[10] * 9;
  if (ajustar(soma2 % 11) !== d[11]) return { valido: false, detalhe: 'segundo dígito verificador incorreto' };
  return { valido: true, detalhe: `UF ${String(uf).padStart(2, '0')}` };
}

export function validarRenavam(v) {
  if (!soDigitos(v) || v.length < 9 || v.length > 11) {
    return { valido: false, detalhe: 'RENAVAM deve ter 9 a 11 dígitos' };
  }
  const cheio = v.padStart(11, '0');
  const d = [...cheio].map(Number);
  const base = d.slice(0, 10).reverse();
  const pesos = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3];
  let soma = 0;
  for (let i = 0; i < 10; i++) soma += base[i] * pesos[i];
  let dv = 11 - (soma % 11);
  if (dv >= 10) dv = 0;
  if (dv !== d[10]) return { valido: false, detalhe: 'dígito verificador incorreto' };
  return { valido: true, detalhe: '' };
}

/** Códigos IBGE de UF válidos numa chave de acesso NF-e/CT-e. */
const UFS_IBGE = new Set([
  11, 12, 13, 14, 15, 16, 17, 21, 22, 23, 24, 25, 26, 27, 28, 29,
  31, 32, 33, 35, 41, 42, 43, 50, 51, 52, 53,
]);

export function validarNfe(v) {
  if (!soDigitos(v) || v.length !== 44) return { valido: false, detalhe: 'chave de acesso deve ter 44 dígitos' };
  const uf = Number(v.slice(0, 2));
  if (!UFS_IBGE.has(uf)) return { valido: false, detalhe: `código de UF inválido (${v.slice(0, 2)})` };
  const mes = Number(v.slice(4, 6));
  if (mes < 1 || mes > 12) return { valido: false, detalhe: `mês de emissão inválido (${v.slice(4, 6)})` };
  // DV módulo 11 com pesos 2..9 aplicados da direita para a esquerda sobre os 43 primeiros.
  let soma = 0;
  let peso = 2;
  for (let i = 42; i >= 0; i--) {
    soma += Number(v[i]) * peso;
    peso = peso === 9 ? 2 : peso + 1;
  }
  const resto = soma % 11;
  const dv = resto < 2 ? 0 : 11 - resto;
  if (dv !== Number(v[43])) return { valido: false, detalhe: 'dígito verificador incorreto' };
  const modelo = v.slice(20, 22);
  return { valido: true, detalhe: `UF ${v.slice(0, 2)}, emissão 20${v.slice(2, 4)}-${v.slice(4, 6)}, modelo ${modelo}` };
}

export function validarCnj(v) {
  // Numeração única CNJ (Res. 65/2008): NNNNNNN-DD.AAAA.J.TR.OOOO — DV módulo 97 (ISO 7064).
  if (!soDigitos(v) || v.length !== 20) return { valido: false, detalhe: 'número CNJ deve ter 20 dígitos' };
  const seq = v.slice(0, 7);
  const dd = v.slice(7, 9);
  const resto = v.slice(9); // AAAA J TR OOOO
  const dv = 98n - ((BigInt(seq + resto) * 100n) % 97n);
  if (String(dv).padStart(2, '0') !== dd) return { valido: false, detalhe: 'dígito verificador incorreto' };
  const ano = v.slice(9, 13);
  const j = v.slice(13, 14);
  return { valido: true, detalhe: `ano ${ano}, segmento ${j}, tribunal ${v.slice(14, 16)}` };
}

export const VALIDADORES = {
  cpf: validarCpf,
  cnpj: validarCnpj,
  pis: validarPis,
  titulo: validarTitulo,
  renavam: validarRenavam,
  nfe: validarNfe,
  cnj: validarCnj,
};

/**
 * Modo auto: detecta o tipo pelo comprimento/estrutura do valor limpo. Comprimentos
 * ambíguos (11 dígitos: CPF, PIS ou RENAVAM) testam todos os candidatos e reportam
 * quais validam.
 */
export function validarAuto(v) {
  if (/^[0-9A-Z]{12}\d{2}$/.test(v) && !soDigitos(v)) return resultado('cnpj', v);
  if (!soDigitos(v)) return { tipo: 'desconhecido', valido: false, detalhe: 'formato não reconhecido' };
  switch (v.length) {
    case 44: return resultado('nfe', v);
    case 20: return resultado('cnj', v);
    case 14: return resultado('cnpj', v);
    case 12: return resultado('titulo', v);
    case 11: {
      const candidatos = ['cpf', 'pis', 'renavam'].filter((t) => VALIDADORES[t](v).valido);
      if (candidatos.length === 0) {
        return { tipo: 'desconhecido', valido: false, detalhe: 'inválido como CPF, PIS e RENAVAM' };
      }
      const tipo = candidatos[0];
      const { detalhe } = VALIDADORES[tipo](v);
      const nota = candidatos.length > 1 ? `também válido como ${candidatos.slice(1).join(', ').toUpperCase()}` : '';
      return { tipo, valido: true, detalhe: [detalhe, nota].filter(Boolean).join('; ') };
    }
    case 9:
    case 10: return resultado('renavam', v);
    default:
      return { tipo: 'desconhecido', valido: false, detalhe: `comprimento ${v.length} não corresponde a nenhum identificador conhecido` };
  }
}

function resultado(tipo, v) {
  const { valido, detalhe } = VALIDADORES[tipo](v);
  return { tipo, valido, detalhe };
}

/** Valida uma lista de valores; devolve uma linha por valor. */
export function validarLote(valores, tipo = 'auto') {
  return valores.map((original) => {
    const limpo = limpar(original);
    const r = tipo === 'auto' ? validarAuto(limpo) : { tipo, ...VALIDADORES[tipo](limpo) };
    return { valor: String(original), valor_limpo: limpo, tipo: r.tipo, valido: r.valido, detalhe: r.detalhe };
  });
}

/* ── protocolo subprocess ── */

function readStdin() {
  const chunks = [];
  const buf = Buffer.alloc(65536);
  for (;;) {
    let n;
    try {
      n = readSync(0, buf, 0, buf.length, null);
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

function main() {
  let input;
  try {
    input = JSON.parse(readStdin());
  } catch {
    fail('Entrada inválida: o harness deve enviar JSON via stdin.');
  }
  const args = input.arguments ?? {};
  const valores = Array.isArray(args.valores) ? args.valores : null;
  if (!valores || valores.length === 0) fail('Informe ao menos um valor em "valores".');
  if (valores.length > 10_000) fail('Máximo de 10.000 valores por chamada.');
  const tipo = args.tipo ?? 'auto';
  if (tipo !== 'auto' && !VALIDADORES[tipo]) fail(`Tipo desconhecido: "${tipo}".`);

  const linhas = validarLote(valores, tipo);
  const validos = linhas.filter((l) => l.valido).length;

  const rotulo = { cpf: 'CPF', cnpj: 'CNPJ', pis: 'PIS/NIT', titulo: 'título de eleitor', renavam: 'RENAVAM', nfe: 'chave NF-e', cnj: 'número CNJ', desconhecido: 'desconhecido' };
  const resumoLinhas = linhas
    .map((l) => `- ${l.valor} → ${l.valido ? 'VÁLIDO' : 'INVÁLIDO'} (${rotulo[l.tipo] ?? l.tipo}${l.detalhe ? `: ${l.detalhe}` : ''})`);
  const AMOSTRA = 50;
  const model_text = [
    `Validação de ${linhas.length} identificador(es): ${validos} válido(s), ${linhas.length - validos} inválido(s).`,
    '',
    ...resumoLinhas.slice(0, AMOSTRA),
    ...(linhas.length > AMOSTRA ? [`… e mais ${linhas.length - AMOSTRA} linha(s) — resultado completo no artefato.`] : []),
  ].join('\n');

  const artifact = {
    kind: 'data_table',
    artifact_id: `art_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`,
    columns: [
      { name: 'valor', type: 'VARCHAR' },
      { name: 'valor_limpo', type: 'VARCHAR' },
      { name: 'tipo', type: 'VARCHAR' },
      { name: 'valido', type: 'BOOLEAN' },
      { name: 'detalhe', type: 'VARCHAR' },
    ],
    rows: linhas.map((l) => [l.valor, l.valor_limpo, l.tipo, l.valido, l.detalhe]),
    total_rows: linhas.length,
    truncated: false,
    sql: '',
    source_ids: [],
  };

  process.stdout.write(JSON.stringify({ model_text, artifact }));
}

// Executa só quando chamado diretamente (o teste importa os validadores sem rodar main).
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main();
}
