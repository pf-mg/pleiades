/**
 * Round-trip real do pacote de recursos (F9 §9 — critérios de aceite).
 *
 * Exercita a pilha de verdade: `JsonStore` (com os installers da F7) → bundle em disco →
 * `JsonStore` de uma "máquina limpa" → import. O único ponto simulado é `$HOME`, que
 * aponta para um diretório temporário — `dataDir()` deriva daí, então nenhum teste toca
 * o `~/.pleiades` do usuário.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { JsonStore } from './json-store';
import {
  computeBundleConflicts,
  importBundleItems,
  localResourceIndex,
  openResourceBundle,
  readBundleManifest,
  writeResourceBundle,
} from './resource-bundle';

const bundle = {
  computeBundleConflicts,
  importBundleItems,
  localResourceIndex,
  openResourceBundle,
  readBundleManifest,
  writeResourceBundle,
};

const roots: string[] = [];
const ORIGINAL_HOME = process.env.HOME;

function tempDir(prefix = 'pleiades-e2e-'): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  roots.push(dir);
  return dir;
}

/**
 * Uma "máquina" é um `~/.pleiades` próprio. O `JsonStore` resolve `dataDir()` no
 * construtor e `os.homedir()` respeita `$HOME` no POSIX, então trocar o HOME logo antes
 * de instanciar basta para isolar as duas pontas do round-trip — sem tocar o
 * `~/.pleiades` real do usuário.
 */
function machine(home: string): { store: JsonStore; bundle: typeof bundle } {
  process.env.HOME = home;
  const store = new JsonStore();
  process.env.HOME = ORIGINAL_HOME;
  return { store, bundle };
}

function writeSkill(dir: string, name: string, body: string): string {
  const target = join(dir, name);
  mkdirSync(target, { recursive: true });
  writeFileSync(join(target, 'SKILL.md'), `---\nname: ${name}\nversion: 1.0.0\n---\n${body}`, 'utf8');
  return target;
}

function writeTool(dir: string, name: string, version: string): string {
  const target = join(dir, name);
  mkdirSync(target, { recursive: true });
  writeFileSync(
    join(target, 'tool.json'),
    JSON.stringify({
      name: name.replace(/-/g, '_'),
      title: `Ferramenta ${name}`,
      description: 'ferramenta de teste do bundle',
      version,
      parameters: { type: 'object' },
      execution: { kind: 'subprocess', command: ['echo', 'ok'], timeout_seconds: 5, output: 'text' },
      permissions: { filesystem: 'none', network: false, runs_external_binary: false },
    }),
    'utf8',
  );
  writeFileSync(join(target, 'run.sh'), 'echo ok', 'utf8');
  return target;
}

beforeEach(() => {
  process.env.HOME = ORIGINAL_HOME;
});

afterEach(() => {
  process.env.HOME = ORIGINAL_HOME;
});

