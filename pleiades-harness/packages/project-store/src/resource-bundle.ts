/**
 * Pacote de recursos — montagem e leitura (F9 fases 2–4).
 * Spec: `pleiades-harness/docs/feature-f9-exportacao-importacao-de-recursos.md` §3 e §6.
 *
 * Este módulo cuida só do **artefato**: montar a pasta/zip a partir do que já está
 * instalado e devolvê-lo normalizado na leitura. A instalação em si continua sendo dos
 * installers existentes (`savePersona`, `savePromptTemplate`, `installSkillPackage`,
 * `installToolPackage`) — ver `realBackend.ts`. Nenhum gate é contornado aqui.
 *
 * Layout do bundle (idêntico em pasta e dentro do zip):
 *
 *   bundle.json              ResourceBundleManifest
 *   personas.json            PersonaExport (só se houver personas)
 *   prompt_templates.json    PromptTemplateExport (só se houver templates)
 *   skills/<pasta>/          cópia integral do install_path
 *   tools/<pasta>/           idem
 *   knowledge/<pasta>/       wiki OKF do Workspace (F19 Fase 3)
 */
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import {
  RESOURCE_BUNDLE_FORMAT,
  RESOURCE_BUNDLE_MANIFEST_FILE,
  ResourceBundleManifest,
  parsePersonasExport,
  parsePromptTemplatesExport,
  serializePersonas,
  serializePromptTemplates,
  personaContentHash,
  promptTemplateContentHash,
  type Persona,
  type PromptTemplate,
  type ResourceBundleConflict,
  type ResourceBundleConflictResolution,
  type ResourceBundleExportResult,
  type ResourceBundleImportError,
  type ResourceBundleImportResult,
  type ResourceBundleItemType,
  type ResourceBundleManifestItem,
  type SavePersonaInput,
  type SavePromptTemplateInput,
} from '@pleiades/contracts';
import { hashPackageDir } from './json-store';
import { buildZip, extractZip, normalizeZipPath, readZip, zipEntriesFromDir, type ZipEntry } from './zip';

export const BUNDLE_SKILLS_DIR = 'skills';
export const BUNDLE_TOOLS_DIR = 'tools';
export const BUNDLE_KNOWLEDGE_DIR = 'knowledge';
export const BUNDLE_PERSONAS_FILE = 'personas.json';
export const BUNDLE_TEMPLATES_FILE = 'prompt_templates.json';

/** Um pacote baseado em pasta (skill ou ferramenta) selecionado para exportação. */
export interface BundlePackageSource {
  id: string;
  name: string;
  version: string;
  /** `install_path` do pacote instalado. */
  dir: string;
  /** SHA-256 do conteúdo da pasta (o mesmo selo de origem da F7 Fase 3). */
  content_hash: string;
}

/**
 * Uma wiki OKF do Workspace selecionada para exportação. Não é `BundlePackageSource`
 * porque o que identifica uma wiki no destino é a pasta + o sumário, não uma versão.
 */
export interface BundleKnowledgeSource {
  id: string;
  name: string;
  /** Raiz absoluta da wiki no disco. */
  dir: string;
  /** Nome da pasta desejado no destino; default = `path.basename(dir)`. */
  dir_name?: string;
  entry_file: string;
  doc_count: number;
  content_hash: string;
}

export interface BundleExportInput {
  personas: Persona[];
  templates: PromptTemplate[];
  skills: BundlePackageSource[];
  tools: BundlePackageSource[];
  /** Wikis do Workspace ativo. Vazio na maioria dos pacotes. */
  knowledge?: BundleKnowledgeSource[];
  /** Rótulo livre → `generated_by` do manifesto. */
  label: string;
  /** ISO 8601 — injetado para deixar o teste determinístico. */
  now: string;
}

/** `true` quando o caminho de destino/origem deve ser tratado como zip. */
export function isZipPath(p: string): boolean {
  return p.toLowerCase().endsWith('.zip');
}

function knowledgeSources(input: BundleExportInput): BundleKnowledgeSource[] {
  return input.knowledge ?? [];
}

function knowledgeDirName(k: BundleKnowledgeSource): string {
  return k.dir_name?.trim() || path.basename(k.dir);
}

