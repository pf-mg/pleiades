import { useEffect, useState } from 'react';
import { BookOpen, BookText, ShieldCheck, Trash2 } from 'lucide-react';
import { knowledgeRootLabel, normalizeRelativeFolder } from '@pleiades/contracts';
import type { KnowledgeBundle, Project, WorkspaceFile } from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp } from '../store';
import { WorkspaceFileActions } from './common';

/** Achata os diretórios da árvore em caminhos relativos (sugestões do registro de wiki). */
function collectDirPaths(nodes: WorkspaceFile[], acc: string[] = []): string[] {
  for (const n of nodes) {
    if (n.kind === 'dir') {
      acc.push(n.relative_path);
      if (n.children) collectDirPaths(n.children, acc);
    }
  }
  return acc;
}

/**
 * F3 — gestão de wikis OKF do projeto (ver docs/feature-conhecimento-config-projeto.md):
 * era a aba Conhecimento do painel de contexto; agora é uma seção das configurações do
 * projeto. Registrar aponta uma pasta do workspace com um sumário na raiz (validação
 * mínima D6, feita no backend com erro acionável); `.` registra o projeto inteiro, para
 * vaults (Obsidian etc.) abertos como projeto. A wiki registrada fica ativa
 * automaticamente nas conversas do projeto (D1). As operações aplicam imediatamente.
 */
