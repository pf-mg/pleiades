import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import {
  parsePersonasExport,
  parsePromptTemplatesExport,
  personaContentHash,
  promptTemplateContentHash,
  type Persona,
  type PromptTemplate,
  type ResourceBundleManifest,
} from '@pleiades/contracts';
import {
  computeBundleConflicts,
  importBundleItem,
  nextAvailableDirName,
  openResourceBundle,
  packageDirNameFromId,
  readBundleManifest,
  writeResourceBundle,
  type BundleExportInput,
  type BundleResourceStore,
  type LocalResourceIndex,
} from './resource-bundle';

const roots: string[] = [];
function tempDir(): string {
  const dir = mkdtempSync(join(tmpdir(), 'pleiades-bundle-test-'));
  roots.push(dir);
  return dir;
}

afterAll(() => {
  for (const dir of roots) rmSync(dir, { recursive: true, force: true });
});

const NOW = '2026-07-25T12:00:00.000Z';

function persona(overrides: Partial<Persona> = {}): Persona {
  return {
    persona_id: 'psn_1',
    workspace_id: null,
    name: 'Perito de Áudio',
    description: 'Análise forense de áudio',
    icon: '🎧',
    color: 'violet',
    system_prompt: 'Você é um perito em áudio.',
    starter_questions: ['Qual o formato do arquivo?'],
    default_provider: null,
    default_model: null,
    secrecy_ceiling: 'local_strict',
    enabled_skill_ids: [],
    enabled_tool_ids: [],
    knowledge_bundle_ids: [],
    origin: 'local',
    last_used_at: null,
    created_at: NOW,
    updated_at: NOW,
    ...overrides,
  };
}

function template(overrides: Partial<PromptTemplate> = {}): PromptTemplate {
  return {
    template_id: 'tpl_1',
    workspace_id: 'default',
    title: 'Laudo de degravação',
    description: '',
    area: 'Perícia',
    tags: ['audio'],
    body: 'Degrave o arquivo {{arquivo}}.',
    fields: [],
    persona_id: null,
    preferred_model: null,
    origin: 'local',
    created_at: NOW,
    updated_at: NOW,
    usage_count: 0,
    ...overrides,
  };
}

function makePackageDir(name: string, files: Record<string, string>): string {
  const parent = tempDir();
  const dir = join(parent, name);
  for (const [rel, content] of Object.entries(files)) {
    const abs = join(dir, rel);
    mkdirSync(join(abs, '..'), { recursive: true });
    writeFileSync(abs, content, 'utf8');
  }
  return dir;
}

function exportInput(overrides: Partial<BundleExportInput> = {}): BundleExportInput {
  return { personas: [], templates: [], skills: [], tools: [], label: 'Kit de teste', now: NOW, ...overrides };
}

