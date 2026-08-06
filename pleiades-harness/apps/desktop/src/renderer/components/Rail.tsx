import { useEffect, useRef, useState } from 'react';
import { Bot, BookOpen, CircleHelp, ListChecks, MessagesSquare, Moon, Puzzle, Server, Settings, Sun } from 'lucide-react';
import { useApp, type View } from '../store';
import { APP_EYEBROW } from '@shared/brand';

// Navegação principal (topo). Nodo — serviços, modelos e atividade em abas — fica no rodapé.
const NAV_TOP: { view: View; label: string; Icon: typeof MessagesSquare }[] = [
  { view: 'conversa', label: 'Conversas', Icon: MessagesSquare },
  { view: 'assistentes', label: 'Assistentes', Icon: Bot },
  { view: 'prompts', label: 'Prompts', Icon: BookOpen },
  { view: 'rotinas', label: 'Rotinas', Icon: ListChecks },
  { view: 'skills', label: 'Skills', Icon: Puzzle },
];

// Rótulo do atalho da Ajuda, para bater com o accelerator registrado em docsHost.ts.
// `navigator.platform` está deprecado; o userAgent do Chromium é estável para isto.
const HELP_SHORTCUT = navigator.userAgent.includes('Macintosh') ? '⌘?' : 'F1';

export function Rail(): JSX.Element {
  const { view, setView, pendingApprovals } = useApp();
  const openDocs = useOpenDocs();

  const navButton = ({ view: v, label, Icon }: { view: View; label: string; Icon: typeof MessagesSquare }): JSX.Element => (
    <button
      key={v}
      className="rail-btn no-drag"
      data-active={view === v}
      onClick={() => setView(v)}
      title={label}
      aria-label={label}
    >
      <Icon size={19} strokeWidth={1.9} />
      {v === 'conversa' && pendingApprovals > 0 && <span className="rail-badge">{pendingApprovals}</span>}
    </button>
  );

  return (
    <nav className="rail drag" aria-label="Navegação principal">
      <AppMenu />
      {NAV_TOP.map(navButton)}
      <div className="spacer" />
      {navButton({ view: 'nodo', label: 'Nodo', Icon: Server })}
      {/* A documentação fica no rail, e não no menu do glifo: numa ferramenta usada em oficina
          ela é procurada com pressa, por quem ainda não conhece a interface. O atalho no tooltip
          é a única pista visível de que ele existe. */}
      <button
        className="rail-btn no-drag"
        onClick={() => void openDocs()}
        title={`Documentação (${HELP_SHORTCUT})`}
        aria-label="Abrir a documentação"
      >
        <CircleHelp size={19} strokeWidth={1.9} />
      </button>
      {navButton({ view: 'config', label: 'Configurações', Icon: Settings })}
    </nav>
  );
}

/**
 * Abre a documentação numa janela própria — por isso não é uma View.
 *
 * Funciona mesmo sem bridge para que o preview:web (revisão de design no navegador) exercite
 * o rail completo; lá o clique explica por que não abre.
 */
function useOpenDocs(): () => Promise<void> {
  const { showToast } = useApp();
  return async (): Promise<void> => {
    const bridge = window.pleiades;
    if (!bridge?.openDocs) {
      showToast('A documentação abre no aplicativo.');
      return;
    }
    const res = await bridge.openDocs();
    // Em dev é comum a documentação ainda não ter sido gerada. Toast em vez de alert:
    // é aviso, não erro do usuário, e o rail é discreto por natureza.
    if (!res.ok) showToast(res.error ?? 'Não foi possível abrir a documentação.');
  };
}

/**
 * Menu do glifo "P". Guarda o tema — a única coisa no rail que nunca foi navegação, e sim uma
 * ação. É o lugar natural para o que for do aplicativo inteiro (sobre, versão) sem fazer o
 * rodapé do rail crescer de novo.
 */
function AppMenu(): JSX.Element {
  const { theme, setTheme } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const dark = theme === 'dark';

  return (
    <div className="rail-menu no-drag" ref={ref}>
      <button
        className="glyph"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`${APP_EYEBROW} — menu do aplicativo`}
        title={APP_EYEBROW}
        onClick={() => setOpen((o) => !o)}
      >
        P
      </button>
      {open && (
        <div className="popover rail-menu-popover" role="menu">
          <button
            className="model-opt"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              setTheme(dark ? 'light' : 'dark');
            }}
          >
            {dark ? <Sun size={13} /> : <Moon size={13} />}
            {dark ? 'Tema claro' : 'Tema escuro'}
          </button>
        </div>
      )}
    </div>
  );
}