afterEach(() => {
  for (const dir of roots.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe('F9 — exportar numa máquina e importar noutra', () => {
  it('leva assistente, prompt, skill e ferramenta num .zip e reconstrói tudo do outro lado', async () => {
    /* ── máquina de origem ── */
    const originHome = tempDir('pleiades-origem-');
    const origin = machine(originHome);
    const staging = tempDir('pleiades-staging-');

    const persona = origin.store.savePersona({
      name: 'Perito de Áudio',
      system_prompt: 'Você é um perito em áudio forense.',
      secrecy_ceiling: 'local_strict',
      icon: '🎧',
    });
    const template = origin.store.savePromptTemplate({
      title: 'Laudo de degravação',
      body: 'Degrave o arquivo {{arquivo}} e produza o laudo.',
      area: 'Perícia',
    });
    const skill = origin.store.installSkillPackage({
      kind: 'folder',
      location: writeSkill(staging, 'analise-audio', 'Como analisar áudio.'),
    });
    const tool = origin.store.installToolPackage({
      kind: 'folder',
      location: writeTool(staging, 'converter-audio', '2.1.0'),
    });

    const dest = join(tempDir('pleiades-saida-'), 'kit-pericia.zip');
    const exported = origin.bundle.writeResourceBundle(
      {
        personas: [persona],
        templates: [template],
        skills: [
          {
            id: skill.skill_package_id,
            name: skill.name,
            version: skill.version,
            dir: skill.install_path,
            content_hash: 'h-skill',
          },
        ],
        tools: [
          {
            id: tool.tool_package_id,
            name: tool.name,
            version: tool.version,
            dir: tool.install_path,
            content_hash: tool.hash,
          },
        ],
        label: 'Kit de perícia de áudio',
        now: new Date().toISOString(),
      },
      dest,
    );

    expect(exported.manifest.items).toHaveLength(4);
    expect(existsSync(dest)).toBe(true);

    /* ── máquina de destino, limpa ── */
    const targetHome = tempDir('pleiades-destino-');
    const target = machine(targetHome);

    expect(target.store.listSkillPackages()).toHaveLength(0);
    expect(target.store.listToolPackages()).toHaveLength(0);

    const opened = target.bundle.openResourceBundle(dest);
    try {
      const manifest = target.bundle.readBundleManifest(opened.root);
      expect(manifest.generated_by).toBe('Kit de perícia de áudio');

      // Máquina limpa: nada colide, então nada é pulado.
      const conflicts = target.bundle.computeBundleConflicts(
        manifest,
        target.bundle.localResourceIndex(target.store),
      );
      expect(conflicts.every((c) => c.local_match === 'none')).toBe(true);

      const result = target.bundle.importBundleItems(target.store, opened.root, manifest, {});
      expect(result.errors).toEqual([]);
      expect(result.imported).toHaveLength(4);
    } finally {
      opened.cleanup();
    }

    const importedPersona = target.store.listPersonas().find((p) => p.name === 'Perito de Áudio');
    expect(importedPersona?.system_prompt).toBe('Você é um perito em áudio forense.');
    expect(importedPersona?.secrecy_ceiling).toBe('local_strict');
    expect(importedPersona?.origin).toBe('imported');

    const importedTemplate = target.store.listPromptTemplates().find((t) => t.title === 'Laudo de degravação');
    expect(importedTemplate?.body).toContain('{{arquivo}}');
    expect(importedTemplate?.origin).toBe('imported');

    const importedSkill = target.store.listSkillPackages()[0];
    expect(importedSkill?.name).toBe('analise-audio');
    expect(readFileSync(join(importedSkill!.install_path, 'SKILL.md'), 'utf8')).toContain('Como analisar áudio.');

    const importedTool = target.store.listToolPackages()[0];
    expect(importedTool?.version).toBe('2.1.0');
    // O selo de origem é recalculado na instalação — o pacote passou pelo gate da F7.
    expect(importedTool?.hash).toHaveLength(64);
    expect(importedTool?.enabled).toBe(true);
  });

  it('respeita pular / substituir / duplicar quando o recurso já existe', async () => {
    const originHome = tempDir('pleiades-origem2-');
    const origin = machine(originHome);
    const staging = tempDir('pleiades-staging2-');

    const persona = origin.store.savePersona({ name: 'Analista', system_prompt: 'versão do pacote' });
    const skill = origin.store.installSkillPackage({
      kind: 'folder',
      location: writeSkill(staging, 'kit-skill', 'conteúdo do pacote'),
    });
    const dest = join(tempDir('pleiades-saida2-'), 'kit');
    origin.bundle.writeResourceBundle(
      {
        personas: [persona],
        templates: [],
        skills: [
          {
            id: skill.skill_package_id,
            name: skill.name,
            version: skill.version,
            dir: skill.install_path,
            content_hash: 'h',
          },
        ],
        tools: [],
        label: '',
        now: new Date().toISOString(),
      },
      dest,
    );

    /* Destino já tem uma persona com o MESMO nome e conteúdo diferente, e uma skill
       na mesma pasta — os dois tipos de conflito que a UI precisa mostrar. */
    const targetHome = tempDir('pleiades-destino2-');
    const target = machine(targetHome);
    const localStaging = tempDir('pleiades-local2-');
    target.store.savePersona({ name: 'Analista', system_prompt: 'versão local, não perder' });
    target.store.installSkillPackage({
      kind: 'folder',
      location: writeSkill(localStaging, 'kit-skill', 'conteúdo local'),
    });

    const opened = target.bundle.openResourceBundle(dest);
    try {
      const manifest = target.bundle.readBundleManifest(opened.root);
      const conflicts = target.bundle.computeBundleConflicts(
        manifest,
        target.bundle.localResourceIndex(target.store),
      );
      const personaConflict = conflicts.find((c) => c.item.type === 'persona');
      const skillConflict = conflicts.find((c) => c.item.type === 'skill_package');
      expect(personaConflict?.local_match).toBe('same_name_different_content');
      expect(skillConflict?.local_match).toBe('same_id');

      // 1) pular preserva o local
      const skipped = target.bundle.importBundleItems(target.store, opened.root, manifest, {});
      expect(skipped.imported).toHaveLength(0);
      expect(skipped.skipped).toHaveLength(2);
      expect(target.store.listPersonas().find((p) => p.name === 'Analista')?.system_prompt).toBe(
        'versão local, não perder',
      );

      // 2) duplicar cria um novo, sem tocar no existente
      const dup = target.bundle.importBundleItems(target.store, opened.root, manifest, {
        [personaConflict!.item.id]: 'duplicate',
        [skillConflict!.item.id]: 'duplicate',
      });
      expect(dup.errors).toEqual([]);
      expect(target.store.listPersonas().find((p) => p.name === 'Analista')?.system_prompt).toBe(
        'versão local, não perder',
      );
      expect(target.store.listPersonas().some((p) => p.name === 'Analista (importado)')).toBe(true);
      expect(target.store.listSkillPackages().map((s) => s.install_path).some((p) => p.endsWith('kit-skill-2'))).toBe(
        true,
      );

      // 3) substituir atualiza o local no lugar, preservando o id
      const localId = target.store.listPersonas().find((p) => p.name === 'Analista')!.persona_id;
      const over = target.bundle.importBundleItems(target.store, opened.root, manifest, {
        [personaConflict!.item.id]: 'overwrite',
        [skillConflict!.item.id]: 'overwrite',
      });
      expect(over.errors).toEqual([]);
      const replaced = target.store.listPersonas().find((p) => p.persona_id === localId);
      expect(replaced?.system_prompt).toBe('versão do pacote');
      expect(readFileSync(join(target.store.listSkillPackages()[0]!.install_path, 'SKILL.md'), 'utf8')).toContain(
        'conteúdo do pacote',
      );
    } finally {
      opened.cleanup();
    }
  });

  it('importa persona que cita ferramenta ausente, com aviso e sem bloquear', async () => {
    const originHome = tempDir('pleiades-origem3-');
    const origin = machine(originHome);
    const persona = origin.store.savePersona({
      name: 'Depende de Ferramenta',
      system_prompt: 'x',
      enabled_tool_ids: ['tool_que_nao_existe'],
    });
    const dest = join(tempDir('pleiades-saida3-'), 'kit');
    origin.bundle.writeResourceBundle(
      { personas: [persona], templates: [], skills: [], tools: [], label: '', now: new Date().toISOString() },
      dest,
    );

    const target = machine(tempDir('pleiades-destino3-'));
    const opened = target.bundle.openResourceBundle(dest);
    try {
      const manifest = target.bundle.readBundleManifest(opened.root);
      const result = target.bundle.importBundleItems(target.store, opened.root, manifest, {});
      expect(result.imported).toHaveLength(1);
      expect(result.errors).toEqual([]);
      expect(result.missing_references).toContain('tool_que_nao_existe');
    } finally {
      opened.cleanup();
    }
  });

  it('um pacote com tool.json inválido falha sozinho, sem derrubar o resto do bundle', async () => {
    const originHome = tempDir('pleiades-origem4-');
    const origin = machine(originHome);
    const persona = origin.store.savePersona({ name: 'OK', system_prompt: 'entra normalmente' });

    const dest = join(tempDir('pleiades-saida4-'), 'kit');
    origin.bundle.writeResourceBundle(
      { personas: [persona], templates: [], skills: [], tools: [], label: '', now: new Date().toISOString() },
      dest,
    );

    // Injeta no bundle um pacote quebrado, como se o remetente tivesse mexido à mão.
    const brokenDir = join(dest, 'tools', 'quebrada');
    mkdirSync(brokenDir, { recursive: true });
    writeFileSync(join(brokenDir, 'tool.json'), '{ isto não é json', 'utf8');
    const manifestPath = join(dest, 'bundle.json');
    const manifest = JSON.parse(readFileSync(manifestPath, 'utf8')) as { items: unknown[] };
    manifest.items.push({ type: 'tool_package', id: 'tool_quebrada', name: 'Quebrada', version: '1', content_hash: 'h' });
    writeFileSync(manifestPath, JSON.stringify(manifest), 'utf8');

    const target = machine(tempDir('pleiades-destino4-'));
    const opened = target.bundle.openResourceBundle(dest);
    try {
      const parsed = target.bundle.readBundleManifest(opened.root);
      const result = target.bundle.importBundleItems(target.store, opened.root, parsed, {});
      expect(result.imported.map((i) => i.type)).toEqual(['persona']);
      expect(result.errors).toHaveLength(1);
      expect(result.errors[0]?.item.name).toBe('Quebrada');
      // O gate da F7 barrou antes de instalar: nada quebrado no dir gerenciado.
      expect(target.store.listToolPackages()).toHaveLength(0);
    } finally {
      opened.cleanup();
    }
  });
});
