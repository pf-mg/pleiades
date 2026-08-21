import { modeForZone, zoneOf, zoneOfPath } from '@pleiades/contracts';
import type { InferenceMode, InferencePath, ModelEndpoint, ModelProvider, SecrecyProfile, Session, TrustZone } from '@pleiades/contracts';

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

/** Compact duration between two ISO timestamps: "0,8 s", "12 s", "1 min 5 s", "1 h 2 min". */
export function durationBetween(startIso: string, endIso: string): string {
  const ms = Date.parse(endIso) - Date.parse(startIso);
  if (Number.isNaN(ms) || ms < 0) return '';
  const s = ms / 1000;
  if (s < 10) return `${s.toFixed(1).replace('.', ',')} s`;
  if (s < 60) return `${Math.round(s)} s`;
  const min = Math.floor(s / 60);
  if (min < 60) {
    const rest = Math.round(s % 60);
    return rest > 0 ? `${min} min ${rest} s` : `${min} min`;
  }
  const h = Math.floor(min / 60);
  const restMin = min % 60;
  return restMin > 0 ? `${h} h ${restMin} min` : `${h} h`;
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
  pi_provider: 'Provedor Pi',
  openai_compat: 'Servidor OpenAI-compat',
};

/**
 * F16: a implicação de custódia de `openai_compat` depende da ZONA declarada do provedor, não
 * da rota — por isso a entrada aqui é genérica. Para o texto exato mostre `ZONE_IMPLICATION`
 * com `zoneOf(endpoint)`.
 */
export const PATH_IMPLICATION: Record<InferencePath, string> = {
  local_only: 'Offline · transmite tokens · fora da governança central',
  pleiades_server: 'Interno governado · sem streaming no MVP · requer servidor',
  pi_provider: 'Externo (assinatura) · transmite tokens · fora da governança',
  openai_compat: 'Servidor configurado por você · custódia conforme a zona declarada',
};

/**
 * F16 §8.1 — o que cada custódia significa para o usuário, em termos de CONTROLE e não de
 * rede. Este é o texto que torna a declaração de zona uma escolha informada.
 */
export const ZONE_LABEL: Record<TrustZone, string> = {
  machine: 'Só esta máquina',
  institutional: 'Institucional interno',
  external: 'Externo',
};

export const ZONE_IMPLICATION: Record<TrustZone, string> = {
  machine: 'O conteúdo não trafega em rede — não sai desta máquina.',
  institutional:
    'Máquina sob controle institucional, fora do seu domínio físico. O conteúdo trafega na rede e repousa numa máquina que não é a sua.',
  external:
    'Sem controle institucional algum. Pode estar em outro país, sob outra jurisdição.',
};

/**
 * Classe portadora da cor da CUSTÓDIA. É esta que colore pílulas, carimbos e itens do
 * seletor de modelo — não a rota.
 *
 * A distinção importa porque o usuário não decide por tecnologia, decide pela pergunta "o
 * dado sai daqui?". Colorir pela rota ainda dava a resposta certa por acaso em três das
 * quatro rotas; em `openai_compat` dava a resposta ERRADA, porque a rota é a mesma para um
 * servidor da instituição e para um serviço em outra jurisdição — só a zona declarada
 * separa os dois, e a cor dizia "institucional" para ambos.
 *
 * Zona desconhecida vira `zone-unknown` (cinza) em vez de cair num palpite: um servidor sem
 * custódia declarada é exatamente o caso em que afirmar cor seria mentir.
 */
export function zoneClass(zone: TrustZone | null | undefined): string {
  return zone ? `zone-${zone}` : 'zone-unknown';
}

/**
 * Custódia efetiva de uma conversa. As rotas fixas já a determinam; `openai_compat` não,
 * então é preciso achar o endpoint pelo model_id para ler a zona declarada.
 */
export function zoneOfSession(
  session: Pick<Session, 'inference_path' | 'model'>,
  models: ModelEndpoint[],
): TrustZone | null {
  const fromPath = zoneOfPath(session.inference_path);
  if (fromPath) return fromPath;
  const endpoint = models.find((m) => m.model_id === session.model);
  return endpoint ? zoneOf(endpoint) : null;
}

/**
 * Modo de política de inferência implicado por cada provedor.
 *
 * F16 §8.3: para `openai_compatible` o provedor NÃO determina o modo — a custódia é
 * declarada por servidor, então o mesmo provedor pode ser institucional ou externo. A
 * entrada abaixo é o piso conservador (o mais restritivo); use `modeForEndpoint`, que lê a
 * zona, sempre que houver o endpoint em mãos.
 */
