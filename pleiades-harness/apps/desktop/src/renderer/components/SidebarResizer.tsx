import { useEffect, useRef, useState } from 'react';

/**
 * Alça de redimensionamento da coluna de navegação (projetos/conversas).
 *
 * A largura vive na variável CSS --sidebar-w no <html>, e não em estado repassado por props:
 * quem consome é a `grid-template-columns` de `.app` (ver app.css), então uma variável CSS
 * evita re-render da árvore inteira a cada pixel arrastado. O rodapé de status
 * (.sidebar-foot) é filho da própria .sidebar, então acompanha a largura sem nada extra.
 */

const KEY = 'pleiades.sidebar_w';

export const SIDEBAR_MIN = 220;
export const SIDEBAR_MAX = 560;
export const SIDEBAR_DEFAULT = 284;

/** largura do rail de ícones (primeira coluna de `.app`) */
const RAIL_W = 58;
/** o que a conversa exige para continuar legível — o teto encolhe em janelas estreitas */
const CONVO_MIN = 420;

const maxWidth = (): number =>
  Math.max(SIDEBAR_MIN, Math.min(SIDEBAR_MAX, window.innerWidth - RAIL_W - CONVO_MIN));

const clamp = (px: number): number => Math.min(maxWidth(), Math.max(SIDEBAR_MIN, Math.round(px)));

function readStored(): number {
  try {
    const px = Number.parseInt(localStorage.getItem(KEY) ?? '', 10);
    return Number.isFinite(px) ? clamp(px) : SIDEBAR_DEFAULT;
  } catch {
    return SIDEBAR_DEFAULT;
  }
}

export function SidebarResizer(): JSX.Element {
  const [width, setWidth] = useState(readStored);
  const widthRef = useRef(width);

  const apply = (px: number): void => {
    widthRef.current = px;
    document.documentElement.style.setProperty('--sidebar-w', `${px}px`);
    setWidth(px);
  };

  const persist = (): void => {
    try {
      localStorage.setItem(KEY, String(widthRef.current));
    } catch {
      /* preferência não crítica */
    }
  };

  // Publica a largura inicial e reaplica o teto quando a janela encolhe. O valor gravado
  // não é reescrito nesse caso: ao voltar a uma janela larga, a preferência do usuário volta.
  useEffect(() => {
    apply(clamp(widthRef.current));
    const onResize = (): void => {
      const next = clamp(Math.max(widthRef.current, readStored()));
      if (next !== widthRef.current) apply(next);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const onPointerDown = (event: React.PointerEvent<HTMLDivElement>): void => {
    if (event.button !== 0) return;
    event.preventDefault();
    const handle = event.currentTarget;
    const startX = event.clientX;
    const startWidth = widthRef.current;
    handle.setPointerCapture(event.pointerId);
    document.body.classList.add('col-resizing');

    const onMove = (ev: PointerEvent): void => apply(clamp(startWidth + ev.clientX - startX));
    const onUp = (): void => {
      handle.removeEventListener('pointermove', onMove);
      handle.removeEventListener('pointerup', onUp);
      handle.removeEventListener('pointercancel', onUp);
      document.body.classList.remove('col-resizing');
      persist();
    };

    handle.addEventListener('pointermove', onMove);
    handle.addEventListener('pointerup', onUp);
    handle.addEventListener('pointercancel', onUp);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>): void => {
    const step = event.shiftKey ? 32 : 8;
    if (event.key === 'ArrowLeft') apply(clamp(widthRef.current - step));
    else if (event.key === 'ArrowRight') apply(clamp(widthRef.current + step));
    else if (event.key === 'Home') apply(clamp(SIDEBAR_DEFAULT));
    else return;
    event.preventDefault();
    persist();
  };

  const reset = (): void => {
    apply(clamp(SIDEBAR_DEFAULT));
    persist();
  };

  return (
    <div
      className="sidebar-resizer no-drag"
      role="separator"
      aria-orientation="vertical"
      aria-label="Redimensionar o navegador de projetos e conversas"
      aria-valuenow={width}
      aria-valuemin={SIDEBAR_MIN}
      aria-valuemax={maxWidth()}
      tabIndex={0}
      title="Arraste para redimensionar · duplo clique para o padrão"
      onPointerDown={onPointerDown}
      onDoubleClick={reset}
      onKeyDown={onKeyDown}
    />
  );
}