function manifestFor(input: BundleExportInput): ResourceBundleManifest {
  const items: ResourceBundleManifestItem[] = [
    ...input.personas.map((p) => ({
      type: 'persona' as const,
      id: p.persona_id,
      name: p.name,
      content_hash: personaContentHash(p),
    })),
    ...input.templates.map((t) => ({
      type: 'prompt_template' as const,
      id: t.template_id,
      name: t.title,
      content_hash: promptTemplateContentHash(t),
    })),
    ...input.skills.map((s) => ({
      type: 'skill_package' as const,
      id: s.id,
      name: s.name,
      version: s.version,
      content_hash: s.content_hash,
    })),
    ...input.tools.map((t) => ({
      type: 'tool_package' as const,
      id: t.id,
      name: t.name,
      version: t.version,
      content_hash: t.content_hash,
    })),
    ...knowledgeSources(input).map((k) => ({
      type: 'knowledge_bundle' as const,
      id: k.id,
      name: k.name,
      content_hash: k.content_hash,
      entry_file: k.entry_file,
      doc_count: k.doc_count,
      dir_name: knowledgeDirName(k),
    })),
  ];

  return {
    format: RESOURCE_BUNDLE_FORMAT,
    version: 1,
    generated_at: input.now,
    generated_by: input.label,
    items,
  };
}

/**
 * Arquivos "sintéticos" do bundle (manifesto + os dois JSON). As pastas de pacote não
 * entram aqui: são copiadas/zipadas direto da origem, sem passar pela memória.
 */
function bundleFiles(input: BundleExportInput, manifest: ResourceBundleManifest): { rel: string; data: Buffer }[] {
  const files = [
    { rel: RESOURCE_BUNDLE_MANIFEST_FILE, data: Buffer.from(JSON.stringify(manifest, null, 2), 'utf8') },
  ];
  if (input.personas.length > 0) {
    files.push({ rel: BUNDLE_PERSONAS_FILE, data: Buffer.from(serializePersonas(input.personas), 'utf8') });
  }
  if (input.templates.length > 0) {
    files.push({
      rel: BUNDLE_TEMPLATES_FILE,
      data: Buffer.from(serializePromptTemplates(input.templates), 'utf8'),
    });
  }
  return files;
}

/** Pastas de pacote a copiar, como pares (prefixo no bundle, pasta de origem). */
function packageDirs(input: BundleExportInput): { prefix: string; dir: string }[] {
  return [
    ...input.skills.map((s) => ({ prefix: `${BUNDLE_SKILLS_DIR}/${path.basename(s.dir)}`, dir: s.dir })),
    ...input.tools.map((t) => ({ prefix: `${BUNDLE_TOOLS_DIR}/${path.basename(t.dir)}`, dir: t.dir })),
    ...knowledgeSources(input).map((k) => ({
      prefix: `${BUNDLE_KNOWLEDGE_DIR}/${knowledgeDirName(k)}`,
      dir: k.dir,
    })),
  ];
}

/**
 * Grava o bundle em `destPath`. Termina em `.zip` → arquivo único; caso contrário, pasta.
 * A pasta de destino precisa não existir ou estar vazia: sobrescrever silenciosamente o
 * que já está lá seria destrutivo demais para uma ação de exportação.
 */
export function writeResourceBundle(input: BundleExportInput, destPath: string): ResourceBundleExportResult {
  const manifest = manifestFor(input);
  if (manifest.items.length === 0) throw new Error('Selecione ao menos um recurso para exportar.');

  const files = bundleFiles(input, manifest);
  const dirs = packageDirs(input);

  for (const { dir } of dirs) {
    if (!fs.existsSync(dir)) {
      throw new Error(`A pasta do pacote não existe mais: ${dir}. Atualize a lista de recursos e tente de novo.`);
    }
  }

  if (isZipPath(destPath)) {
    const entries: ZipEntry[] = [
      ...files.map((f) => ({ path: f.rel, data: f.data })),
      ...dirs.flatMap(({ prefix, dir }) => zipEntriesFromDir(dir, prefix)),
    ];
    fs.mkdirSync(path.dirname(path.resolve(destPath)), { recursive: true });
    fs.writeFileSync(destPath, buildZip(entries));
  } else {
    const root = path.resolve(destPath);
    if (fs.existsSync(root) && fs.readdirSync(root).length > 0) {
      throw new Error(`A pasta de destino já existe e não está vazia: ${root}.`);
    }
    fs.mkdirSync(root, { recursive: true });
    for (const f of files) fs.writeFileSync(path.join(root, f.rel), f.data);
    for (const { prefix, dir } of dirs) {
      const target = path.join(root, ...prefix.split('/'));
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.cpSync(dir, target, { recursive: true });
    }
  }

  return { path: destPath, manifest };
}

