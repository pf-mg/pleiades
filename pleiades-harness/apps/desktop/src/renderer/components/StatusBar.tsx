/**
 * Barra de status — a linha de instrumento no rodapé da janela.
 *
 * O que ela consolida estava em três lugares: o perfil de sigilo do projeto no cabeçalho da
 * conversa, o modelo no seletor da composer e as aprovações pendentes num contador no rail.
 * Nenhum desses lugares está visível o tempo todo, e dois deles somem quando a view não é a
 * conversa.
 *
 * A regra aqui é: só entra o que responde a uma pergunta que o usuário faz sem querer clicar —
 * "onde eu estou", "sob que sigilo", "com qual modelo", "tem algo me esperando". Nada é
 * decorativo e nada é duplicado por gosto.
 */
import { ShieldCheck, TriangleAlert } from 'lucide-react';
import { SECRECY_LABEL } from '../util';
import { useActiveProject, useActiveSession, useApp } from '../store';
import { SECRECY_HUE } from './common';

export function StatusBar(): JSX.Element {
  const { activeWorkspace, pendingApprovals, setView, view } = useApp();
  const session = useActiveSession();
  const project = useActiveProject();

  const secrecy = project?.secrecy_profile ?? null;

  return (
    <footer className="statusbar" aria-label="Estado da sessão">
      {/* Onde estou, e sob que sigilo. O ponto repete a cor da borda da janela — é a mesma
          informação, uma no canto do olho e outra por escrito. */}
      <span className="sb-seg" title={secrecy ? `Perfil de sigilo: ${SECRECY_LABEL[secrecy]}` : undefined}>
        <ShieldCheck size={12} style={secrecy ? { color: SECRECY_HUE[secrecy] } : undefined} aria-hidden="true" />
        <span className="sb-strong">{project?.name ?? (session ? 'Conversa avulsa' : activeWorkspace?.name ?? 'PLEIADES')}</span>
        {secrecy && <span className="sb-dim">{SECRECY_LABEL[secrecy]}</span>}
      </span>

      {session?.model && (
        <span className="sb-seg mono" title={`Modelo desta conversa: ${session.model}`}>
          {session.model}
        </span>
      )}

      <span className="sb-spacer" />

      {/* A pendência de aprovação era um número sobre um ícone do rail — invisível para quem
          não sabia que aquele ponto vermelho queria dizer algo. Aqui ela é frase e é botão. */}
      {pendingApprovals > 0 && (
        <button
          className="sb-seg sb-alert"
          onClick={() => setView('conversa')}
          title="Ir para a conversa que está esperando sua decisão"
          disabled={view === 'conversa'}
        >
          <TriangleAlert size={12} aria-hidden="true" />
          {pendingApprovals === 1 ? '1 aprovação pendente' : `${pendingApprovals} aprovações pendentes`}
        </button>
      )}

      {activeWorkspace && <span className="sb-seg sb-dim">{activeWorkspace.name}</span>}
    </footer>
  );
}
