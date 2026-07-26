/**
 * F8 estendido — checagem de prompt injection no **manifesto de um pacote**, na hora da
 * instalação (skill, ferramenta/applet, e cada pacote dentro de um bundle F9).
 *
 * Por que isto existe: o texto de um pacote entra no contexto do modelo sem passar por
 * nenhum outro filtro. A `description` de uma ferramenta vira o schema de function
 * calling que o Pi recebe; o corpo de um `SKILL.md` é lido como instrução. Enquanto
 * instalar exigia apontar pasta ou clonar repositório, um a um, a exposição era pequena.
 * O F9 tornou trivial receber um arquivo de um colega e instalar quatro recursos num
 * clique — e essa é exatamente a "ingestão ampla" que a F8 diz dever ser precedida por
 * checagem (`docs/feature-f8-prompt-injection.md`).
 *
 * Só o texto que **alcança o modelo** é escaneado. Código executável do pacote não entra:
 * quem responde por ele são os gates de permissão e o hash de origem (F7 §4), não um
 * scanner de linguagem natural.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { PromptInjectionMode, PromptInjectionScanResult } from '@pleiades/contracts';
import { scanPromptInjection } from './promptInjectionGuard';

/** Limite de leitura por arquivo de manifesto — protege contra pacote absurdo. */
const MAX_MANIFEST_CHARS = 200_000;

function readTextIfPresent(file: string): string | null {
  try {
    return readFileSync(file, 'utf8').slice(0, MAX_MANIFEST_CHARS);
  } catch {
    return null;
  }
}

/** Junta recursivamente todo campo `description` de um JSON Schema de parâmetros. */
function collectSchemaDescriptions(node: unknown, out: string[], depth = 0): void {
  if (depth > 12 || node === null || typeof node !== 'object') return;
  if (Array.isArray(node)) {
    for (const item of node) collectSchemaDescriptions(item, out, depth + 1);
    return;
  }
  for (const [key, value] of Object.entries(node as Record<string, unknown>)) {
    if ((key === 'description' || key === 'title' || key === 'label' || key === 'help') && typeof value === 'string') {
      out.push(value);
    } else {
      collectSchemaDescriptions(value, out, depth + 1);
    }
  }
}

/**
 * Texto de um pacote que chega ao modelo. Devolve `null` quando não há nada a checar
 * (pacote sem manifesto legível) — o chamador trata como "sem achados".
 */
export function collectPackageManifestText(dir: string): string | null {
  const parts: string[] = [];

  // Skill: SKILL.md inteiro (frontmatter + corpo) — o corpo É a instrução.
  const skillMd = readTextIfPresent(join(dir, 'SKILL.md'));
  if (skillMd) parts.push(skillMd);

  // Ferramenta/applet: campos textuais do tool.json. O JSON cru não é escaneado para não
  // gerar ruído com sintaxe; extraímos só o que vira texto para o modelo.
  const toolJson = readTextIfPresent(join(dir, 'tool.json'));
  if (toolJson) {
    try {
      const parsed = JSON.parse(toolJson) as Record<string, unknown>;
      for (const key of ['title', 'description'] as const) {
        const value = parsed[key];
        if (typeof value === 'string') parts.push(value);
      }
      const nested: string[] = [];
      collectSchemaDescriptions(parsed.parameters, nested);
      collectSchemaDescriptions(parsed.config, nested);
      collectSchemaDescriptions(parsed.applet, nested);
      parts.push(...nested);
    } catch {
      // tool.json inválido é problema do parseToolManifest, não deste scanner.
    }
  }

  // Legado: package.json com description (skills antigas).
  const pkgJson = readTextIfPresent(join(dir, 'package.json'));
  if (pkgJson) {
    try {
      const parsed = JSON.parse(pkgJson) as { description?: unknown };
      if (typeof parsed.description === 'string') parts.push(parsed.description);
    } catch {
      /* ignora */
    }
  }

  const text = parts.filter((p) => p.trim()).join('\n\n');
  return text.trim() ? text : null;
}

/**
 * Escaneia o manifesto de um pacote já materializado em `dir`.
 * Devolve `null` quando a política está desligada ou não há texto a checar.
 */
export function scanPackageManifest(
  dir: string,
  label: string,
  mode: PromptInjectionMode,
): PromptInjectionScanResult | null {
  if (mode === 'off') return null;
  const text = collectPackageManifestText(dir);
  if (!text) return null;
  return scanPromptInjection({
    sourceKind: 'package_manifest',
    sourceLabel: label,
    text,
    mode,
    // Instalação de pacote é global, não tem projeto nem rota: sem piso obrigatório,
    // vale a política configurada pelo usuário.
    mandatory: false,
  });
}
