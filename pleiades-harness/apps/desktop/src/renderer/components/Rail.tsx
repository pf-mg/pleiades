import { Activity, BookOpen, Bot, Boxes, ListChecks, MessagesSquare, Moon, Puzzle, Server, Settings, Sun } from 'lucide-react';
import { useApp, type View } from '../store';
import { APP_EYEBROW } from '@shared/brand';

// Navegação principal (topo). Nodo e Atividade migraram para o rodapé (abaixo do tema).
const NAV_TOP: { view: View; label: string; Icon: typeof MessagesSquare }[] = [
  { view: 'conversa', label: 'Conversas', Icon: MessagesSquare },
  { view: 'assistentes', label: 'Assistentes', Icon: Bot },
  { view: 'prompts', label: 'Prompts', Icon: BookOpen },
  { view: 'rotinas', label: 'Rotinas', Icon: ListChecks },
  { view: 'modelos', label: 'Modelos', Icon: Boxes },
  { view: 'skills', label: 'Skills', Icon: Puzzle },
];

// Itens utilitários no rodapé, entre o tema e Configurações.
const NAV_BOTTOM: { view: View; label: string; Icon: typeof MessagesSquare }[] = [
  { view: 'nodo', label: 'Nodo', Icon: Server },
  { view: 'atividade', label: 'Atividade', Icon: Activity },
];

export function Rail(): JSX.Element {
  const { view, setView, theme, setTheme, pendingApprovals } = useApp();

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
      <div className="glyph no-drag" title={APP_EYEBROW}>
        P
      </div>
      {NAV_TOP.map(navButton)}
      <div className="spacer" />
      <button
        className="rail-btn no-drag"
        onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
        title={theme === 'light' ? 'Tema escuro' : 'Tema claro'}
        aria-label="Alternar tema"
      >
        {theme === 'light' ? <Moon size={18} strokeWidth={1.9} /> : <Sun size={18} strokeWidth={1.9} />}
      </button>
      {NAV_BOTTOM.map(navButton)}
      <button
        className="rail-btn no-drag"
        data-active={view === 'config'}
        onClick={() => setView('config')}
        title="Configurações"
        aria-label="Configurações"
      >
        <Settings size={19} strokeWidth={1.9} />
      </button>
    </nav>
  );
}