/**
 * Bundle aberto para leitura. Zip vira uma pasta temporária; pasta é usada no lugar.
 * `cleanup()` só remove o que este módulo criou — nunca a pasta escolhida pelo usuário.
 */
export interface OpenedBundle {
  root: string;
  fromZip: boolean;
  cleanup: () => void;
}

export function openResourceBundle(bundlePath: string): OpenedBundle {
  let stat: fs.Stats;
  try {
    stat = fs.statSync(bundlePath);
  } catch {
    throw new Error(`Pacote não encontrado: ${bundlePath}`);
  }

  if (stat.isDirectory()) {
    return { root: path.resolve(bundlePath), fromZip: false, cleanup: () => {} };
  }

  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-bundle-'));
  try {
    extractZip(readZip(fs.readFileSync(bundlePath)), temp);
  } catch (err) {
    fs.rmSync(temp, { recursive: true, force: true });
    throw err;
  }
  return {
    root: temp,
    fromZip: true,
    cleanup: () => fs.rmSync(temp, { recursive: true, force: true }),
  };
}

/** Lê e valida `bundle.json`. Mensagens em pt-BR, acionáveis. */
export function readBundleManifest(root: string): ResourceBundleManifest {
  const file = path.join(root, RESOURCE_BUNDLE_MANIFEST_FILE);
  let text: string;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch {
    throw new Error(`A pasta escolhida não é um pacote de recursos (falta ${RESOURCE_BUNDLE_MANIFEST_FILE}).`);
  }
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error(`${RESOURCE_BUNDLE_MANIFEST_FILE} não é um JSON válido.`);
  }
  const parsed = ResourceBundleManifest.safeParse(raw);
  if (!parsed.success) {
    const candidate = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : null;
    const foundFormat = candidate?.format;
    const foundVersion = candidate?.version;
    if (foundFormat !== RESOURCE_BUNDLE_FORMAT || foundVersion !== 1) {
      const found = [
        `formato ${JSON.stringify(foundFormat ?? '(ausente)')}`,
        `versão ${JSON.stringify(foundVersion ?? '(ausente)')}`,
      ].join(', ');
      const legacyHint =
        foundFormat === 'gearcase-resource-bundle'
          ? ' Este pacote usa o formato antigo Gearcase; exporte-o novamente numa versão atual do PLEIADES.'
          : '';
      throw new Error(
        `${RESOURCE_BUNDLE_MANIFEST_FILE} incompatível: encontrado ${found}; ` +
          `esperado formato "${RESOURCE_BUNDLE_FORMAT}", versão 1.${legacyHint}`,
      );
    }
    const invalidFields = [...new Set(parsed.error.issues.map((issue) => issue.path.join('.') || '(raiz)'))];
    throw new Error(
      `${RESOURCE_BUNDLE_MANIFEST_FILE} tem campo(s) inválido(s): ${invalidFields.join(', ')}. ` +
        'Exporte o pacote novamente ou corrija o manifesto antes de importar.',
    );
  }
  return parsed.data;
}

/** Subpasta do bundle por tipo baseado em pasta. */
const BUNDLE_DIR_BY_TYPE = {
  skill_package: BUNDLE_SKILLS_DIR,
  tool_package: BUNDLE_TOOLS_DIR,
  knowledge_bundle: BUNDLE_KNOWLEDGE_DIR,
} as const;

export type BundleDirItemType = keyof typeof BUNDLE_DIR_BY_TYPE;

/** Caminho da pasta de um pacote dentro do bundle, validado contra travessia. */
export function bundlePackageDir(root: string, type: BundleDirItemType, dirName: string): string {
  const rel = normalizeZipPath(`${BUNDLE_DIR_BY_TYPE[type]}/${dirName}`);
  const target = path.resolve(root, rel);
  const check = path.relative(path.resolve(root), target);
  if (check === '' || check.startsWith('..') || path.isAbsolute(check)) {
    throw new Error(`Caminho de pacote inválido no bundle: "${dirName}".`);
  }
  return target;
}

/**
 * Nome da pasta de um pacote dentro do bundle, derivado do id do manifesto.
 * Os ids são `sk_<pasta>` e `tool_<pasta>` (ver `readSkillManifest`/`readToolPackage`),
 * então a pasta é recuperável do id sem depender de um campo extra no manifesto.
 */
