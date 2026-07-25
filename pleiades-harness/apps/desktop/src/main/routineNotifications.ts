/**
 * Notificações do SO para rotinas (F6 fase 3 — metade "notificações"; o relatório
 * semanal da mesma fase segue fora de escopo até haver uso que o justifique).
 *
 * Regra central: **só run agendado notifica**. O disparo imediato acontece com o
 * usuário diante da tela acompanhando o progresso — notificar ali é ruído. O caso
 * que a spec pede é o outro, o run das 02:00 que ninguém acompanhou
 * (`docs/feature-f6-automacoes.md` §8, fase 3).
 *
 * Não há interruptor no app: silenciar notificações é competência do SO, que já
 * oferece isso por aplicativo (e com Foco/Do Not Disturb, que respeitamos de graça
 * ao usar a API nativa).
 */
import { BrowserWindow, Notification } from 'electron';
import type { BatchRun } from '@pleiades/contracts';

/** O que aconteceu com o run. Cada variante carrega só o que o texto precisa. */
export type RoutineNotice =
  | { kind: 'finished'; failed: number; summary: string }
  | { kind: 'waiting_approval'; inputRef: string };

/**
 * Só runs agendados (`schedule.kind === 'at'`) notificam — ver o cabeçalho.
 * Separado da emissão para poder ser testado sem Electron.
 */
export function shouldNotifyRun(run: Pick<BatchRun, 'schedule'>): boolean {
  return run.schedule.kind === 'at';
}

/** Título e corpo da notificação, em pt-BR como o resto da UI. */
export function noticeText(routineName: string, notice: RoutineNotice): { title: string; body: string } {
  if (notice.kind === 'waiting_approval') {
    return {
      title: `Rotina "${routineName}" aguarda aprovação`,
      body: `A execução parou num gate durante ${notice.inputRef}. Abra o PLEIADES para decidir e retomar o lote.`,
    };
  }
  return {
    title:
      notice.failed > 0
        ? `Rotina "${routineName}" concluída com erros`
        : `Rotina "${routineName}" concluída`,
    body: notice.summary,
  };
}

/**
 * Emite a notificação. Nunca lança: notificar é conveniência e não pode derrubar
 * a finalização de um run (mesma postura do resumo sintético em `realBackend`).
 */
export function notifyRoutine(routineName: string, notice: RoutineNotice): void {
  try {
    if (!Notification.isSupported()) return;
    const { title, body } = noticeText(routineName, notice);
    const n = new Notification({ title, body });
    n.on('click', () => {
      const win = BrowserWindow.getAllWindows()[0];
      if (!win || win.isDestroyed()) return;
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
    });
    n.show();
  } catch {
    /* SO sem suporte, permissão negada, etc. — silencioso por design */
  }
}
