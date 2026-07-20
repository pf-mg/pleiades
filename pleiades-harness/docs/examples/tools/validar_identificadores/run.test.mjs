import { describe, expect, it } from 'vitest';
import {
  limpar,
  validarAuto,
  validarCnj,
  validarCnpj,
  validarCpf,
  validarLote,
  validarNfe,
  validarPis,
  validarRenavam,
  validarTitulo,
} from './run.mjs';

describe('limpar', () => {
  it('remove pontuação e preserva letras (CNPJ alfanumérico)', () => {
    expect(limpar('529.982.247-25')).toBe('52998224725');
    expect(limpar('12.abc.345/01de-35')).toBe('12ABC34501DE35');
    expect(limpar(' 1234 5678 ')).toBe('12345678');
  });
});

describe('validarCpf', () => {
  it('aceita CPF válido', () => {
    expect(validarCpf('52998224725').valido).toBe(true);
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarCpf('52998224724').valido).toBe(false);
  });
  it('rejeita sequência repetida', () => {
    expect(validarCpf('11111111111').valido).toBe(false);
  });
  it('rejeita comprimento errado', () => {
    expect(validarCpf('5299822472').valido).toBe(false);
  });
});

describe('validarCnpj', () => {
  it('aceita CNPJ numérico válido', () => {
    expect(validarCnpj('11222333000181').valido).toBe(true);
  });
  it('aceita CNPJ alfanumérico válido (exemplo canônico da RFB)', () => {
    const r = validarCnpj('12ABC34501DE35');
    expect(r.valido).toBe(true);
    expect(r.detalhe).toContain('alfanumérico');
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarCnpj('11222333000182').valido).toBe(false);
    expect(validarCnpj('12ABC34501DE36').valido).toBe(false);
  });
  it('rejeita minúsculas não normalizadas e comprimento errado', () => {
    expect(validarCnpj('1122233300018').valido).toBe(false);
  });
});

describe('validarPis', () => {
  it('aceita PIS válido', () => {
    expect(validarPis('12345678900').valido).toBe(true);
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarPis('12345678901').valido).toBe(false);
  });
});

describe('validarTitulo', () => {
  it('aceita título válido (UF 01 — SP)', () => {
    expect(validarTitulo('123456780191').valido).toBe(true);
  });
  it('rejeita código de UF inválido', () => {
    expect(validarTitulo('123456782991').valido).toBe(false);
    expect(validarTitulo('123456782991').detalhe).toContain('UF');
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarTitulo('123456780192').valido).toBe(false);
  });
});

describe('validarRenavam', () => {
  it('aceita RENAVAM válido de 11 dígitos', () => {
    expect(validarRenavam('11111111116').valido).toBe(true);
  });
  it('aceita RENAVAM antigo (9–10 dígitos) completando com zeros à esquerda', () => {
    expect(validarRenavam('111111110').valido).toBe(true);
    expect(validarRenavam('00111111110').valido).toBe(true);
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarRenavam('11111111117').valido).toBe(false);
  });
});

describe('validarNfe', () => {
  const chave = '35240111222333000181550010000000011123456788';
  it('aceita chave de acesso válida e decompõe campos', () => {
    const r = validarNfe(chave);
    expect(r.valido).toBe(true);
    expect(r.detalhe).toContain('UF 35');
    expect(r.detalhe).toContain('modelo 55');
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarNfe(chave.slice(0, 43) + '9').valido).toBe(false);
  });
  it('rejeita UF e mês inválidos', () => {
    expect(validarNfe('99' + chave.slice(2)).detalhe).toContain('UF');
    expect(validarNfe(chave.slice(0, 4) + '13' + chave.slice(6)).detalhe).toContain('mês');
  });
});

describe('validarCnj', () => {
  it('aceita número CNJ válido', () => {
    expect(validarCnj('00013276420188260158').valido).toBe(true);
  });
  it('rejeita dígito verificador errado', () => {
    expect(validarCnj('00013276520188260158').valido).toBe(false);
  });
  it('rejeita comprimento errado', () => {
    expect(validarCnj('0001327642018826015').valido).toBe(false);
  });
});

describe('validarAuto', () => {
  it('detecta pelo comprimento: NF-e, CNJ, CNPJ, título', () => {
    expect(validarAuto('35240111222333000181550010000000011123456788').tipo).toBe('nfe');
    expect(validarAuto('00013276420188260158').tipo).toBe('cnj');
    expect(validarAuto('11222333000181').tipo).toBe('cnpj');
    expect(validarAuto('123456780191').tipo).toBe('titulo');
  });
  it('detecta CNPJ alfanumérico mesmo sem comprimento numérico', () => {
    expect(validarAuto('12ABC34501DE35')).toMatchObject({ tipo: 'cnpj', valido: true });
  });
  it('com 11 dígitos testa CPF, PIS e RENAVAM e reporta ambiguidade', () => {
    expect(validarAuto('52998224725')).toMatchObject({ tipo: 'cpf', valido: true });
    const r = validarAuto('12345678900'); // válido como PIS e RENAVAM, não como CPF
    expect(r.tipo).toBe('pis');
    expect(r.valido).toBe(true);
    expect(r.detalhe).toContain('RENAVAM');
  });
  it('com 11 dígitos inválidos em todos os candidatos, reporta desconhecido', () => {
    expect(validarAuto('52998224724')).toMatchObject({ tipo: 'desconhecido', valido: false });
  });
  it('rejeita formato não reconhecido', () => {
    expect(validarAuto('ABC').valido).toBe(false);
    expect(validarAuto('123').valido).toBe(false);
  });
});

describe('validarLote', () => {
  it('limpa a formatação e devolve uma linha por valor', () => {
    const linhas = validarLote(['529.982.247-25', '11.222.333/0001-81', 'xx'], 'auto');
    expect(linhas).toHaveLength(3);
    expect(linhas[0]).toMatchObject({ valor: '529.982.247-25', valor_limpo: '52998224725', tipo: 'cpf', valido: true });
    expect(linhas[1]).toMatchObject({ tipo: 'cnpj', valido: true });
    expect(linhas[2].valido).toBe(false);
  });
  it('respeita o tipo explícito em vez do auto', () => {
    const [linha] = validarLote(['12345678900'], 'cpf');
    expect(linha).toMatchObject({ tipo: 'cpf', valido: false });
  });
});