describe('writeResourceBundle — pasta', () => {
  it('grava manifesto, personas, templates e as pastas de pacote', () => {
    const skillDir = makePackageDir('minha-skill', { 'SKILL.md': '---\nname: minha-skill\n---\ncorpo' });
    const toolDir = makePackageDir('minha-tool', { 'tool.json': '{"name":"minha_tool"}', 'run.py': 'print(1)' });
    const dest = join(tempDir(), 'kit');

    const result = writeResourceBundle(
      exportInput({
        personas: [persona()],
        templates: [template()],
        skills: [{ id: 'sk_minha-skill', name: 'minha-skill', version: '1.0.0', dir: skillDir, content_hash: 'h1' }],
        tools: [{ id: 'tool_minha-tool', name: 'minha_tool', version: '2.0.0', dir: toolDir, content_hash: 'h2' }],
      }),
      dest,
    );

    expect(result.manifest.items).toHaveLength(4);
    expect(result.manifest.generated_by).toBe('Kit de teste');
    expect(existsSync(join(dest, 'bundle.json'))).toBe(true);
    expect(existsSync(join(dest, 'skills/minha-skill/SKILL.md'))).toBe(true);
    expect(readFileSync(join(dest, 'tools/minha-tool/run.py'), 'utf8')).toBe('print(1)');

    // Os dois JSON usam exatamente o formato das exportações por tipo (F2/F9 fase 1).
    expect(parsePersonasExport(readFileSync(join(dest, 'personas.json'), 'utf8'))).toHaveLength(1);
    expect(parsePromptTemplatesExport(readFileSync(join(dest, 'prompt_templates.json'), 'utf8'))).toHaveLength(1);
  });

  it('omite os JSON quando não há personas nem templates', () => {
    const skillDir = makePackageDir('so-skill', { 'SKILL.md': 'x' });
    const dest = join(tempDir(), 'kit');
    writeResourceBundle(
      exportInput({ skills: [{ id: 'sk_so-skill', name: 'so-skill', version: '1', dir: skillDir, content_hash: 'h' }] }),
      dest,
    );
    expect(existsSync(join(dest, 'personas.json'))).toBe(false);
    expect(existsSync(join(dest, 'prompt_templates.json'))).toBe(false);
  });

  it('recusa seleção vazia', () => {
    expect(() => writeResourceBundle(exportInput(), join(tempDir(), 'kit'))).toThrow('ao menos um recurso');
  });

  it('recusa sobrescrever pasta de destino não vazia', () => {
    const dest = join(tempDir(), 'kit');
    mkdirSync(dest, { recursive: true });
    writeFileSync(join(dest, 'algo-importante.txt'), 'não me apague', 'utf8');
    expect(() => writeResourceBundle(exportInput({ personas: [persona()] }), dest)).toThrow('não está vazia');
    expect(existsSync(join(dest, 'algo-importante.txt'))).toBe(true);
  });

  it('falha com mensagem acionável quando a pasta do pacote sumiu', () => {
    const dir = join(tempDir(), 'pacote-fantasma');
    expect(() =>
      writeResourceBundle(
        exportInput({ skills: [{ id: 'sk_x', name: 'x', version: '1', dir, content_hash: 'h' }] }),
        join(tempDir(), 'kit'),
      ),
    ).toThrow('não existe mais');
  });
});

describe('writeResourceBundle — zip, e round-trip pelo open', () => {
  it('exporta para .zip e reabre com o mesmo conteúdo', () => {
    const toolDir = makePackageDir('minha-tool', { 'tool.json': '{"name":"minha_tool"}', 'sub/run.py': 'print(2)' });
    const dest = join(tempDir(), 'kit.zip');

    writeResourceBundle(
      exportInput({
        personas: [persona()],
        tools: [{ id: 'tool_minha-tool', name: 'minha_tool', version: '2.0.0', dir: toolDir, content_hash: 'h2' }],
      }),
      dest,
    );

    const opened = openResourceBundle(dest);
    try {
      expect(opened.fromZip).toBe(true);
      const manifest = readBundleManifest(opened.root);
      expect(manifest.items.map((i) => i.type).sort()).toEqual(['persona', 'tool_package']);
      expect(readFileSync(join(opened.root, 'tools/minha-tool/sub/run.py'), 'utf8')).toBe('print(2)');
    } finally {
      opened.cleanup();
    }
  });

  it('cleanup de zip remove o temporário; de pasta não toca o original', () => {
    const dest = join(tempDir(), 'kit');
    writeResourceBundle(exportInput({ personas: [persona()] }), dest);

    const opened = openResourceBundle(dest);
    expect(opened.fromZip).toBe(false);
    opened.cleanup();
    expect(existsSync(join(dest, 'bundle.json'))).toBe(true);
  });

  it('erro acionável ao apontar para pasta que não é bundle', () => {
    expect(() => readBundleManifest(tempDir())).toThrow('bundle.json');
  });

  it('explica formato legado incompatível em vez de mostrar erro genérico', () => {
    const dir = tempDir();
    writeFileSync(
      join(dir, 'bundle.json'),
      JSON.stringify({ format: 'gearcase-resource-bundle', version: 1, items: [] }),
      'utf8',
    );
    expect(() => readBundleManifest(dir)).toThrow(
      /bundle\.json incompatível: encontrado formato "gearcase-resource-bundle".*formato antigo Gearcase/,
    );
  });

  it('erro acionável para caminho inexistente', () => {
    expect(() => openResourceBundle(join(tmpdir(), 'pleiades-nao-existe-kit'))).toThrow('não encontrado');
  });
});