export const MODE_BY_PROVIDER: Record<ModelProvider, InferenceMode> = {
  local: 'local_only',
  pleiades_server: 'pleiades_server_allowed',
  pi_authenticated_provider: 'pi_authenticated_providers_allowed',
  openai_compatible: 'local_only',
  future_provider: 'pi_authenticated_providers_allowed',
};

/**
 * Modo implicado por um endpoint concreto — a forma correta a partir da F16, porque só o
 * endpoint conhece a custódia declarada. Cai no mapa por provedor quando a zona é
 * indeterminada (endpoint inconsistente), o que mantém o comportamento fail-closed.
 */
export function modeForEndpoint(endpoint: ModelEndpoint): InferenceMode {
  const zone = zoneOf(endpoint);
  return zone ? modeForZone(zone) : MODE_BY_PROVIDER[endpoint.provider];
}

export const SECRECY_LABEL: Record<SecrecyProfile, string> = {
  local_strict: 'Sigilo máximo · só local',
  institutional_internal: 'Institucional interno',
  pi_subscriptions_allowed: 'Assinaturas externas permitidas',
  mixed_controlled: 'Misto controlado',
};

/**
 * F4 §3.4 — heurística de "modelo fraco para SQL": < 20b de parâmetros (detectado no
 * model_id/display_name, ex. "qwen2.5:14b") ou contexto pequeno (< 8192 tokens). Cloud
 * models tipicamente não batem nenhum dos dois padrões e não disparam o aviso.
 */
export function isSmallModelForAnalysis(model: ModelEndpoint | null | undefined): boolean {
  if (!model) return false;
  const sizeMatch = `${model.model_id} ${model.display_name}`.match(/(\d+(?:\.\d+)?)\s*b\b/i);
  if (sizeMatch) {
    const billions = Number(sizeMatch[1]);
    if (Number.isFinite(billions) && billions < 20) return true;
  }
  if (model.context_window != null && model.context_window < 8192) return true;
  return false;
}

/**
 * Nome de cor gravado (personas F1, workspaces F19) → token do tema.
 *
 * O mapa é explícito, e não uma interpolação do nome dentro do `var()`, por dois motivos.
 * O primeiro é que estes nomes são DADO PERSISTIDO: uma persona salva como "green" continua
 * "green" no disco, independentemente de como o tema chame aquela cor hoje. O segundo é que
 * a forma interpolada já quebrou uma vez — a renomeação de tokens da identidade
 * "Observatório" não tinha como enxergar `var(--${color})`, e as cores de persona e de
 * workspace passaram a resolver vazio sem nenhum erro.
 *
 * Aponta para a paleta DECORATIVA (--tint-*), nunca para as matizes semânticas: a cor de um
 * avatar não pode competir em urgência com a cor de uma custódia ou de um bloqueio.
 */
const PALETTE_TOKEN: Record<string, string> = {
  violet: 'var(--tint-violet)',
  blue: 'var(--tint-blue)',
  green: 'var(--tint-green)',
  amber: 'var(--tint-amber)',
  terracotta: 'var(--tint-terracotta)',
  red: 'var(--tint-red)',
};

/** Cor da persona (F1) → var do tema. Nomes fora da paleta caem no violeta. */
export function personaColorVar(color: string): string {
  return PALETTE_TOKEN[color] ?? PALETTE_TOKEN.violet!;
}

/**
 * Cores oferecidas a um Workspace (F19). `slate` é o padrão e o primeiro da lista: um
 * ambiente sem cor escolhida deve parecer neutro, não parecer "roxo por omissão".
 */
export const WORKSPACE_COLORS = ['slate', 'violet', 'blue', 'green', 'amber', 'terracotta', 'red'] as const;

/** Cor do Workspace → var do tema. Fora da paleta (e no `slate`), cai no cinza do tema. */
export function workspaceColorVar(color: string): string {
  return PALETTE_TOKEN[color] ?? 'var(--muted)';
}

/** Nome de arquivo seguro a partir de um título (export JSON de templates/personas). */
export function slugify(value: string, fallback = 'export'): string {
  return (
    value
      .toLowerCase()
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '') || fallback
  );
}

/** Dispara o download de um JSON gerado client-side (export de templates/personas). */
export function downloadJson(filename: string, content: string): void {
  const blob = new Blob([content], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
