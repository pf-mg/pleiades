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
