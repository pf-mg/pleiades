import { Activity, BookOpen, Bot, Boxes, MessagesSquare, Moon, Puzzle, Server, Settings, Sun } from 'lucide-react';
import { useApp, type View } from '../store';

const NAV: { view: View; label: string; Icon: typeof MessagesSquare }[] = [
  { view: 'conversa', label: 'Conversas', Icon: MessagesSquare },
  { view: 'assistentes', label: 'Assistentes', Icon: Bot },
  { view: 'prompts', label: 'Prompts', Icon: BookOpen },
  { view: 'modelos', label: 'Modelos', Icon: Boxes },
  { view: 'nodo', label: 'Nodo', Icon: Server },
  { view: 'skills', label: 'Skills', Icon: Puzzle },
  { view: 'atividade', label: 'Atividade', Icon: Activity },
];

export function Rail(): JSX.Element {
  const { view, setView, theme, setTheme, pendingApprovals } = useApp();
  return (
    <nav className="rail drag" aria-label="Navegação principal">
      <div className="glyph no-drag" title="PLEIADES Harness">
        P
      </div>
      {NAV.map(({ view: v, label, Icon }) => (
        <button
          key={v}
          className="rail-btn no-drag"
          data-active={view === v}
          onClick={() => setView(v)}
          title={label}
          aria-label={label}
        >
          <Icon size={19} strokeWidth={1.9} />
          {v === 'conversa' && pendingApprovals > 0 && (
            <span className="rail-badge">{pendingApprovals}</span>
          )}
        </button>
      ))}
      <div className="spacer" />
      <button
        className="rail-btn no-drag"
        onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
        title={theme === 'light' ? 'Tema escuro' : 'Tema claro'}
        aria-label="Alternar tema"
      >
        {theme === 'light' ? <Moon size={18} strokeWidth={1.9} /> : <Sun size={18} strokeWidth={1.9} />}
      </button>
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
