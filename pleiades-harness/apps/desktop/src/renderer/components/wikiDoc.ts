/**
 * F3 — lógica pura do leitor de wiki: resolução de links entre páginas, frontmatter e
 * wikilinks. Separada do componente para ser testável sem DOM (o `WikiReader.tsx`
 * arrasta react-markdown, katex e o cliente IPC).
 */

export interface WikiPage {
  relative_path: string;
  title: string;
  tags: string[];
  /** Corpo sem frontmatter e com os wikilinks já convertidos em links Markdown. */
  body: string;
  truncated: boolean;
  error: string | null;
}

export function baseName(relativePath: string): string {
  return relativePath.split('/').filter(Boolean).pop() ?? relativePath;
}

/**
 * Rótulos dos chips do bloco 📚: caminho inteiro não cabe lado a lado, então mostra só o
 * nome do arquivo. O caminho completo continua no tooltip e nas ações do chip.
 *
 * A desambiguação não é preciosismo: no OKF cada subpasta tem seu próprio `index.md`, e
 * uma resposta que leu dois deles exibiria "index.md" duas vezes. Quando dois rótulos
 * colidem, os envolvidos ganham mais um nível de pasta — só eles, e só o necessário.
 */
export function bundleSourceLabels(paths: string[]): string[] {
  const segments = paths.map((p) => p.split('/').filter(Boolean));
  const depth = paths.map(() => 1);
  const render = (): string[] => segments.map((parts, i) => parts.slice(-depth[i]!).join('/') || paths[i]!);

  let labels = render();
  // Cada rodada acrescenta um nível; o teto evita laço em caminhos patológicos.
  for (let round = 0; round < 8; round += 1) {
    const byLabel = new Map<string, number[]>();
    labels.forEach((label, i) => byLabel.set(label, [...(byLabel.get(label) ?? []), i]));

    let grew = false;
    for (const indexes of byLabel.values()) {
      if (indexes.length < 2) continue;
      for (const i of indexes) {
        if (depth[i]! < segments[i]!.length) {
          depth[i] = depth[i]! + 1;
          grew = true;
        }
      }
    }
    if (!grew) break;
    labels = render();
  }
  return labels;
}

/**
 * Resolve o alvo de um link relativo à página atual. Caminho iniciado por `/` é tratado
 * como relativo à raiz do projeto — que é onde a raiz da wiki fica no caso mais comum
 * (vault registrado como projeto inteiro, `root_relative_path` vazio).
 * Retorna null para âncoras puras (`#secao`), que não trocam de página.
 */
export function resolveDocHref(currentRelativePath: string, href: string): string | null {
  const rawPath = href.trim().split('#')[0] ?? '';
  if (!rawPath) return null;

  let decoded = rawPath;
  try {
    decoded = decodeURIComponent(rawPath);
  } catch {
    /* href malformado: usa como veio */
  }

  const dir = currentRelativePath.includes('/')
    ? currentRelativePath.slice(0, currentRelativePath.lastIndexOf('/'))
    : '';
  const combined = decoded.startsWith('/') ? decoded.slice(1) : dir ? `${dir}/${decoded}` : decoded;

  const parts: string[] = [];
  for (const segment of combined.split('/')) {
    if (!segment || segment === '.') continue;
    if (segment === '..') parts.pop();
    else parts.push(segment);
  }

  const relative = parts.join('/');
  if (!relative) return null;
  // Link sem extensão é convenção de wiki (Obsidian, MkDocs) para a página `.md`.
  return /\.[A-Za-z0-9]+$/.test(relative) ? relative : `${relative}.md`;
}

const FRONTMATTER_RE = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*\r?\n?/;
const FRONTMATTER_FIELD_RE = /^([A-Za-z_][\w-]*)[ \t]*:[ \t]*(.*)$/;
const FIRST_HEADING_RE = /^#[ \t]+(.+)$/m;

export function buildWikiPage(relativePath: string, text: string, truncated: boolean): WikiPage {
  const { body, fields } = stripFrontmatter(text);
  const heading = FIRST_HEADING_RE.exec(body)?.[1]?.trim();
  return {
    relative_path: relativePath,
    title: fields.get('title') || heading || baseName(relativePath),
    tags: parseTags(fields.get('tags')),
    body: expandWikiLinks(body),
    truncated,
    error: null,
  };
}

/**
 * Separa o frontmatter YAML do corpo. Sem isso, o `---` viraria uma linha horizontal
 * seguida de `title: …` solto no texto. O parse é proposital de superfície: só chaves
 * de topo com valor escalar, que é o que o leitor exibe (título e tags).
 */
export function stripFrontmatter(text: string): { body: string; fields: Map<string, string> } {
  const match = FRONTMATTER_RE.exec(text);
  if (!match) return { body: text, fields: new Map() };

  const fields = new Map<string, string>();
  for (const line of (match[1] ?? '').split(/\r?\n/)) {
    const field = FRONTMATTER_FIELD_RE.exec(line);
    if (field) fields.set(field[1]!.toLowerCase(), field[2]!.trim());
  }
  return { body: text.slice(match[0].length), fields };
}

function parseTags(raw: string | undefined): string[] {
  if (!raw) return [];
  return raw
    .replace(/^\[|\]$/g, '')
    .split(',')
    .map((t) =>
      t
        .trim()
        .replace(/^["']|["']$/g, '')
        .replace(/^#/, ''),
    )
    .filter(Boolean)
    .slice(0, 8);
}

const WIKILINK_RE = /\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|([^\]]+?))?\]\]/g;
const FENCE_SPLIT_RE = /(```[\s\S]*?```|~~~[\s\S]*?~~~)/;

/**
 * `[[Nota]]` e `[[caminho/Nota|rótulo]]` do Obsidian não são sintaxe Markdown — sem
 * conversão, virariam texto morto e um vault ficaria não navegável. Blocos de código
 * são preservados: `[[x]]` dentro de uma cerca é conteúdo, não link.
 */
export function expandWikiLinks(markdown: string): string {
  return markdown
    .split(FENCE_SPLIT_RE)
    .map((chunk, i) =>
      i % 2 === 1
        ? chunk
        : chunk.replace(WIKILINK_RE, (match, target: string, label?: string) => {
            const to = target.trim();
            if (!to) return match;
            const href = /\.[A-Za-z0-9]+$/.test(to) ? to : `${to}.md`;
            return `[${(label ?? to).trim()}](${encodeURI(href)})`;
          }),
    )
    .join('');
}