export function packageDirNameFromId(item: ResourceBundleManifestItem): string {
  if (item.type === 'skill_package') return item.id.replace(/^sk_/, '');
  if (item.type === 'tool_package') return item.id.replace(/^tool_/, '');
  // Wiki: o id (`kb_…`) é gerado na máquina de origem e não diz nada sobre a pasta, então
  // o nome vem explícito do manifesto. Sem ele, não há como localizar a pasta no bundle.
  if (item.type === 'knowledge_bundle') {
    const dirName = item.dir_name?.trim();
    if (!dirName) throw new Error(`A wiki "${item.name}" está no manifesto sem "dir_name".`);
    return dirName;
  }
  throw new Error(`Item do tipo ${item.type} não é um pacote baseado em pasta.`);
}

/** Um recurso já presente na máquina, para o cálculo de conflito. */
export interface LocalResourceEntry {
  id: string;
  name: string;
  content_hash: string;
}

export type LocalResourceIndex = Record<ResourceBundleItemType, LocalResourceEntry[]>;

/**
 * Classifica cada item do manifesto contra o que já existe localmente:
 *
 * - `same_id` — já existe com o mesmo id, **ou** com o mesmo nome e conteúdo idêntico
 *   (item já instalado; o default `skip` é o que o usuário quer);
 * - `same_name_different_content` — mesmo nome, conteúdo divergente (provável versão
 *   diferente) — é aqui que a escolha substituir/duplicar importa;
 * - `none` — item novo.
 */
export function computeBundleConflicts(
  manifest: ResourceBundleManifest,
  local: LocalResourceIndex,
): ResourceBundleConflict[] {
  return manifest.items.map((item) => {
    const candidates = local[item.type] ?? [];
    if (candidates.some((c) => c.id === item.id)) {
      return { item, local_match: 'same_id' as const };
    }
    const sameName = candidates.filter((c) => c.name === item.name);
    if (sameName.length === 0) return { item, local_match: 'none' as const };
    if (sameName.some((c) => c.content_hash === item.content_hash)) {
      return { item, local_match: 'same_id' as const };
    }
    return { item, local_match: 'same_name_different_content' as const };
  });
}

/**
 * Deriva um nome de pasta livre a partir de `base`, para a resolução "duplicar".
 * `exists` é injetado para manter a função testável sem tocar o disco.
 */
export function nextAvailableDirName(base: string, exists: (name: string) => boolean): string {
  if (!exists(base)) return base;
  for (let i = 2; i < 1000; i++) {
    const candidate = `${base}-${i}`;
    if (!exists(candidate)) return candidate;
  }
  throw new Error(`Não foi possível derivar um nome livre para "${base}".`);
}

/* ── orquestração do import ──────────────────────────────────────────────────
 * Fica aqui, e não no `realBackend`, para poder ser exercitada em teste sem
 * Electron. A superfície é o mínimo que o `JsonStore` já oferece — nada de novo
 * é criado para o bundle, e os installers usados são os mesmos da F7.
 */

export interface BundleResourceStore {
  listPersonas(): Persona[];
  listPromptTemplates(): PromptTemplate[];
  listSkillPackages(): { skill_package_id: string; name: string; install_path: string }[];
  listToolPackages(): { tool_package_id: string; name: string; install_path: string; hash: string }[];
  savePersona(input: SavePersonaInput): Persona;
  savePromptTemplate(input: SavePromptTemplateInput): PromptTemplate;
  skillDirNames(): string[];
  toolDirNames(): string[];
  installSkillPackageFromDir(
    srcDir: string,
    destName: string,
    options?: { overwrite?: boolean; validate?: (dir: string) => void },
  ): unknown;
  installToolPackageFromDir(
    srcDir: string,
    destName: string,
    options?: { overwrite?: boolean; validate?: (dir: string) => void },
  ): unknown;

  /* ── wikis do Workspace (F19 Fase 3) ──────────────────────────────────────
   * Opcionais: um store que não as implementa continua importando bundles sem
   * wiki. Um bundle COM wiki contra esse store falha só naquele item, com
   * mensagem explícita, em vez de instalar pela metade.
   */
  listWorkspaceKnowledge?(): { bundle_id: string; name: string; root_path: string }[];
  knowledgeDirNames?(): string[];
  /**
   * Copia a pasta para a raiz de conhecimento do Workspace ativo e registra a wiki
   * pelo mesmo caminho de `registerKnowledgeBundle` — mesma validação de sumário OKF,
   * mesma contagem de páginas. Estar num bundle não pula nenhuma etapa.
   */
  installWorkspaceKnowledgeFromDir?(
    srcDir: string,
    destName: string,
    options: {
      name: string;
      entry_file?: string;
      overwrite?: boolean;
      validate?: (dir: string) => void;
    },
  ): unknown;
}

