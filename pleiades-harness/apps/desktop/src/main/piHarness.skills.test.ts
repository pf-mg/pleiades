/**
 * F19 §7.3 — skills chegam ao Pi SEMPRE por caminho explícito.
 *
 * Esta é a única mudança de runtime da Fase 1c, e a de maior risco. Antes, uma conversa de
 * PROJETO sem persona não recebia `--no-skills`, e o Pi varria `<PI_CODING_AGENT_DIR>/skills`
 * sozinho. Com skills instaladas por Workspace (§7.1), aquela varredura é o único caminho
 * capaz de carregar a capacidade de outro ambiente.
 */
import { mkdtempSync, rmSync } from 'node:fs';
import { EventEmitter } from 'node:events';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { PassThrough } from 'node:stream';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import type { SendMessageInput, Session } from '@pleiades/contracts';
import { PiHarness, piArgs } from './piHarness';

// `piArgs` cria o session-dir do Pi; um `$HOME` temporário mantém o do usuário intocado.
const ORIGINAL_HOME = process.env.HOME;
let home: string;

beforeAll(() => {
  home = mkdtempSync(join(tmpdir(), 'pleiades-piargs-'));
  process.env.HOME = home;
});

afterAll(() => {
  process.env.HOME = ORIGINAL_HOME;
  rmSync(home, { recursive: true, force: true });
});

const session = (over: Partial<Session> = {}): Session =>
  ({
    session_id: 'ses_1',
    title: 'Conversa',
    project_id: 'proj_1',
    workspace_id: 'default',
    sandbox_id: null,
    persona_id: null,
    provider: 'local',
    model: '',
    inference_path: 'local_only',
    inference_policy: 'local_only',
    enabled_workflow_ids: [],
    enabled_skill_ids: [],
    enabled_tool_ids: [],
    created_at: '2026-01-01T00:00:00.000Z',
    updated_at: '2026-01-01T00:00:00.000Z',
    last_activity_at: '2026-01-01T00:00:00.000Z',
    storage_policy: 'clear',
    redaction_policy: 'off',
    continued_from_session_id: null,
    continued_to_session_id: null,
    ...over,
  }) as Session;

const input: SendMessageInput = { session_id: 'ses_1', content: 'oi', mentions: [] } as unknown as SendMessageInput;

/** Pastas passadas em `--skill`, na ordem. */
const skillFlags = (args: string[]): string[] =>
  args.flatMap((a, i) => (a === '--skill' ? [args[i + 1]!] : []));

describe('F19 §7.3 — carregamento explícito de skills', () => {
  it('desliga a descoberta automática em conversa de projeto sem persona', () => {
    // O caso que vazava: sem `--no-skills`, o Pi varre o disco e acha a skill de outro
    // Workspace. Nenhuma pasta é oferecida porque nada foi habilitado.
    const args = piArgs(session(), input, true, null);

    expect(args).toContain('--no-skills');
    expect(skillFlags(args)).toEqual([]);
  });

  it('desliga a descoberta também em conversa de projeto COM persona sem skills', () => {
    const args = piArgs(session(), input, true, { prompt: 'instruções', skillDirs: [] });

    expect(args).toContain('--no-skills');
    expect(args).toContain('--append-system-prompt');
    expect(skillFlags(args)).toEqual([]);
  });

  it('carrega exatamente as pastas habilitadas, e só elas', () => {
    const dirs = ['/ws/default/skills/alfa', '/ws/default/skills/beta'];
    const args = piArgs(session(), input, true, { prompt: '', skillDirs: dirs });

    expect(args).toContain('--no-skills');
    expect(skillFlags(args)).toEqual(dirs);
  });

  it('emite --no-skills uma única vez', () => {
    // Havia dois caminhos que empurravam a flag; duplicá-la não quebra o Pi, mas indicaria
    // que os caminhos voltaram a existir.
    const semSkills = piArgs(session(), input, false, null);
    const comSkills = piArgs(session(), input, false, { prompt: '', skillDirs: ['/ws/default/skills/alfa'] });

    expect(semSkills.filter((a) => a === '--no-skills')).toHaveLength(1);
    expect(comSkills.filter((a) => a === '--no-skills')).toHaveLength(1);
  });

  it('preserva o corte de ferramentas nativas da conversa avulsa', () => {
    // Comportamento anterior à F19, que não deve ter sido afetado pela reorganização.
    const semNada = piArgs(session({ project_id: null }), input, false, null);
    expect(semNada).toContain('--no-tools');
    expect(semNada).toContain('--no-context-files');

    // Com skills habilitadas, `read` entra para o modelo conseguir ler o SKILL.md.
    const comSkill = piArgs(session({ project_id: null }), input, false, {
      prompt: '',
      skillDirs: ['/ws/default/skills/alfa'],
    });
    expect(comSkill[comSkill.indexOf('--tools') + 1]).toBe('read');
  });

  it('libera somente read para wiki do Workspace em conversa avulsa', () => {
    const args = piArgs(session({ project_id: null }), input, false, {
      prompt: 'catálogo da wiki',
      skillDirs: [],
      allowRead: true,
    });

    expect(args).not.toContain('--no-tools');
    expect(args[args.indexOf('--tools') + 1]).toBe('read');
    expect(args.join(' ')).not.toContain('bash');
    expect(args.join(' ')).not.toContain('write');
    expect(args.join(' ')).not.toContain('edit');
  });

  it('não oferece pasta de outro Workspace', () => {
    // O store já filtra por Workspace (§6.3), então `skillDirs` chega com as do ambiente
    // ativo. Este teste trava a outra ponta: o que chega é o que vai, sem acréscimo.
    const doAtivo = ['/data/workspaces/cyber/skills/triage-pcap'];
    const args = piArgs(session({ workspace_id: 'cyber' }), input, true, { prompt: '', skillDirs: doAtivo });

    expect(skillFlags(args)).toEqual(doAtivo);
    expect(args.join(' ')).not.toContain('/data/workspaces/default/skills');
  });
});

describe('turno diferido para validar conhecimento', () => {
  it('acumula o texto sem emitir tokens, persistir ou concluir a mensagem', async () => {
    const events: { type: string; payload: unknown }[] = [];
    const pi = new PiHarness((_sessionId, type, payload) => events.push({ type, payload }));
    vi.spyOn(pi, 'available').mockResolvedValue(true);
    const child = new EventEmitter() as EventEmitter & {
      stdout: PassThrough;
      stderr: PassThrough;
      pid: number;
      kill: () => void;
    };
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    child.pid = 42;
    child.kill = () => undefined;
    (pi as unknown as { spawnPi: () => typeof child }).spawnPi = () => {
      queueMicrotask(() => {
        child.stdout.write('resposta ainda não validada\n');
        child.stdout.end();
        child.stderr.end();
        child.emit('close', 0);
      });
      return child;
    };
    const persist = vi.fn();

    const result = await pi.run(
      session({ project_id: null }),
      input,
      null,
      'msg_1',
      persist,
      { prompt: 'catálogo', skillDirs: [], allowRead: true },
      [],
      { deferAssistant: true },
    );

    expect(result).toEqual({ content: 'resposta ainda não validada', stopped: false });
    expect(persist).not.toHaveBeenCalled();
    expect(events.some((event) => event.type === 'token')).toBe(false);
    expect(events.some((event) => event.type === 'done')).toBe(false);
  });
});
