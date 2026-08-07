import { Rail } from './components/Rail';
import { Sidebar } from './components/Sidebar';
import { SidebarResizer } from './components/SidebarResizer';
import { Conversation } from './components/Conversation';
import { Onboarding } from './components/Onboarding';
import { NodePanel, SkillsPanel } from './components/Panels';
import { SettingsPanel } from './components/SettingsPanel';
import { PromptsPanel } from './components/PromptsPanel';
import { RoutinesPanel } from './components/RoutinesPanel';
import { AssistantsPanel } from './components/AssistantsPanel';
import { Toast } from './components/common';
import { WikiReader } from './components/WikiReader';
import { useApp } from './store';

export function App(): JSX.Element {
  const { ready, onboarded, view, toast } = useApp();

  if (!ready) {
    return (
      <div className="empty" style={{ height: '100vh' }}>
        <div>
          <h2 className="ee">PLEIADES</h2>
          <p>Detectando ambiente local…</p>
        </div>
      </div>
    );
  }

  if (!onboarded) return <Onboarding />;

  const sidebarHidden = view !== 'conversa';

  return (
    <div className="app" data-sidebar={sidebarHidden ? 'hidden' : 'shown'}>
      <Rail />
      {view === 'conversa' ? <Sidebar /> : <div />}
      {/* Fora da <Sidebar> de propósito: a alça é absoluta em relação a .app e encosta na
          borda por FORA da coluna, que tem overflow:hidden e a barra de rolagem da lista. */}
      {view === 'conversa' && <SidebarResizer />}
      {view === 'conversa' && <Conversation />}
      {view === 'assistentes' && <AssistantsPanel />}
      {view === 'prompts' && <PromptsPanel />}
      {view === 'rotinas' && <RoutinesPanel />}
      {view === 'nodo' && <NodePanel />}
      {view === 'skills' && <SkillsPanel />}
      {view === 'config' && <SettingsPanel />}
      {/* F3 — leitor de wiki: sobrepõe qualquer view, porque é aberto tanto pelo bloco
          📚 Fontes da conversa quanto pela árvore de arquivos e pelas configurações. */}
      <WikiReader />
      <Toast message={toast} />
    </div>
  );
}