describe('computeBundleConflicts', () => {
  const manifest = (items: ResourceBundleManifest['items']): ResourceBundleManifest => ({
    format: 'pleiades-resource-bundle',
    version: 1,
    generated_at: NOW,
    generated_by: '',
    items,
  });

  const emptyIndex = (): LocalResourceIndex => ({
    persona: [],
    prompt_template: [],
    skill_package: [],
    tool_package: [],
    knowledge_bundle: [],
  });

  it('marca "none" quando nada bate', () => {
    const m = manifest([{ type: 'persona', id: 'psn_novo', name: 'Nova', content_hash: 'h' }]);
    expect(computeBundleConflicts(m, emptyIndex())[0]?.local_match).toBe('none');
  });

  it('marca "same_id" quando o id já existe', () => {
    const m = manifest([{ type: 'persona', id: 'psn_1', name: 'Qualquer', content_hash: 'h' }]);
    const local = emptyIndex();
    local.persona = [{ id: 'psn_1', name: 'Outro nome', content_hash: 'outro' }];
    expect(computeBundleConflicts(m, local)[0]?.local_match).toBe('same_id');
  });

  it('marca "same_name_different_content" quando o nome bate e o conteúdo não', () => {
    const m = manifest([{ type: 'persona', id: 'psn_outro', name: 'Perito', content_hash: 'novo' }]);
    const local = emptyIndex();
    local.persona = [{ id: 'psn_local', name: 'Perito', content_hash: 'antigo' }];
    expect(computeBundleConflicts(m, local)[0]?.local_match).toBe('same_name_different_content');
  });

  it('trata "mesmo nome e mesmo conteúdo" como já instalado', () => {
    const m = manifest([{ type: 'persona', id: 'psn_outro', name: 'Perito', content_hash: 'igual' }]);
    const local = emptyIndex();
    local.persona = [{ id: 'psn_local', name: 'Perito', content_hash: 'igual' }];
    expect(computeBundleConflicts(m, local)[0]?.local_match).toBe('same_id');
  });

  it('não confunde tipos diferentes com o mesmo nome', () => {
    const m = manifest([{ type: 'prompt_template', id: 'tpl_x', name: 'Perito', content_hash: 'h' }]);
    const local = emptyIndex();
    local.persona = [{ id: 'psn_1', name: 'Perito', content_hash: 'h' }];
    expect(computeBundleConflicts(m, local)[0]?.local_match).toBe('none');
  });
});

describe('hashes de conteúdo', () => {
  it('ignoram metadados locais (datas, origin, usage_count)', () => {
    expect(personaContentHash(persona())).toBe(
      personaContentHash(persona({ origin: 'imported', updated_at: '2030-01-01T00:00:00.000Z', last_used_at: NOW })),
    );
    expect(promptTemplateContentHash(template())).toBe(
      promptTemplateContentHash(template({ origin: 'imported', usage_count: 99 })),
    );
  });

  it('mudam quando o conteúdo muda', () => {
    expect(personaContentHash(persona())).not.toBe(personaContentHash(persona({ system_prompt: 'outro' })));
    expect(promptTemplateContentHash(template())).not.toBe(promptTemplateContentHash(template({ body: 'outro' })));
  });
});

