import { useState } from 'react';
import { FolderOpen } from 'lucide-react';
import type { PermissionProfile, SecrecyProfile } from '@pleiades/contracts';
import { useApp } from '../store';
import { getClient } from '../client';
import { useEscapeToClose } from './common';

export const SECRECY: { id: SecrecyProfile; title: string; desc: string }[] = [
  { id: 'local_strict', title: 'Local estrito', desc: 'Apenas local_only; conteúdo de arquivos nunca sai da máquina.' },
  { id: 'institutional_internal', title: 'Institucional interno', desc: 'Permite o PLEIADES Server e/ou servidores OpenAI-compat de custódia institucional.' },
  { id: 'pi_subscriptions_allowed', title: 'Pi / assinaturas', desc: 'Permite provedores autenticados no Pi (tratados como externos).' },
  { id: 'mixed_controlled', title: 'Misto controlado', desc: 'Combina destinos com confirmação antes de enviar conteúdo não local.' },
];

const PERMISSION: { id: PermissionProfile; title: string; desc: string }[] = [
  { id: 'conservative', title: 'Conservador', desc: 'Toda escrita, comando, rede e envio externo pede aprovação.' },
  { id: 'trusted_workspace', title: 'Workspace confiável', desc: 'Leitura/escrita e comandos seguros automáticos no workspace.' },
  { id: 'free_read', title: 'Leitura livre', desc: 'Leitura/busca automáticas; qualquer escrita/comando pede aprovação.' },
];

export function NewProjectModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated?: (projectId: string) => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const { createProject, newSession } = useApp();
  const [name, setName] = useState('');
  const [rootPath, setRootPath] = useState('~/');
  const [secrecy, setSecrecy] = useState<SecrecyProfile>('local_strict');
  const [perm, setPerm] = useState<PermissionProfile>('trusted_workspace');
  const [autoCommit, setAutoCommit] = useState(false);
  const [instructions, setInstructions] = useState('');
  const [wikiPath, setWikiPath] = useState('');

  const chooseFolder = async (): Promise<void> => {
    const selected = await window.pleiades?.selectDirectory?.();
    if (!selected) return;
    setRootPath(selected);
    if (!name.trim()) {
      const folderName = selected.split(/[\\/]/).filter(Boolean).pop();
      if (folderName) setName(folderName);
    }
  };

  const submit = async (): Promise<void> => {
    const project = await createProject({
      name: name.trim() || 'Novo projeto',
      root_path: rootPath.trim() || '~/',
      secrecy_profile: secrecy,
      permission_profile: perm,
      git_policy: autoCommit ? 'auto_on_approval' : 'manual',
    });
    await newSession(project.project_id);
    if (instructions.trim()) {
      await getClient().saveProjectInstructions(project.project_id, instructions);
    }
    if (wikiPath.trim()) {
      // Erro no registro da wiki não desfaz a criação do projeto — só avisa
      // (docs/feature-conhecimento-config-projeto.md).
      try {
        await getClient().registerKnowledgeBundle({
          project_id: project.project_id,
          root_relative_path: wikiPath,
          name: '',
          create_if_missing: true,
        });
      } catch (err) {
        window.alert(
          `Projeto criado, mas não foi possível registrar a wiki "${wikiPath.trim()}": ${(err as Error).message}\n` +
            'Você pode registrá-la depois em Editar projeto → Conhecimento (wikis).',
        );
      }
    }
    onCreated?.(project.project_id);
    onClose();
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Adicionar projeto</h3>
          <p>Escolha uma pasta como projeto e defina sigilo, inferência, permissões e Git — ao estilo Codex.</p>
        </div>
        <div className="modal-body">
          <div className="form-field">
            <label>Pasta raiz</label>
            <div style={{ display: 'flex', gap: 8 }}>
              <input
                type="text"
                value={rootPath}
                onChange={(e) => setRootPath(e.target.value)}
                style={{ flex: 1 }}
                placeholder="~/Casos/novo-caso"
              />
              <button className="btn ghost" type="button" title="Escolher pasta…" onClick={() => void chooseFolder()}>
                <FolderOpen size={15} /> Procurar
              </button>
            </div>
          </div>
          <div className="form-field">
            <label>Nome do projeto</label>
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="Operação…" />
          </div>

          <div className="form-field">
            <label>Nível de sigilo / rotas de inferência</label>
            <div className="choice-grid">
              {SECRECY.map((s) => (
                <button key={s.id} className="choice" data-on={secrecy === s.id} onClick={() => setSecrecy(s.id)} type="button">
                  <span className="radio" />
                  <span className="c-body">
                    <b>{s.title}</b>
                    <p>{s.desc}</p>
                  </span>
                </button>
              ))}
            </div>
          </div>

          <div className="form-field">
            <label>Perfil de permissão</label>
            <div className="choice-grid">
              {PERMISSION.map((p) => (
                <button key={p.id} className="choice" data-on={perm === p.id} onClick={() => setPerm(p.id)} type="button">
                  <span className="radio" />
                  <span className="c-body">
                    <b>{p.title}</b>
                    <p>{p.desc}</p>
                  </span>
                </button>
              ))}
            </div>
          </div>

          <div className="set-row" style={{ borderBottom: 0, paddingBottom: 0 }}>
            <div className="sr-info">
              <b>Commit automático a cada resposta</b>
              <p>push, rebase e reset sempre exigem confirmação explícita.</p>
            </div>
            <span className="toggle" data-on={autoCommit} onClick={() => setAutoCommit((v) => !v)} role="switch" />
          </div>

          <div className="form-field">
            <label>Instruções do projeto (opcional)</label>
            <p style={{ color: 'var(--faint)', fontSize: 12, margin: '2px 0 6px' }}>
              Adicionadas ao início de toda conversa deste projeto, depois das instruções globais. Guardadas como
              <span className="mono"> .AGENTS.md</span> oculto na pasta raiz — não aparece na aba Arquivos.
            </p>
            <textarea
              rows={4}
              style={{ width: '100%', fontFamily: 'var(--font-mono, monospace)', fontSize: 12.5 }}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="ex.: este caso trata de documentos do Cartório X; sempre cite página e trecho ao citar um documento…"
            />
          </div>

          <div className="form-field">
            <label>Pasta de wiki (opcional)</label>
            <p style={{ color: 'var(--faint)', fontSize: 12, margin: '2px 0 6px' }}>
              Pasta Markdown que o assistente consulta nas conversas (conhecimento do projeto). Use{' '}
              <span className="mono">.</span> para registrar o projeto inteiro — caso de um vault
              Obsidian. Se não existir, será criada com um <span className="mono">index.md</span>{' '}
              inicial. Gerencie depois em Editar projeto → Conhecimento (wikis).
            </p>
            <input
              type="text"
              value={wikiPath}
              onChange={(e) => setWikiPath(e.target.value)}
              placeholder="docs/wiki (ou . para o projeto inteiro)"
            />
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" onClick={() => void submit()}>
            Adicionar projeto
          </button>
        </div>
      </div>
    </div>
  );
}