/** Índice do que já existe localmente, para o cálculo de conflito do preview. */
export function localResourceIndex(store: BundleResourceStore): LocalResourceIndex {
  return {
    persona: store.listPersonas().map((p) => ({
      id: p.persona_id,
      name: p.name,
      content_hash: personaContentHash(p),
    })),
    prompt_template: store.listPromptTemplates().map((t) => ({
      id: t.template_id,
      name: t.title,
      content_hash: promptTemplateContentHash(t),
    })),
    skill_package: store.listSkillPackages().map((s) => ({
      id: s.skill_package_id,
      name: s.name,
      content_hash: hashPackageDir(s.install_path),
    })),
    tool_package: store.listToolPackages().map((t) => ({
      id: t.tool_package_id,
      name: t.name,
      content_hash: t.hash || hashPackageDir(t.install_path),
    })),
    knowledge_bundle: (store.listWorkspaceKnowledge?.() ?? []).map((k) => ({
      id: k.bundle_id,
      name: k.name,
      content_hash: hashPackageDir(k.root_path),
    })),
  };
}

interface ImportCache {
  personas?: Persona[];
  templates?: PromptTemplate[];
}

/**
 * Importa um item do bundle já aberto. Devolve `true` se instalou, `false` se pulou.
 *
 * Semântica de `overwrite` para persona/template: o recurso local é **atualizado no
 * lugar**, preservando seu id. Isso mantém íntegras as referências que apontam para ele
 * (p.ex. `PromptTemplate.persona_id`); trocar o id para poder marcar `origin='imported'`
 * quebraria esses vínculos silenciosamente.
 */

/**
 * Validador opcional rodado com o pacote já materializado e **antes** de ser efetivado.
 * Lançar aqui desfaz a instalação daquele item (F8 — checagem do manifesto).
 */
export type BundlePackageValidator = (dir: string, label: string, type: BundleDirItemType) => void;

export function importBundleItem(
  store: BundleResourceStore,
  root: string,
  item: ResourceBundleManifestItem,
  resolution: ResourceBundleConflictResolution,
  cache: ImportCache,
  validatePackage?: BundlePackageValidator,
): boolean {
  if (resolution === 'skip') return false;

  if (item.type === 'persona') {
    cache.personas ??= parsePersonasExport(fs.readFileSync(path.join(root, BUNDLE_PERSONAS_FILE), 'utf8'));
    const incoming = cache.personas.find((p) => p.persona_id === item.id);
    if (!incoming) throw new Error(`A persona "${item.name}" não está em ${BUNDLE_PERSONAS_FILE}.`);
    const local = store.listPersonas();
    const target =
      resolution === 'overwrite'
        ? (local.find((p) => p.persona_id === item.id) ?? local.find((p) => p.name === item.name))
        : undefined;
    if (target?.origin === 'system') {
      throw new Error(`"${item.name}" é uma persona do sistema e não pode ser substituída.`);
    }
    const { persona_id: _drop, ...fields } = incoming;
    store.savePersona({
      ...fields,
      ...(target ? { persona_id: target.persona_id } : {}),
      name: resolution === 'duplicate' ? `${incoming.name} (importado)` : incoming.name,
      origin: 'imported',
    });
    return true;
  }

  if (item.type === 'prompt_template') {
    cache.templates ??= parsePromptTemplatesExport(fs.readFileSync(path.join(root, BUNDLE_TEMPLATES_FILE), 'utf8'));
    const incoming = cache.templates.find((t) => t.template_id === item.id);
    if (!incoming) throw new Error(`O template "${item.name}" não está em ${BUNDLE_TEMPLATES_FILE}.`);
    const local = store.listPromptTemplates();
    const target =
      resolution === 'overwrite'
        ? (local.find((t) => t.template_id === item.id) ?? local.find((t) => t.title === item.name))
        : undefined;
    const { template_id: _drop, ...fields } = incoming;
    store.savePromptTemplate({
      ...fields,
      ...(target ? { template_id: target.template_id } : {}),
      title: resolution === 'duplicate' ? `${incoming.title} (importado)` : incoming.title,
      origin: 'imported',
    });
    return true;
  }

  // skill_package / tool_package — passam pelos installers da F7, com os mesmos gates
  // (validação de manifesto, hash, selo de origem). Estar num bundle não pula nenhuma
  // etapa: só decide o nome de destino e se sobrescreve.
  const dirName = packageDirNameFromId(item);
  const srcDir = bundlePackageDir(root, item.type, dirName);
  if (!fs.existsSync(srcDir)) {
    throw new Error(`O pacote "${item.name}" está no manifesto mas não no arquivo (${dirName}).`);
  }

  if (item.type === 'knowledge_bundle') {
    if (!store.installWorkspaceKnowledgeFromDir) {
      throw new Error(
        `Esta versão não instala wikis vindas de pacote; a wiki "${item.name}" foi ignorada.`,
      );
    }
    const taken = new Set(store.knowledgeDirNames?.() ?? []);
    const dest = resolution === 'duplicate' ? nextAvailableDirName(dirName, (n) => taken.has(n)) : dirName;
    store.installWorkspaceKnowledgeFromDir(srcDir, dest, {
      name: resolution === 'duplicate' ? `${item.name} (importado)` : item.name,
      entry_file: item.entry_file,
      overwrite: resolution === 'overwrite',
      validate: validatePackage && ((dir) => validatePackage(dir, item.name, 'knowledge_bundle')),
    });
    return true;
  }

  if (item.type === 'skill_package') {
    const taken = new Set(store.skillDirNames());
    const dest = resolution === 'duplicate' ? nextAvailableDirName(dirName, (n) => taken.has(n)) : dirName;
    store.installSkillPackageFromDir(srcDir, dest, {
      overwrite: resolution === 'overwrite',
      validate: validatePackage && ((dir) => validatePackage(dir, item.name, 'skill_package')),
    });
  } else {
    const taken = new Set(store.toolDirNames());
    const dest = resolution === 'duplicate' ? nextAvailableDirName(dirName, (n) => taken.has(n)) : dirName;
    store.installToolPackageFromDir(srcDir, dest, {
      overwrite: resolution === 'overwrite',
      validate: validatePackage && ((dir) => validatePackage(dir, item.name, 'tool_package')),
    });
  }
  return true;
}