describe('helpers de pasta', () => {
  it('recupera o nome da pasta a partir do id', () => {
    expect(packageDirNameFromId({ type: 'skill_package', id: 'sk_minha-skill', name: 'x', content_hash: 'h' })).toBe(
      'minha-skill',
    );
    expect(packageDirNameFromId({ type: 'tool_package', id: 'tool_minha-tool', name: 'x', content_hash: 'h' })).toBe(
      'minha-tool',
    );
  });

  it('recusa item que não é pacote de pasta', () => {
    expect(() => packageDirNameFromId({ type: 'persona', id: 'psn_1', name: 'x', content_hash: 'h' })).toThrow();
  });

  it('deriva sufixo livre para "duplicar"', () => {
    const taken = new Set(['kit', 'kit-2']);
    expect(nextAvailableDirName('kit', (n) => taken.has(n))).toBe('kit-3');
    expect(nextAvailableDirName('livre', (n) => taken.has(n))).toBe('livre');
  });
});

/* ── F19 Fase 3 — wiki do Workspace dentro do pacote ─────────────────────────
 * O conhecimento (normativos, procedimentos, glossários) viaja junto das
 * capacidades que o consomem, em vez de exigir uma segunda instalação manual.
 */

function wikiDir(name: string): string {
  return makePackageDir(name, {
    'index.md': '# Sumário\n\n- [[procedimentos/triagem]]\n',
    'procedimentos/triagem.md': '# Triagem\n',
  });
}

describe('wiki do ambiente no pacote', () => {
  it('grava a wiki em knowledge/<pasta> e a descreve no manifesto', () => {
    const dir = wikiDir('ctf-operacional');
    const dest = join(tempDir(), 'kit');

    const result = writeResourceBundle(
      exportInput({
        knowledge: [
          {
            id: 'kb_1',
            name: 'Operações Cyber — CTF',
            dir,
            entry_file: 'index.md',
            doc_count: 2,
            content_hash: 'hk',
          },
        ],
      }),
      dest,
    );

    const item = result.manifest.items[0]!;
    expect(item.type).toBe('knowledge_bundle');
    // O preview mostra páginas e sumário antes de qualquer arquivo ser copiado.
    expect(item.doc_count).toBe(2);
    expect(item.entry_file).toBe('index.md');
    expect(item.dir_name).toBe('ctf-operacional');
    expect(readFileSync(join(dest, 'knowledge/ctf-operacional/procedimentos/triagem.md'), 'utf8')).toContain('Triagem');
  });

  it('localiza a pasta pelo dir_name, e não pelo id gerado na origem', () => {
    // O id de uma wiki (`kb_…`) é local à máquina que exportou: derivar a pasta dele,
    // como se faz com `sk_`/`tool_`, apontaria para lugar nenhum no destino.
    expect(
      packageDirNameFromId({
        type: 'knowledge_bundle',
        id: 'kb_9f3a',
        name: 'Operações Cyber',
        content_hash: 'h',
        dir_name: 'ctf-operacional',
      }),
    ).toBe('ctf-operacional');
    expect(() =>
      packageDirNameFromId({ type: 'knowledge_bundle', id: 'kb_9f3a', name: 'x', content_hash: 'h' }),
    ).toThrow(/dir_name/);
  });

  it('sobrevive ao round-trip pelo zip', () => {
    const dir = wikiDir('normativos');
    const dest = join(tempDir(), 'kit.zip');
    writeResourceBundle(
      exportInput({
        knowledge: [
          { id: 'kb_2', name: 'Normativos', dir, entry_file: 'index.md', doc_count: 2, content_hash: 'hk' },
        ],
      }),
      dest,
    );

    const opened = openResourceBundle(dest);
    try {
      const manifest = readBundleManifest(opened.root);
      expect(manifest.items[0]!.dir_name).toBe('normativos');
      expect(readFileSync(join(opened.root, 'knowledge/normativos/index.md'), 'utf8')).toContain('Sumário');
    } finally {
      opened.cleanup();
    }
  });
});