export function KnowledgeSection({
  project,
  onChanged,
}: {
  project: Project;
  onChanged?: () => void;
}): JSX.Element {
  const [bundles, setBundles] = useState<KnowledgeBundle[] | null>(null);
  const [dirs, setDirs] = useState<string[]>([]);
  const [relPath, setRelPath] = useState('');
  const [name, setName] = useState('');
  const [entryFile, setEntryFile] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { openWikiDoc } = useApp();

  const [loadError, setLoadError] = useState<string | null>(null);

  const reload = async (): Promise<void> => {
    try {
      setBundles(await getClient().listKnowledgeBundles(project.project_id));
      setLoadError(null);
    } catch (err) {
      setBundles([]);
      setLoadError((err as Error).message);
    }
  };

  useEffect(() => {
    setBundles(null);
    setError(null);
    setLoadError(null);
    void getClient()
      .listKnowledgeBundles(project.project_id)
      .then(setBundles)
      .catch((err) => {
        setBundles([]);
        setLoadError((err as Error).message);
      });
    void getClient()
      .listWorkspaceFiles(project.project_id)
      .then((files) => setDirs(collectDirPaths(files)))
      .catch(() => setDirs([]));
  }, [project.project_id]);

  const register = async (): Promise<void> => {
    if (!relPath.trim() || busy) return;
    setBusy(true);
    setError(null);
    const input = {
      project_id: project.project_id,
      root_relative_path: relPath,
      name,
      entry_file: entryFile.trim() || undefined,
    };
    const clear = (): void => {
      setRelPath('');
      setName('');
      setEntryFile('');
    };
    try {
      await getClient().registerKnowledgeBundle(input);
      clear();
      await reload();
      onChanged?.();
    } catch (err) {
      const message = (err as Error).message;
      if (message.startsWith('Pasta não encontrada no projeto:')) {
        const rel = normalizeRelativeFolder(relPath);
        const ok = window.confirm(
          `A pasta "${rel}" ainda não existe no projeto. Criar a pasta com um ${entryFile.trim() || 'index.md'} inicial e registrar como wiki?`,
        );
        if (ok) {
          try {
            await getClient().registerKnowledgeBundle({ ...input, create_if_missing: true });
            clear();
            await reload();
            onChanged?.();
            return;
          } catch (createErr) {
            setError((createErr as Error).message);
            return;
          }
        }
      }
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (bundle: KnowledgeBundle): Promise<void> => {
    const ok = window.confirm(
      `Remover a wiki "${bundle.name}" do projeto? Os arquivos em ${knowledgeRootLabel(bundle.root_relative_path)} não serão apagados.`,
    );
    if (!ok) return;
    await getClient().removeKnowledgeBundle(bundle.bundle_id);
    await reload();
    onChanged?.();
  };

  return (
    <div>
      {bundles === null && (
        <p style={{ color: 'var(--faint)', fontSize: 11.5 }}>Carregando…</p>
      )}
      {loadError && (
        <div className="card" style={{ textAlign: 'center', marginBottom: 8 }}>
          <p style={{ color: 'var(--red, #b3462f)', fontSize: 12, lineHeight: 1.5 }}>
            Não foi possível carregar as wikis: {loadError}
          </p>
          <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => void reload()}>
            Tentar de novo
          </button>
        </div>
      )}
      {bundles?.length === 0 && !loadError && (
        <div className="card kb-empty">
          <BookOpen size={20} />
          <p>
            Nenhuma wiki registrada. Aponte uma pasta Markdown do projeto — como{' '}
            <span className="mono">docs/wiki</span> ou <span className="mono">.llm-wiki</span> — e o
            assistente passa a consultá-la nas conversas.
          </p>
        </div>
      )}
      {bundles?.map((b) => (
        <div className="card kb-card" key={b.bundle_id}>
          <div className="kb-card-head">
            <BookOpen size={14} className="kb-card-icon" />
            <b className="kb-card-name" title={b.name}>{b.name}</b>
            <span className="kb-card-actions">
              <button
                type="button"
                className="file-ref-action"
                title="Ler o sumário da wiki no Pleiades"
                aria-label={`Ler o sumário da wiki ${b.name}`}
                onClick={() =>
                  openWikiDoc({
                    projectId: project.project_id,
                    rootPath: project.root_path,
                    relativePath: [b.root_relative_path, b.entry_file].filter(Boolean).join('/'),
                  })
                }
              >
                <BookText size={13} />
              </button>
              <WorkspaceFileActions
                className="tree-node-actions-inner"
                rootPath={project.root_path}
                relativePath={b.root_relative_path}
                kind="dir"
              />
              <button
                type="button"
                className="file-ref-action"
                title="Remover a wiki do projeto (arquivos preservados)"
                aria-label={`Remover a wiki ${b.name}`}
                onClick={() => void remove(b)}
              >
                <Trash2 size={13} />
              </button>
            </span>
          </div>
          <div className="mono kb-card-path" title={knowledgeRootLabel(b.root_relative_path)}>
            {knowledgeRootLabel(b.root_relative_path)}
          </div>
          <div className="kb-card-meta">
            <span>{b.doc_count} {b.doc_count === 1 ? 'página' : 'páginas'}</span>
            <span>·</span>
            <span className="mono">{b.entry_file}</span>
            <span>·</span>
            <span>desde {new Date(b.registered_at).toLocaleDateString('pt-BR')}</span>
            <span className="tag">
              {b.validation.status === 'unvalidated' ? 'não validada' : b.validation.status}
            </span>
          </div>
        </div>
      ))}

      <div className="ctx-section-title eyebrow" style={{ marginTop: 16 }}>Adicionar wiki</div>
      <div className="kb-form">
        <input
          type="text"
          list="kb-dir-suggestions"
          value={relPath}
          onChange={(e) => setRelPath(e.target.value)}
          placeholder="Pasta no projeto (ex.: docs/wiki, ou . para o projeto inteiro)"
        />
        <datalist id="kb-dir-suggestions">
          <option value="." />
          {dirs.map((d) => (
            <option key={d} value={d} />
          ))}
        </datalist>
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Nome (opcional)"
        />
        <input
          type="text"
          value={entryFile}
          onChange={(e) => setEntryFile(e.target.value)}
          placeholder="Sumário (opcional — ex.: inicio.md)"
        />
        <button
          className="btn subtle sm"
          disabled={!relPath.trim() || busy}
          onClick={() => void register()}
        >
          <BookOpen size={14} /> {busy ? 'Registrando…' : 'Registrar wiki'}
        </button>
        <p className="kb-form-hint">
          Use <span className="mono">.</span> para registrar o projeto inteiro (vault Obsidian). Sem
          sumário informado, procura-se <span className="mono">index.md</span>,{' '}
          <span className="mono">inicio.md</span>, <span className="mono">home.md</span> ou{' '}
          <span className="mono">README.md</span> na raiz. Se a pasta não existir, o app pode criar
          um esqueleto.
        </p>
        {error && <p className="kb-form-error">{error}</p>}
      </div>

      <p className="ctx-footnote">
        <ShieldCheck size={14} />
        <span>
          O assistente consulta a wiki pelo sumário, cita os arquivos lidos no bloco 📚 Fontes e
          avisa quando a resposta não está na base.
        </span>
      </p>
    </div>
  );
}
