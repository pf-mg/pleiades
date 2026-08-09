import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props { children: ReactNode }
interface State { error: Error | null }

/** Última barreira: um erro de render nunca deve transformar o aplicativo em tela branca. */
export class AppErrorBoundary extends Component<Props, State> {
  override state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[pleiades-renderer] erro não recuperado', error, info.componentStack);
  }

  override render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div className="empty" style={{ minHeight: '100vh', padding: 32 }}>
        <div className="card" style={{ maxWidth: 620, margin: 'auto' }}>
          <h2>O PLEIADES encontrou um erro na interface</h2>
          <p>
            Seus projetos e arquivos não foram apagados. Recarregue a janela; se o erro
            ocorreu após uma atualização em desenvolvimento, reinicie também o aplicativo.
          </p>
          <p style={{ color: 'var(--muted)', fontSize: 12 }}>
            {this.state.error.message || 'Erro sem mensagem.'}
          </p>
          <button className="btn" onClick={() => window.location.reload()}>Recarregar janela</button>
        </div>
      </div>
    );
  }
}
