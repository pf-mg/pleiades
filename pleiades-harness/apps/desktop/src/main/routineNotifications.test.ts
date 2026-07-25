import { describe, expect, it } from 'vitest';
import { noticeText, shouldNotifyRun } from './routineNotifications';

describe('shouldNotifyRun', () => {
  it('notifica run agendado — ninguém está olhando a tela', () => {
    expect(shouldNotifyRun({ schedule: { kind: 'at', start_at: '2026-07-26T02:00:00.000Z', run_on_next_launch: 'run' } })).toBe(true);
  });

  it('não notifica disparo imediato — o usuário acompanha o progresso na UI', () => {
    expect(shouldNotifyRun({ schedule: { kind: 'now' } })).toBe(false);
  });
});

describe('noticeText', () => {
  it('distingue conclusão limpa de conclusão com erros', () => {
    const limpo = noticeText('classificar documentos', { kind: 'finished', failed: 0, summary: '3 ok' });
    expect(limpo.title).toBe('Rotina "classificar documentos" concluída');
    expect(limpo.body).toBe('3 ok');

    const comErro = noticeText('classificar documentos', {
      kind: 'finished',
      failed: 1,
      summary: '2 ok · 1 erro(s)',
    });
    expect(comErro.title).toBe('Rotina "classificar documentos" concluída com erros');
    expect(comErro.body).toBe('2 ok · 1 erro(s)');
  });

  it('no gate, diz o que aconteceu e o que fazer', () => {
    const t = noticeText('extrair entidades', { kind: 'waiting_approval', inputRef: 'laudo-07.pdf' });
    expect(t.title).toBe('Rotina "extrair entidades" aguarda aprovação');
    expect(t.body).toContain('laudo-07.pdf');
    expect(t.body).toContain('retomar');
  });
});