describe('importar a wiki do pacote', () => {
  /** Store mínimo: só o que a instalação de wiki toca. */
  function storeWithKnowledge(taken: string[] = []): {
    store: BundleResourceStore;
    calls: { srcDir: string; destName: string; name: string; entry_file?: string; overwrite?: boolean }[];
  } {
    const calls: { srcDir: string; destName: string; name: string; entry_file?: string; overwrite?: boolean }[] = [];
    const store = {
      listPersonas: () => [],
      listPromptTemplates: () => [],
      listSkillPackages: () => [],
      listToolPackages: () => [],
      savePersona: () => {
        throw new Error('não usado');
      },
      savePromptTemplate: () => {
        throw new Error('não usado');
      },
      skillDirNames: () => [],
      toolDirNames: () => [],
      installSkillPackageFromDir: () => undefined,
      installToolPackageFromDir: () => undefined,
      listWorkspaceKnowledge: () => [],
      knowledgeDirNames: () => taken,
      installWorkspaceKnowledgeFromDir: (
        srcDir: string,
        destName: string,
        options: { name: string; entry_file?: string; overwrite?: boolean; validate?: (dir: string) => void },
      ) => {
        // O validador roda com a pasta materializada e ANTES de efetivar — é assim que o
        // store real se comporta, e é o que o gate de prompt injection depende.
        options.validate?.(srcDir);
        calls.push({ srcDir, destName, name: options.name, entry_file: options.entry_file, overwrite: options.overwrite });
        return undefined;
      },
    } satisfies BundleResourceStore;
    return { store, calls };
  }

  function bundleWithWiki(): string {
    const dest = join(tempDir(), 'kit');
    writeResourceBundle(
      exportInput({
        knowledge: [
          {
            id: 'kb_1',
            name: 'Operações Cyber',
            dir: wikiDir('ctf-operacional'),
            entry_file: 'index.md',
            doc_count: 2,
            content_hash: 'hk',
          },
        ],
      }),
      dest,
    );
    return dest;
  }

  const item = (): ResourceBundleManifest['items'][number] => ({
    type: 'knowledge_bundle',
    id: 'kb_1',
    name: 'Operações Cyber',
    content_hash: 'hk',
    entry_file: 'index.md',
    dir_name: 'ctf-operacional',
  });

  it('instala a wiki com pasta, nome e sumário vindos do manifesto', () => {
    const root = bundleWithWiki();
    const { store, calls } = storeWithKnowledge();

    expect(importBundleItem(store, root, item(), 'overwrite', {})).toBe(true);
    expect(calls).toHaveLength(1);
    const call = calls[0]!;
    expect(call.destName).toBe('ctf-operacional');
    expect(call.name).toBe('Operações Cyber');
    expect(call.entry_file).toBe('index.md');
    expect(call.srcDir.endsWith(join('knowledge', 'ctf-operacional'))).toBe(true);
  });

  it('em "duplicar", escolhe uma pasta livre e marca o nome', () => {
    const root = bundleWithWiki();
    const { store, calls } = storeWithKnowledge(['ctf-operacional']);

    importBundleItem(store, root, item(), 'duplicate', {});
    expect(calls[0]!.destName).toBe('ctf-operacional-2');
    expect(calls[0]!.name).toBe('Operações Cyber (importado)');
  });

  it('passa o sumário pelo validador antes de efetivar', () => {
    const root = bundleWithWiki();
    const { store } = storeWithKnowledge();
    const seen: { label: string; type: string }[] = [];

    importBundleItem(store, root, item(), 'overwrite', {}, (_dir, label, type) => {
      seen.push({ label, type });
    });
    expect(seen).toEqual([{ label: 'Operações Cyber', type: 'knowledge_bundle' }]);
  });

  it('falha com mensagem explícita num store que não instala wikis', () => {
    const root = bundleWithWiki();
    const { store } = storeWithKnowledge();
    const semSuporte: BundleResourceStore = { ...store, installWorkspaceKnowledgeFromDir: undefined };

    expect(() => importBundleItem(semSuporte, root, item(), 'overwrite', {})).toThrow(/não instala wikis/);
  });
});
