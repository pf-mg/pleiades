import { useState } from 'react';
import type { Project, SecrecyProfile } from '@pleiades/contracts';
import { useApp } from '../store';
import { SECRECY } from './NewProjectModal';

export function EditProjectModal({ project, onClose }: { project: Project; onClose: () => void }): JSX.Element {
  const { updateProject } = useApp();
  const [name, setName] = useState(project.name);
  const [secrecy, setSecrecy] = useState<SecrecyProfile>(project.secrecy_profile);
  const [saving, setSaving] = useState(false);

  const submit = async (): Promise<void> => {
    setSaving(true);
    try {
      await updateProject(project.project_id, {
        name: name.trim() || project.name,
        secrecy_profile: secrecy,
      });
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