/**
 * Ids de skill/ferramenta citados por personas do bundle que não existem nesta máquina.
 * Não bloqueia o import (§3) — a UI mostra como aviso.
 */
export function missingBundleReferences(store: BundleResourceStore, cache: ImportCache): string[] {
  if (!cache.personas) return [];
  const knownSkills = new Set(store.listSkillPackages().map((s) => s.skill_package_id));
  const knownTools = new Set(store.listToolPackages().map((t) => t.tool_package_id));
  const missing = new Set<string>();
  for (const persona of cache.personas) {
    for (const id of persona.enabled_skill_ids) if (!knownSkills.has(id)) missing.add(id);
    for (const id of persona.enabled_tool_ids) if (!knownTools.has(id)) missing.add(id);
  }
  return [...missing];
}

/**
 * Percorre o manifesto aplicando as resoluções escolhidas. Um item que falha não
 * interrompe os demais: o resultado traz o que entrou, o que foi pulado e os erros.
 */
export function importBundleItems(
  store: BundleResourceStore,
  root: string,
  manifest: ResourceBundleManifest,
  resolutions: Record<string, ResourceBundleConflictResolution>,
  validatePackage?: BundlePackageValidator,
): ResourceBundleImportResult {
  const conflicts = computeBundleConflicts(manifest, localResourceIndex(store));
  const cache: ImportCache = {};
  const imported: ResourceBundleManifestItem[] = [];
  const skipped: ResourceBundleManifestItem[] = [];
  const errors: ResourceBundleImportError[] = [];

  for (const item of manifest.items) {
    const conflict = conflicts.find((c) => c.item.id === item.id && c.item.type === item.type);
    // Sem conflito o item entra direto; com conflito, o default é o mais conservador.
    const resolution: ResourceBundleConflictResolution =
      conflict && conflict.local_match !== 'none' ? (resolutions[item.id] ?? 'skip') : 'overwrite';
    try {
      if (importBundleItem(store, root, item, resolution, cache, validatePackage)) imported.push(item);
      else skipped.push(item);
    } catch (err) {
      errors.push({ item, message: (err as Error).message });
    }
  }

  return {
    imported,
    skipped,
    errors,
    missing_references: missingBundleReferences(store, cache),
    // O instalador Pack v2 (main process) preenche este campo. A camada F9 continua
    // deliberadamente alheia a rede e a binários gerenciados.
    managed_dependencies: [],
  };
}
