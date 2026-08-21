import { useEffect, useMemo, useRef, useState, type MouseEvent } from 'react';
import { BookOpen, Check, Copy, ExternalLink, FolderSearch } from 'lucide-react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import { zoneOfPath } from '@pleiades/contracts';
import type { InferencePath, SecrecyProfile, ServiceStatus, TrustZone, WorkspaceFile } from '@pleiades/contracts';
import type { WorkspaceFileAction } from '../../preload';
import { useApp } from '../store';
import { PATH_LABEL, SECRECY_LABEL, ZONE_IMPLICATION, ZONE_LABEL, zoneClass } from '../util';
import { VegaChart } from './VegaChart';

/* ── Esc fecha diálogo ──────────────────────────────────────────────────────
 * Todo `.scrim` já fechava ao clicar fora; faltava o mesmo caminho pelo teclado.
 *
 * A pilha existe para diálogos empilhados: um Esc fecha só o mais recente, não
 * todos de uma vez. Handlers internos que já tratam Esc (a busca do
 * ModelSelector, o autocomplete da Composer) chamam `stopPropagation`, que
 * interrompe o evento nativo antes do window — então nunca chegam aqui.
 *
 * O `LoginTerminal` deliberadamente NÃO usa este hook: é um xterm onde Esc é
 * tecla significativa, que precisa chegar ao Pi.
 * ──────────────────────────────────────────────────────────────────────────── */

const escapeStack: { close: () => void }[] = [];
let escapeListening = false;

function handleEscapeKey(e: KeyboardEvent): void {
  if (e.key !== 'Escape' || e.defaultPrevented) return;
  const top = escapeStack[escapeStack.length - 1];
  if (!top) return;
  e.preventDefault();
  top.close();
}

/**
 * Fecha o diálogo com Esc enquanto montado.
 * @param enabled desligue durante operação em curso (ex.: Handoff com `!busy`).
 */
export function useEscapeToClose(onClose: () => void, enabled = true): void {
  const latest = useRef(onClose);
  latest.current = onClose;

  useEffect(() => {
    if (!enabled) return;
    const entry = { close: () => latest.current() };
    escapeStack.push(entry);
    if (!escapeListening) {
      window.addEventListener('keydown', handleEscapeKey);
      escapeListening = true;
    }
    return () => {
      const i = escapeStack.lastIndexOf(entry);
      if (i >= 0) escapeStack.splice(i, 1);
    };
  }, [enabled]);
}

