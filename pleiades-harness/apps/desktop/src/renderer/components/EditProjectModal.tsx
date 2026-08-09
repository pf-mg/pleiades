import { useEffect, useRef, useState } from 'react';
import type { Project, SecrecyProfile } from '@pleiades/contracts';
import { useApp } from '../store';
import { getClient } from '../client';
import { SECRECY } from './NewProjectModal';
import { KnowledgeSection } from './KnowledgeSection';
import { useEscapeToClose } from './common';

export function EditProjectModal({
  project,
  onClose,
  initialFocus,
}: {
  project: Project;
  onClose: () => void;
  /** 'knowledge' rola direto para a seção de wikis (atalho da aba Arquivos). */
  initialFocus?: 'knowledge';
}): JSX.Element {
  useEscapeToClose(onClose);
  const { updateProject } = useApp();
  const [name, setName] = useState(project.name);
  const [secrecy, setSecrecy] = useState<SecrecyProfile>(project.secrecy_profile);
  const [autoCommit, setAutoCommit] = useState(project.git_policy === 'auto_on_approval');
  const [instructions, setInstructions] = useState('');
  const [instructionsLoaded, setInstructionsLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const knowledgeRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (initialFocus === 'knowledge') {
      knowledgeRef.current?.scrollIntoView({ block: 'start' });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let alive = true;
    void getClient()
      .getProjectInstructions(project.project_id)
      .then((t) => {
        if (alive) {
          setInstructions(t);
          setInstructionsLoaded(true);
        }
      });
    return () => {
      alive = false;
    };
  }, [project.project_id]);

  const submit = async (): Promise<void> => {
    setSaving(true);
    try {
      await updateProject(project.project_id, {
        name: name.trim() || project.name,
        secrecy_profile: secrecy,
        git_policy: autoCommit ? 'auto_on_approval' : 'manual',
      });
      await getClient().saveProjectInstructions(project.project_id, instructions);
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Editar projeto</h3>
          <p>Altere o título e o nível de sigilo do projeto.</p>
        </div>
        <div className="modal-body">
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
              disabled={!instructionsLoaded}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="ex.: este caso trata de documentos do Cartório X; sempre cite página e trecho ao citar um documento…"
            />
          </div>

          <div className="form-field" ref={knowledgeRef}>
            <label>Conhecimento (wikis)</label>
            <p style={{ color: 'var(--faint)', fontSize: 12, margin: '2px 0 6px' }}>
              Pastas Markdown que o assistente consulta nas conversas deste projeto. Registrar e remover
              aplicam na hora, independentemente do botão Salvar.
            </p>
            <KnowledgeSection owner={{ kind: 'project', project }} />
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" disabled={saving} onClick={() => void submit()}>
            Salvar
          </button>
        </div>
      </div>
    </div>
  );
}
