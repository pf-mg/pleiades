import type { InferencePath } from '@pleiades/contracts';

/** Compact pt-BR relative time, right-aligned in the sidebar (§12.3). */
export function relativeTime(iso: string): string {
  const diff = Date.now() - Date.parse(iso);
  const min = Math.round(diff / 60000);
  if (min < 1) return 'agora';
  if (min < 60) return `${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `${h} h`;
  const d = Math.round(h / 24);
  if (d < 7) return `${d} d`;
  return new Date(iso).toLocaleDateString('pt-BR', { day: '2-digit', month: 'short' });
}

/** Compact pt-BR timestamp for chat messages: "14:32" (hoje), "20 mai 14:32", "20/05/25 14:32". */
export function messageTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const now = new Date();
  const time = date.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  const sameDay =
    date.getDate() === now.getDate() &&
    date.getMonth() === now.getMonth() &&
    date.getFullYear() === now.getFullYear();
  if (sameDay) return time;
  if (date.getFullYear() === now.getFullYear()) {
    const day = date.toLocaleDateString('pt-BR', { day: '2-digit', month: 'short' }).replace('.', '');
    return `${day} ${time}`;
  }
  return `${date.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit', year: '2-digit' })} ${time}`;
}

/** Full pt-BR timestamp shown on hover: "20/05/25 14:32". */
export function fullTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const day = date.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit', year: '2-digit' });
  const time = date.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  return `${day} ${time}`;
}

export function fileSize(bytes: number | null | undefined): string {
  if (bytes == null) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const PATH_LABEL: Record<InferencePath, string> = {
  local_only: 'Local direto',
  pleiades_server: 'PLEIADES Server',
  openshift_ai: 'OpenShift AI',
  pi_provider: 'Provedor Pi',
};

export const PATH_IMPLICATION: Record<InferencePath, string> = {
  local_only: 'Offline · transmite tokens · fora da governança central',
  pleiades_server: 'Interno governado · sem streaming no MVP · requer servidor',
  openshift_ai: 'Interno institucional · sem streaming no MVP · requer endpoint',
  pi_provider: 'Externo (assinatura) · transmite tokens · fora da governança',
};

export function pathClass(path: InferencePath): string {
  return `path-${path}`;
}