/** Parse tolerante de JSON (aceita cercas de código já removidas); nulo se inválido. */
function tryParseJson(text: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(text.trim());
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/**
 * Pílula da rota: o TEXTO continua sendo o mecanismo (é o que o usuário reconhece e o que
 * o suporte pede), mas a COR passa a ser a da custódia.
 *
 * Quando a zona não é passada, ela é deduzida da rota — o que basta em três das quatro.
 * `openai_compat` é a exceção que motivou a mudança: a mesma rota serve um servidor da
 * instituição e um serviço em outra jurisdição, e a cor por rota dizia "institucional" para
 * os dois. Sem zona conhecida a pílula fica cinza e o tooltip diz por quê, em vez de
 * arriscar um palpite tranquilizador.
 */
export function PathPill({
  path,
  zone,
  xs,
}: {
  path: InferencePath;
  /** Custódia declarada, quando o chamador a conhece (via `zoneOfSession` ou `zoneOf`). */
  zone?: TrustZone | null;
  xs?: boolean;
}): JSX.Element {
  const effective = zone ?? zoneOfPath(path);
  const title = effective
    ? `${PATH_LABEL[path]} · ${ZONE_LABEL[effective]}\n${ZONE_IMPLICATION[effective]}`
    : `${PATH_LABEL[path]}\nCustódia não declarada para este servidor — declare-a em Configurações › Provedores.`;
  return (
    <span className={`pill ${xs ? 'xs' : ''} ${zoneClass(effective)}`} title={title}>
      <span className="dot" />
      {PATH_LABEL[path]}
    </span>
  );
}

/** Cor de cada perfil de sigilo. Exportado: a borda da janela e a barra de status usam a mesma. */
export const SECRECY_HUE: Record<SecrecyProfile, string> = {
  local_strict: 'var(--accent)',
  institutional_internal: 'var(--zone-inst)',
  pi_subscriptions_allowed: 'var(--zone-ext)',
  mixed_controlled: 'var(--warn)',
};

export function SecrecyDot({ profile }: { profile: SecrecyProfile }): JSX.Element {
  return (
    <span
      className="secrecy-dot"
      style={{ background: SECRECY_HUE[profile] }}
      title={`Perfil de sigilo: ${SECRECY_LABEL[profile]}`}
    />
  );
}

const STATE_CLASS: Record<ServiceStatus, string> = {
  active: 's-active',
  degraded: 's-degraded',
  registering: 's-degraded',
  disconnected: 's-disconnected',
  unavailable: 's-unavailable',
  unconfigured: 's-unavailable',
  blocked: 's-blocked',
};

export function StatusDot({ state }: { state: ServiceStatus }): JSX.Element {
  return <span className={`sdot ${STATE_CLASS[state]}`} />;
}

export function Spinner(): JSX.Element {
  return <span className="spinner" aria-hidden />;
}

/** Toast global fixo no rodapé — só renderiza algo quando `message` está presente. */
export function Toast({ message }: { message: string | null }): JSX.Element | null {
  if (!message) return null;
  return (
    <div className="toast" role="status">
      <Check size={14} />
      {message}
    </div>
  );
}

/** Link externo em texto de mensagem: http(s) e mailto abrem no app padrão do sistema. */
function ExternalTextLink({ href, children }: { href?: string; children: React.ReactNode }): JSX.Element {
  if (!href || !/^(https?:|mailto:)/i.test(href)) return <span>{children}</span>;
  const isMail = href.toLowerCase().startsWith('mailto:');
  return (
    <span className="file-ref url-ref">
      <a className="ext-link" href={href} target="_blank" rel="noreferrer noopener">
        {children}
      </a>
      <UrlActions url={href} isMail={isMail} />
    </span>
  );
}

/**
 * Menu flutuante de URL (mesmo padrão visual das referências de arquivo):
 * Copiar + Abrir no navegador padrão. window.open é interceptado no processo
 * principal (setWindowOpenHandler → shell.openExternal), então "abrir" delega
 * ao navegador/app de e-mail padrão do sistema.
 */
function UrlActions({ url, isMail = false }: { url: string; isMail?: boolean }): JSX.Element {
  const [copied, setCopied] = useState(false);
  // Para mailto, o que se quer copiar é o endereço, não o esquema com parâmetros.
  const copyText = isMail ? url.slice(7).split('?')[0] ?? url : url;

  const onCopy = (event: MouseEvent<HTMLButtonElement>): void => {
    event.preventDefault();
    event.stopPropagation();
    void navigator.clipboard
      .writeText(copyText)
      .then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1400);
      })
      .catch((err: Error) => console.warn(`Falha ao copiar: ${err.message}`));
  };

  const onOpen = (event: MouseEvent<HTMLButtonElement>): void => {
    event.preventDefault();
    event.stopPropagation();
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  return (
    <span className="file-ref-actions">
      <button
        type="button"
        className="file-ref-action"
        title={isMail ? 'Copiar e-mail' : 'Copiar URL'}
        aria-label={`Copiar ${copyText}`}
        onClick={onCopy}
      >
        {copied ? <Check size={13} color="var(--accent)" /> : <Copy size={13} />}
      </button>
      <button
        type="button"
        className="file-ref-action"
        title={isMail ? 'Escrever e-mail' : 'Abrir no navegador padrão'}
        aria-label={isMail ? `Escrever e-mail para ${copyText}` : `Abrir ${url} no navegador padrão`}
        onClick={onOpen}
      >
        <ExternalLink size={13} />
      </button>
    </span>
  );
}

