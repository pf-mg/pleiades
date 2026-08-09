import { useCallback, useEffect, useState } from 'react';
import { ArrowLeft, BookOpen, FileWarning, X } from 'lucide-react';
import { getClient } from '../client';
import { useApp, type WikiDocRef } from '../store';
import { Md, WorkspaceFileActions, isReadableDoc, useEscapeToClose } from './common';
import { baseName, buildWikiPage, resolveDocHref, type WikiPage } from './wikiDoc';

/**
 * F3 — leitor Markdown embutido (nível 1 da gestão de conhecimento).
 *
 * Antes, clicar numa fonte do bloco 📚 chamava `shell.openPath` e jogava o usuário no
 * Obsidian/editor padrão: a citação da resposta tirava a pessoa do app justamente no
 * momento de conferir. Aqui a página é renderizada dentro do Pleiades e os links
 * internos do bundle OKF viram navegação — as arestas do grafo passam a ser
 * percorríveis pelo humano, não só pelo agente.
 *
 * É deliberadamente SOMENTE LEITURA. Escrever continua sendo trabalho do editor
 * externo (Obsidian etc.); a edição governada de páginas propostas pelo agente é a
 * Fase 2 do F3, com revisão e trilha de auditoria — outra tela, outro contrato.
 */
export function WikiReader(): JSX.Element | null {
  const { wikiDoc, closeWikiDoc } = useApp();
  useEscapeToClose(closeWikiDoc, !!wikiDoc);
  if (!wikiDoc) return null;
  // A chave reinicia o histórico quando o usuário abre outra página a partir do chat.
  return (
    <WikiReaderDialog
      key={`${wikiDoc.projectId}\0${wikiDoc.relativePath}`}
      doc={wikiDoc}
      onClose={closeWikiDoc}
    />
  );
}

function WikiReaderDialog({ doc, onClose }: { doc: WikiDocRef; onClose: () => void }): JSX.Element {
  const [history, setHistory] = useState<string[]>([doc.relativePath]);
  const [pos, setPos] = useState(0);
  const [page, setPage] = useState<WikiPage | null>(null);
  const [loading, setLoading] = useState(true);
  const current = history[pos] ?? doc.relativePath;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    // F19 Fase 2c — com bundle conhecido, a leitura é ancorada nele: uma página da wiki do
    // ambiente não resolve contra a raiz do projeto. Sem bundle, o caminho da F3 continua.
    void (doc.bundleId
      ? getClient().readKnowledgeFile(doc.bundleId, current)
      : getClient().readWorkspaceFile(doc.projectId, current)
    )
      .then((res) => {
        if (cancelled) return;
        setPage(
          res.ok
            ? buildWikiPage(current, res.text, res.truncated)
            : {
                relative_path: current,
                title: baseName(current),
                tags: [],
                body: '',
                truncated: false,
                error: res.reason ?? 'Não foi possível ler o arquivo.',
              },
        );
        setLoading(false);
      })
      .catch((err: Error) => {
        if (cancelled) return;
        setPage({
          relative_path: current,
          title: baseName(current),
          tags: [],
          body: '',
          truncated: false,
          error: err.message,
        });
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [doc.projectId, doc.bundleId, current]);

  const push = useCallback(
    (relativePath: string) => {
      if (relativePath === current) return;
      setHistory((h) => [...h.slice(0, pos + 1), relativePath]);
      setPos((p) => p + 1);
    },
    [current, pos],
  );

  const navigate = useCallback(
    async (href: string) => {
      const resolved = resolveDocHref(current, href);
      if (!resolved) return;

      // PDF, imagem, planilha: o leitor não renderiza, então delega ao app do sistema —
      // mesmo caminho que o menu de ações de arquivo já usa.
      if (!isReadableDoc(resolved)) {
        await window.pleiades?.openWorkspacePath(doc.rootPath, resolved, 'open');
        return;
      }

      push((await locateDoc(doc, resolved)) ?? resolved);
    },
    [current, doc, push],
  );

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal wiki-reader" onMouseDown={(e) => e.stopPropagation()}>
        <div className="wiki-reader-head">
          <button
            type="button"
            className="icon-btn"
            title="Voltar"
            aria-label="Voltar para a página anterior"
            disabled={pos === 0}
            onClick={() => setPos((p) => Math.max(0, p - 1))}
          >
            <ArrowLeft size={15} />
          </button>
          <div className="wiki-reader-id">
            <div className="wiki-reader-title" title={page?.title}>
              <BookOpen size={14} />
              {page?.title ?? baseName(current)}
            </div>
            <div className="mono wiki-reader-path" title={`${doc.rootPath}/${current}`}>
              {current}
            </div>
          </div>
          <WorkspaceFileActions
            className="file-ref-actions wiki-reader-actions"
            rootPath={doc.rootPath}
            relativePath={current}
          />
          <button type="button" className="icon-btn" title="Fechar" aria-label="Fechar leitor" onClick={onClose}>
            <X size={15} />
          </button>
        </div>

        {(page?.tags.length ?? 0) > 0 && (
          <div className="wiki-reader-meta">
            {page!.tags.map((t) => (
              <span className="tag" key={t}>
                {t}
              </span>
            ))}
          </div>
        )}

        <div className="wiki-reader-body">
          {loading && <p className="progress-line"><span className="spinner" /> Carregando…</p>}
          {!loading && page?.error && (
            <div className="wiki-reader-error">
              <FileWarning size={16} />
              <div>
                <p title={page.error}>{readableError(page.error)}</p>
                <p className="mono">{current}</p>
              </div>
            </div>
          )}
          {!loading && !page?.error && page && (
            <>
              <Md onInternalLink={(href) => void navigate(href)}>{page.body || '_(página vazia)_'}</Md>
              {page.truncated && (
                <p className="wiki-reader-truncated">
                  Conteúdo truncado para exibição — abra no app externo para ver o arquivo inteiro.
                </p>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * O erro do `fs` chega cru ("ENOENT: no such file or directory, stat …"). O caso comum
 * é uma fonte citada com caminho errado, e o stack trace do Node não ajuda quem lê — a
 * mensagem original fica no `title`, para diagnóstico.
 */
function readableError(reason: string): string {
  return /ENOENT|no such file/i.test(reason)
    ? 'Arquivo não encontrado no projeto — a fonte citada aponta para um caminho que não existe.'
    : reason;
}

/* ── Navegação entre páginas ────────────────────────────────────────────────── */

/**
 * Confirma o alvo no disco. Se o caminho relativo não existir, procura pelo nome do
 * arquivo em qualquer lugar do projeto — é assim que o Obsidian resolve `[[Nota]]`,
 * independente da pasta em que a nota está.
 */
async function locateDoc(doc: WikiDocRef, relativePath: string): Promise<string | null> {
  const exists = await window.pleiades?.workspacePathExists(doc.rootPath, relativePath).catch(() => false);
  if (exists) return relativePath;

  const name = baseName(relativePath);
  try {
    const hits = await getClient().searchWorkspaceFiles(doc.projectId, name);
    return hits.find((f) => f.kind === 'file' && f.name === name)?.relative_path ?? null;
  } catch {
    return null;
  }
}
