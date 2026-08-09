/**
 * F19 Fase 2c — leitura e registro roteados pelo DONO do bundle.
 *
 * O que esta fase inaugura é uma wiki cuja raiz não é a pasta do projeto. Isso quebra a
 * premissa que atravessava a F3 inteira: "caminho relativo resolve contra `project.root_path`".
 * Os testes abaixo fixam o roteamento — que o leitor pergunte ao bundle de onde ler, e que
 * uma wiki de outro ambiente seja recusada em vez de servida.
 *
 * Rodam sobre o backend mock, que tem paridade de comportamento com o real (F19 §5 do mock):
 * o disco é simulado, mas as decisões de dono, isolamento e recusa são as mesmas.
 */
import { describe, expect, it } from 'vitest';
import { isWorkspaceKnowledgeBundle } from '@pleiades/contracts';
import { createBackend } from './backend';

async function setup() {
  const backend = createBackend();
  const projects = await backend.listProjects();
  const project = projects[0]!;
  return { backend, project };
}

describe('F19 Fase 2c — roteamento por dono', () => {
  it('registra a wiki no ambiente e ela não aparece na lista do projeto', async () => {
    const { backend, project } = await setup();
    const ws = await backend.getActiveWorkspace();

    const bundle = await backend.registerKnowledgeBundle({
      workspace_id: ws.workspace_id,
      root_relative_path: 'taxonomia-ioc',
      name: 'Taxonomia de IOC',
      create_if_missing: true,
    });

    expect(isWorkspaceKnowledgeBundle(bundle)).toBe(true);
    expect(bundle.project_id).toBeNull();
    // O isolamento entre níveis é o que garante que a UI e o turno saibam a origem.
    const doProjeto = await backend.listKnowledgeBundles(project.project_id);
    expect(doProjeto.map((b) => b.bundle_id)).not.toContain(bundle.bundle_id);
    // `toContain`, e não igualdade: o seed do mock já traz uma wiki de ambiente (para o
    // preview:web exercitar os dois níveis), e o teste é sobre ONDE o registro cai, não
    // sobre a lista estar vazia antes.
    expect((await backend.listWorkspaceKnowledgeBundles()).map((b) => b.bundle_id)).toContain(bundle.bundle_id);
  });

  it('recusa dono duplo e dono ausente', async () => {
    const { backend, project } = await setup();
    const ws = await backend.getActiveWorkspace();
    const base = { root_relative_path: 'x', name: 'X', create_if_missing: true };

    await expect(
      backend.registerKnowledgeBundle({ ...base, project_id: project.project_id, workspace_id: ws.workspace_id }),
    ).rejects.toThrow(/nunca os dois/);
    await expect(backend.registerKnowledgeBundle(base)).rejects.toThrow(/Informe projeto ou workspace/);
  });

  it('recusa registrar em workspace que não é o ativo', async () => {
    const { backend } = await setup();
    const outro = await backend.createWorkspace({ name: 'Outro', start_from: 'minimal' });

    await expect(
      backend.registerKnowledgeBundle({
        workspace_id: outro.workspace_id,
        root_relative_path: 'w',
        name: 'W',
        create_if_missing: true,
      }),
    ).rejects.toThrow(/workspace ativo/);
  });

  it('lê a página da wiki do ambiente pelo bundle, sem passar pelo projeto', async () => {
    const { backend } = await setup();
    const ws = await backend.getActiveWorkspace();
    const bundle = await backend.registerKnowledgeBundle({
      workspace_id: ws.workspace_id,
      root_relative_path: 'guia-de-leitura',
      name: 'Guia de leitura',
      create_if_missing: true,
    });

    const page = await backend.readKnowledgeFile(bundle.bundle_id, 'guia-de-leitura/index.md');
    expect(page.ok).toBe(true);
    expect(page.relative_path).toBe('guia-de-leitura/index.md');
  });

  it('recusa ler wiki de ambiente que não é o ativo — isolamento também na leitura', async () => {
    const { backend } = await setup();
    const ws = await backend.getActiveWorkspace();
    const bundle = await backend.registerKnowledgeBundle({
      workspace_id: ws.workspace_id,
      root_relative_path: 'ioc',
      name: 'IOC',
      create_if_missing: true,
    });

    const outro = await backend.createWorkspace({ name: 'Outro', start_from: 'minimal' });
    await backend.setActiveWorkspace(outro.workspace_id);

    // O bundle continua existindo no store — o que muda é o ambiente ativo. Servir a página
    // aqui seria vazamento de contexto entre ambientes pela porta do leitor.
    const page = await backend.readKnowledgeFile(bundle.bundle_id, 'ioc/index.md');
    expect(page.ok).toBe(false);
    expect(page.reason).toMatch(/outro workspace/);
  });

  it('bundle inexistente falha com motivo, sem derrubar o leitor', async () => {
    const { backend } = await setup();
    const page = await backend.readKnowledgeFile('kb_inexistente', 'a.md');
    expect(page.ok).toBe(false);
    expect(page.reason).toMatch(/não encontrada/i);
  });
});