const INLINE_URL_RE = /^https?:\/\/\S+$/i;
const INLINE_EMAIL_RE = /^(mailto:)?[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

export interface FileReferenceContext {
  rootPath: string;
  files: WorkspaceFile[];
  /** Habilita "Ler no Pleiades" nas referências `.md` (F3 — leitor embutido). */
  projectId?: string;
}

/** Extensões que o leitor embutido renderiza; o resto continua indo para o app externo. */
const READABLE_EXTS = ['.md', '.markdown', '.mdx'];

export function isReadableDoc(relativePath: string): boolean {
  const lower = relativePath.toLowerCase();
  return READABLE_EXTS.some((ext) => lower.endsWith(ext));
}

/**
 * Link para outro arquivo do projeto (relativo), não para a web: usado pelo leitor de
 * wiki para transformar as arestas do bundle OKF em navegação. Rejeita esquemas
 * (`http:`, `mailto:`), protocol-relative (`//host`) e âncoras puras (`#secao`).
 */
export function isInternalDocLink(href: string): boolean {
  const trimmed = href.trim();
  return !!trimmed && !/^([a-z][a-z0-9+.-]*:|#|\/\/)/i.test(trimmed);
}

interface FileReferenceLookup {
  rootPath: string;
  projectId?: string;
  byReference: Map<string, { relativePath: string; kind: 'file' | 'dir' }>;
}

interface FileReferenceTarget {
  rootPath: string;
  relativePath: string;
  kind: 'file' | 'dir';
  projectId?: string;
}

export function Md({
  children,
  fileContext,
  onInternalLink,
}: {
  children: string;
  fileContext?: FileReferenceContext;
  /**
   * F3 — quando presente, links relativos viram navegação interna (leitor de wiki).
   * Fora do leitor eles continuam sendo texto inerte: uma resposta do chat não deve
   * abrir arquivos só porque o modelo escreveu um link.
   */
  onInternalLink?: (href: string) => void;
}): JSX.Element {
  const fileLookup = useMemo(
    () => (fileContext ? buildFileReferenceLookup(fileContext) : null),
    [fileContext],
  );

  return (
    <Markdown
      remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={[rehypeKatex]}
      components={{
        // Links (inclusive URLs/e-mails soltos autolinkados pelo remark-gfm) abrem no
        // navegador/app de e-mail padrão via setWindowOpenHandler → shell.openExternal.
        a: ({ href, children: c }) => {
          if (onInternalLink && href && isInternalDocLink(href)) {
            return (
              <a
                className="wiki-link"
                href={href}
                onClick={(event) => {
                  event.preventDefault();
                  onInternalLink(href);
                }}
              >
                {c}
              </a>
            );
          }
          return <ExternalTextLink href={href}>{c}</ExternalTextLink>;
        },
        // A CSP bloqueia imagens externas; um `![gráfico](url)` viraria ícone quebrado.
        // Degradamos para uma legenda discreta (o texto alternativo), sem <img>.
        img: ({ alt }) => (alt ? <span className="md-img-caption">🖼 {alt}</span> : <></>),
        // Bloco ```vega-lite``` / ```vegalite``` / ```vega``` → gráfico real (F4): permite que
        // modelos que embutem a spec no texto (em vez de chamar gerar_grafico) produzam um gráfico.
        pre: ({ children }) => {
          const child = Array.isArray(children) ? children[0] : children;
          const cls =
            child && typeof child === 'object' && 'props' in child
              ? String((child.props as { className?: string }).className ?? '')
              : '';
          if (/language-(vega-lite|vegalite|vega)\b/i.test(cls)) {
            const raw = String((child as { props: { children?: unknown } }).props.children ?? '');
            const spec = tryParseJson(raw);
            if (spec) {
              return (
                <div className="md-vega data-artifact">
                  <VegaChart spec={spec} />
                </div>
              );
            }
          }
          return <pre>{children}</pre>;
        },
        code: ({ children: c, className }) => {
          const text = String(c);
          const isBlock = !!className || text.includes('\n');
          if (isBlock) return <code className={className}>{c}</code>;

          // URL ou e-mail entre crases (`https://…`, `nome@dominio`) ganha o mesmo
          // menu flutuante das referências de arquivo: Copiar + Abrir no app padrão.
          const trimmed = text.trim();
          if (INLINE_URL_RE.test(trimmed)) {
            return (
              <span className="file-ref url-ref">
                <code>{text}</code>
                <UrlActions url={trimmed} />
              </span>
            );
          }
          if (INLINE_EMAIL_RE.test(trimmed)) {
            const href = trimmed.toLowerCase().startsWith('mailto:') ? trimmed : `mailto:${trimmed}`;
            return (
              <span className="file-ref url-ref">
                <code>{text}</code>
                <UrlActions url={href} isMail />
              </span>
            );
          }

          const target = resolveFileReference(fileLookup, text);
          if (target) return <FileReferenceCode label={text} target={target} />;

          // Fallback: a lista de arquivos pode estar incompleta (projetos grandes),
          // então verifica direto no disco se a referência parece um caminho de arquivo.
          const probe = fileContext
            ? probeFileReference(fileContext.rootPath, text, fileContext.projectId)
            : null;
          if (probe) return <ProbedFileReferenceCode label={text} target={probe} />;

          return <code>{c}</code>;
        },
      }}
    >
      {children}
    </Markdown>
  );
}

function FileReferenceCode({
  label,
  target,
}: {
  label: string;
  target: FileReferenceTarget;
}): JSX.Element {
  return (
    <span className="file-ref">
      <code>{label}</code>
      <WorkspaceFileActions
        className="file-ref-actions"
        rootPath={target.rootPath}
        relativePath={target.relativePath}
        kind={target.kind}
        projectId={target.projectId}
      />
    </span>
  );
}

export function WorkspaceFileActions({
  rootPath,
  relativePath,
  className = 'file-ref-actions',
  kind = 'file',
  projectId,
}: {
  rootPath: string;
  relativePath: string;
  className?: string;
  kind?: 'file' | 'dir';
  /** Com projeto conhecido, arquivos Markdown ganham "Ler no Pleiades" (F3). */
  projectId?: string;
}): JSX.Element {
  const canOpenNative = typeof window !== 'undefined' && !!window.pleiades?.openWorkspacePath;
  const { openWikiDoc } = useApp();
  const canRead = kind === 'file' && !!projectId && isReadableDoc(relativePath);
  const [copyMenuOpen, setCopyMenuOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const closeTimerRef = useRef<number | null>(null);

  const cancelCloseTimer = (): void => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  const scheduleClose = (): void => {
    cancelCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setCopyMenuOpen(false);
    }, 350);
  };

  useEffect(() => cancelCloseTimer, []);

  // relativePath vazio = a própria raiz do projeto (ex.: wiki registrada no vault inteiro).
  const root = trimTrailingSlash(rootPath);
  const fileName = relativePath.split('/').filter(Boolean).pop() ?? root.split('/').filter(Boolean).pop() ?? root;
  const fullPath = relativePath ? `${root}/${relativePath}` : root;

  const copyValue = async (value: string): Promise<void> => {
    setCopyMenuOpen(false);
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch (err) {
      console.warn(`Falha ao copiar: ${(err as Error).message}`);
    }
  };

  const onCopyClick = (event: MouseEvent<HTMLButtonElement>, value: string): void => {
    event.preventDefault();
    event.stopPropagation();
    void copyValue(value);
  };

  const runAction = async (action: WorkspaceFileAction): Promise<void> => {
    if (!canOpenNative) {
      console.warn('Abertura de arquivos está disponível apenas no app desktop.');
      return;
    }

    try {
      const result = await window.pleiades?.openWorkspacePath(rootPath, relativePath, action);
      if (result && !result.ok) {
        console.warn(`Falha ao abrir arquivo do projeto: ${result.error ?? 'erro desconhecido'}`);
      }
    } catch (err) {
      console.warn(`Falha ao abrir arquivo do projeto: ${(err as Error).message}`);
    }
  };

  const onActionClick = (
    event: MouseEvent<HTMLButtonElement>,
    action: WorkspaceFileAction,
  ): void => {
    event.preventDefault();
    event.stopPropagation();
    void runAction(action);
  };

  return (
    <span
      className={className}
      aria-hidden={false}
      onMouseEnter={cancelCloseTimer}
      onMouseLeave={scheduleClose}
    >
      <span className="file-ref-copy">
        <button
          type="button"
          className="file-ref-action"
          title="Copiar nome ou caminho"
          aria-label={`Copiar referência de ${relativePath}`}
          aria-expanded={copyMenuOpen}
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            setCopyMenuOpen((o) => !o);
          }}
        >
          {copied ? <Check size={13} color="var(--accent)" /> : <Copy size={13} />}
        </button>
        {copyMenuOpen && (
          <span className="file-ref-copy-menu" role="menu">
            <button
              type="button"
              role="menuitem"
              className="file-ref-copy-item"
              onClick={(event) => onCopyClick(event, fileName)}
            >
              Copiar nome
            </button>
            <button
              type="button"
              role="menuitem"
              className="file-ref-copy-item"
              onClick={(event) => onCopyClick(event, fullPath)}
            >
              Copiar caminho completo
            </button>
          </span>
        )}
      </span>
      {canRead && (
        <button
          type="button"
          className="file-ref-action"
          title="Ler no Pleiades"
          aria-label={`Ler ${relativePath} no Pleiades`}
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            openWikiDoc({ projectId: projectId!, rootPath, relativePath });
          }}
        >
          <BookOpen size={13} />
        </button>
      )}
      {kind === 'file' && (
        <button
          type="button"
          className="file-ref-action"
          title={canOpenNative ? 'Abrir no app externo' : 'Disponível no app desktop'}
          aria-label={`Abrir ${relativePath}`}
          disabled={!canOpenNative}
          onClick={(event) => onActionClick(event, 'open')}
        >
          <ExternalLink size={13} />
        </button>
      )}
      <button
        type="button"
        className="file-ref-action"
        title={
          canOpenNative
            ? kind === 'dir'
              ? 'Abrir no navegador de arquivos'
              : 'Mostrar na pasta'
            : 'Disponível no app desktop'
        }
        aria-label={
          kind === 'dir' ? `Abrir ${relativePath} no navegador de arquivos` : `Mostrar ${relativePath} na pasta`
        }
        disabled={!canOpenNative}
        onClick={(event) => onActionClick(event, 'reveal')}
      >
        <FolderSearch size={13} />
      </button>
    </span>
  );
}

