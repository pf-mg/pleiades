/**
 * Regressão do diagnóstico do Pi.
 *
 * Observado em campo (2026-08-05): `~/.pleiades/pi-harness.log` com 238MB, dos quais 96%
 * eram o dump linha-a-linha do stdout — texto integral do assistente e blobs de reasoning,
 * em claro, sem rotação e sem expiração. As ~420 linhas que realmente diagnosticam ficavam
 * enterradas em 194.449 linhas de deltas de token.
 */
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { describeStreamLine, rotatePiLogIfLarge } from './piHarness';

vi.mock('electron', () => ({ app: { getAppPath: () => '/tmp/pleiades-test-app' } }));

let dir: string;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'pleiades-log-'));
});

afterEach(() => {
  rmSync(dir, { recursive: true, force: true });
});

/** Linha real do stream, com o conteúdo que não pode vazar para o log. */
const SEGREDO = 'nome do investigado na perícia';
const REASONING = 'gAAAAABqckL3NpWG5nRTYkMsMarws1w53T_e6_vX9kj9UD0XypEk3xbTlemA';
const MESSAGE_UPDATE = JSON.stringify({
  type: 'message_update',
  assistantMessageEvent: {
    type: 'text_delta',
    contentIndex: 1,
    delta: SEGREDO,
    partial: {
      role: 'assistant',
      content: [{ type: 'thinking', thinking: SEGREDO, thinkingSignature: REASONING }],
    },
  },
});

describe('describeStreamLine — forma do evento, nunca o conteúdo', () => {
  it('não deixa vazar texto do assistente nem blobs de reasoning', () => {
    const described = describeStreamLine(MESSAGE_UPDATE);

    expect(described).not.toContain(SEGREDO);
    expect(described).not.toContain(REASONING);
  });

  it('preserva o que serve para depurar a sequência do turno', () => {
    const described = describeStreamLine(MESSAGE_UPDATE);

    expect(described).toContain('type=message_update');
    expect(described).toContain('event=text_delta');
    expect(described).toContain('contentIndex=1');
    // Tamanho do delta em vez do delta: dá para reconstruir o volume do stream sem o texto.
    expect(described).toContain(`deltaChars=${SEGREDO.length}`);
  });

  it('mantém nome e id de ferramenta — estrutura, não conteúdo', () => {
    const described = describeStreamLine(
      JSON.stringify({
        type: 'tool_execution_end',
        toolName: 'read_file',
        toolCallId: 'call_42',
        isError: true,
        args: { path: `/casos/${SEGREDO}.pdf` },
      }),
    );

    expect(described).toContain('toolName=read_file');
    expect(described).toContain('toolCallId=call_42');
    expect(described).toContain('isError=true');
    expect(described).not.toContain(SEGREDO);
  });

  it('degrada sem quebrar em linha não-JSON', () => {
    expect(describeStreamLine('não é json {{{')).toContain('não-JSON');
  });

  it('é compacto: o dump cru é ordens de grandeza maior', () => {
    // O caso real: ~1.2KB por linha × 194k linhas. A forma cabe em dezenas de bytes.
    expect(describeStreamLine(MESSAGE_UPDATE).length).toBeLessThan(120);
    expect(MESSAGE_UPDATE.length).toBeGreaterThan(300);
  });
});

describe('rotatePiLogIfLarge — teto de tamanho do log', () => {
  /** A checagem é amostrada; algumas centenas de chamadas garantem que ela ocorra. */
  const forceCheck = (path: string): void => {
    for (let i = 0; i < 600; i++) rotatePiLogIfLarge(path);
  };

  it('rotaciona para .1 quando o log passa do teto', () => {
    const path = join(dir, 'pi-harness.log');
    writeFileSync(path, 'x'.repeat(6 * 1024 * 1024));

    forceCheck(path);

    // O original saiu do caminho; o app recria vazio na próxima escrita.
    expect(() => statSync(path)).toThrow();
    expect(statSync(`${path}.1`).size).toBe(6 * 1024 * 1024);
  });

  it('não rotaciona um log dentro do teto', () => {
    const path = join(dir, 'pi-harness.log');
    writeFileSync(path, 'pequeno');

    forceCheck(path);

    expect(readFileSync(path, 'utf8')).toBe('pequeno');
    expect(() => statSync(`${path}.1`)).toThrow();
  });

  it('guarda uma geração: a rotação seguinte sobrescreve a anterior', () => {
    const path = join(dir, 'pi-harness.log');
    writeFileSync(`${path}.1`, 'geração antiga');
    writeFileSync(path, 'y'.repeat(6 * 1024 * 1024));

    forceCheck(path);

    expect(statSync(`${path}.1`).size).toBe(6 * 1024 * 1024);
  });

  it('não quebra quando o log ainda não existe', () => {
    expect(() => forceCheck(join(dir, 'ausente.log'))).not.toThrow();
  });
});