// Cache de checagens no disco, para não repetir IPC a cada re-render da conversa.
const fileExistenceCache = new Map<string, boolean | Promise<boolean>>();

function probeFileReference(
  rootPath: string,
  value: string,
  projectId?: string,
): FileReferenceTarget | null {
  if (typeof window === 'undefined' || !window.pleiades?.workspacePathExists) return null;

  let relativePath = normalizeFileReference(value);
  const root = trimTrailingSlash(normalizeFileReference(rootPath));
  if (root && relativePath.startsWith(`${root}/`)) {
    relativePath = relativePath.slice(root.length + 1);
  }

  // Só sonda o disco para o que parece um caminho de arquivo: relativo ao projeto, com
  // extensão e sem caracteres típicos de código inline (evita IPC para snippets comuns).
  // Espaços são permitidos — nomes como "PO Log June Ships.xlsx" são normais em dados reais.
  if (
    !relativePath ||
    relativePath.startsWith('/') ||
    relativePath.startsWith('~') ||
    /[\n`'"()[\]{}<>=;|]/.test(relativePath) ||
    !/\.[A-Za-z0-9]+$/.test(relativePath)
  ) {
    return null;
  }

  return { rootPath, relativePath, kind: 'file', projectId };
}

function ProbedFileReferenceCode({
  label,
  target,
}: {
  label: string;
  target: FileReferenceTarget;
}): JSX.Element {
  const cacheKey = `${target.rootPath}\0${target.relativePath}`;
  const cached = fileExistenceCache.get(cacheKey);
  const [exists, setExists] = useState<boolean>(cached === true);

  useEffect(() => {
    let cancelled = false;
    let pending = fileExistenceCache.get(cacheKey);
    if (pending === undefined) {
      pending = window.pleiades!.workspacePathExists(target.rootPath, target.relativePath)
        .catch(() => false)
        .then((result) => {
          fileExistenceCache.set(cacheKey, result);
          return result;
        });
      fileExistenceCache.set(cacheKey, pending);
    }
    if (typeof pending === 'boolean') {
      setExists(pending);
    } else {
      void pending.then((result) => {
        if (!cancelled) setExists(result);
      });
    }
    return () => {
      cancelled = true;
    };
  }, [cacheKey, target.rootPath, target.relativePath]);

  if (!exists) return <code>{label}</code>;
  return <FileReferenceCode label={label} target={target} />;
}

function resolveFileReference(
  lookup: FileReferenceLookup | null,
  value: string,
): FileReferenceTarget | null {
  if (!lookup) return null;
  const key = normalizeFileReference(value);
  const entry = lookup.byReference.get(key);
  if (!entry) return null;
  return {
    rootPath: lookup.rootPath,
    relativePath: entry.relativePath,
    kind: entry.kind,
    projectId: lookup.projectId,
  };
}

function buildFileReferenceLookup(context: FileReferenceContext): FileReferenceLookup {
  const files = flattenFiles(context.files);
  type Entry = { relativePath: string; kind: 'file' | 'dir' };
  const candidates = new Map<string, Entry | null>();
  const rootPath = trimTrailingSlash(normalizeFileReference(context.rootPath));

  const addCandidate = (candidate: string, entry: Entry): void => {
    const key = normalizeFileReference(candidate);
    if (!key) return;
    const previous = candidates.get(key);
    const same =
      previous === undefined ||
      (previous !== null && previous.relativePath === entry.relativePath && previous.kind === entry.kind);
    candidates.set(key, same ? entry : null);
  };

  for (const file of files) {
    const relativePath = normalizeFileReference(file.relative_path);
    if (!relativePath) continue;
    const entry: Entry = { relativePath, kind: file.kind === 'dir' ? 'dir' : 'file' };

    addCandidate(relativePath, entry);
    addCandidate(`./${relativePath}`, entry);
    addCandidate(file.name, entry);
    if (rootPath) addCandidate(`${rootPath}/${relativePath}`, entry);

    const parts = relativePath.split('/');
    for (let i = 1; i < parts.length - 1; i += 1) {
      addCandidate(parts.slice(i).join('/'), entry);
    }
  }

  const byReference = new Map<string, Entry>();
  for (const [key, entry] of candidates) {
    if (entry) byReference.set(key, entry);
  }

  return { rootPath: context.rootPath, projectId: context.projectId, byReference };
}

function flattenFiles(files: WorkspaceFile[]): WorkspaceFile[] {
  const result: WorkspaceFile[] = [];
  const walk = (nodes: WorkspaceFile[]): void => {
    for (const node of nodes) {
      if (node.kind === 'file' || node.kind === 'dir') result.push(node);
      if (node.children) walk(node.children);
    }
  };
  walk(files);
  return result;
}

function normalizeFileReference(value: string): string {
  return value
    .trim()
    .replace(/^["']|["']$/g, '')
    .replace(/\\/g, '/')
    .replace(/\/+/g, '/')
    .replace(/:(\d+)(?::\d+)?$/, '')
    .replace(/^\.\//, '')
    .replace(/(.)\/$/, '$1');
}

function trimTrailingSlash(value: string): string {
  return value.endsWith('/') ? value.slice(0, -1) : value;
}
