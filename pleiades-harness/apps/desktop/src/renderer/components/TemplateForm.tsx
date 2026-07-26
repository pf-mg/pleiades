/**
 * TemplateFormModal — formulário gerado a partir dos campos de um PromptTemplate (F2).
 *
 * Renderiza um input por campo (texto, multilinha, data, seleção, arquivo do workspace),
 * valida obrigatórios e devolve o corpo preenchido + menções reais. Campos
 * `workspace_file` exigem sessão com projeto: sem projeto o envio fica bloqueado com
 * mensagem acionável (decisão §11.7 do doc da feature) — nunca degrada para texto livre.
 */
import { useEffect, useMemo, useState } from 'react';
import { FileText, ShieldAlert } from 'lucide-react';
import {
  extractPlaceholders,
  renderPromptBody,
  type FileMention,
  type PromptField,
  type PromptTemplate,
  type WorkspaceFile,
} from '@pleiades/contracts';
import { getClient } from '../client';
import { useActiveProject } from '../store';
import { useEscapeToClose } from './common';

/**
 * Campos efetivos do template, na ordem dos placeholders do corpo: campos declarados
 * primeiro; placeholders sem declaração viram campo `text` implícito (tolerância para
 * templates escritos à mão).
 */
export function effectiveFields(tpl: PromptTemplate): PromptField[] {
  const declared = new Map(tpl.fields.map((f) => [f.name, f]));
  const out: PromptField[] = [];
  for (const name of extractPlaceholders(tpl.body)) {
    const field = declared.get(name);
    if (field) {
      out.push(field);
      declared.delete(name);
    } else {
      out.push({ name, label: name.replace(/_/g, ' '), type: 'text', required: true });
    }
  }
  // Campos declarados sem placeholder no corpo não entram no formulário (lint avisa no editor).
  return out;
}

function flattenFiles(nodes: WorkspaceFile[], acc: WorkspaceFile[] = []): WorkspaceFile[] {
  for (const n of nodes) {
    if (n.kind === 'file') acc.push(n);
    if (n.children) flattenFiles(n.children, acc);
  }
  return acc;
}

export function TemplateFormModal({
  tpl,
  initialValues,
  notice,
  onClose,
  onSubmit,
}: {
  tpl: PromptTemplate;
  /** Valores propostos por um deep link (F2 fase 3), já filtrados contra os campos. */
  initialValues?: Record<string, string>;
  /** Aviso exibido acima do formulário — usado para reportar parâmetros descartados. */
  notice?: string;
  onClose: () => void;
  onSubmit: (text: string, mentions: FileMention[]) => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const project = useActiveProject();
  const fields = useMemo(() => effectiveFields(tpl), [tpl]);
  const needsProject = fields.some((f) => f.type === 'workspace_file');
  const blocked = needsProject && !project;

  const [values, setValues] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    // O valor do link vence o default do template; campo não citado fica no default.
    for (const f of fields) init[f.name] = initialValues?.[f.name] ?? f.default_value ?? '';
    return init;
  });
  const [fileValues, setFileValues] = useState<Record<string, WorkspaceFile | null>>({});
  const [files, setFiles] = useState<WorkspaceFile[]>([]);

  useEffect(() => {
    if (!project || !needsProject) return;
    void getClient()
      .listWorkspaceFiles(project.project_id)
      .then((tree) => setFiles(flattenFiles(tree)));
  }, [project?.project_id, needsProject]);

  const missing = fields.filter((f) => {
    if (!f.required) return false;
    if (f.type === 'workspace_file') return !fileValues[f.name];
    return !(values[f.name] ?? '').trim();
  });

  const submit = (): void => {
    if (blocked || missing.length > 0) return;
    const rendered: Record<string, string> = { ...values };
    const mentions: FileMention[] = [];
    for (const f of fields) {
      if (f.type !== 'workspace_file') continue;
      const file = fileValues[f.name];
      if (!file) {
        rendered[f.name] = '';
        continue;
      }
      // Mesmo formato do autocomplete @ da Composer: menção legível + referência estruturada.
      rendered[f.name] = `@${file.name}`;
      if (!mentions.some((m) => m.file_id === file.file_id)) {
        mentions.push({
          file_id: file.file_id,
          label: `@${file.name}`,
          relative_path: file.relative_path,
          hash: null,
          size_bytes: file.size_bytes,
          // Campo de template = escolha explícita do autor do template; equivale ao "+" (anexa).
          attach: true,
        });
      }
    }
    onSubmit(renderPromptBody(tpl.body, rendered), mentions);
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{tpl.title}</h3>
          <p>{tpl.description || 'Preencha os campos para montar o prompt. O texto é inserido na conversa para revisão — nada é enviado automaticamente.'}</p>
        </div>
        <div className="modal-body">
          {notice && (
            <div className="banner">
              <ShieldAlert size={16} style={{ flexShrink: 0 }} />
              <span>{notice}</span>
            </div>
          )}
          {blocked && (
            <div className="banner">
              <ShieldAlert size={16} style={{ flexShrink: 0 }} />
              <span>
                Este template usa campo de <b>arquivo do projeto</b> e a conversa ativa não tem
                projeto anexado. Abra ou crie uma conversa de projeto para usá-lo.
              </span>
            </div>
          )}
          {fields.length === 0 && (
            <p style={{ color: 'var(--muted)', fontSize: 13 }}>
              Este template não tem campos — o corpo será inserido como está.
            </p>
          )}
          {fields.map((f) => (
            <div className="form-field" key={f.name}>
              <label>
                {f.label}
                {!f.required && (
                  <span style={{ color: 'var(--faint)', fontWeight: 400 }}> (opcional)</span>
                )}
              </label>
              {f.type === 'multiline' && (
                <textarea
                  rows={4}
                  value={values[f.name] ?? ''}
                  placeholder={f.placeholder}
                  onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                />
              )}
              {f.type === 'text' && (
                <input
                  type="text"
                  value={values[f.name] ?? ''}
                  placeholder={f.placeholder}
                  onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                />
              )}
              {f.type === 'date' && (
                <input
                  type="date"
                  value={values[f.name] ?? ''}
                  onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                />
              )}
              {f.type === 'select' && (
                <select
                  value={values[f.name] ?? ''}
                  onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                >
                  <option value="">— selecione —</option>
                  {(f.options ?? []).map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
              )}
              {f.type === 'workspace_file' && (
                <select
                  disabled={blocked}
                  value={fileValues[f.name]?.file_id ?? ''}
                  onChange={(e) => {
                    const file = files.find((x) => x.file_id === e.target.value) ?? null;
                    setFileValues((v) => ({ ...v, [f.name]: file }));
                  }}
                >
                  <option value="">{blocked ? 'requer projeto' : '— escolher arquivo —'}</option>
                  {files.map((file) => (
                    <option key={file.file_id} value={file.file_id}>
                      {file.relative_path}
                    </option>
                  ))}
                </select>
              )}
              {f.help && <p style={{ color: 'var(--faint)', fontSize: 11.5, margin: '4px 0 0' }}>{f.help}</p>}
            </div>
          ))}
          {fileValues && Object.values(fileValues).some(Boolean) && (
            <div className="mention-chips">
              {Object.values(fileValues)
                .filter((f): f is WorkspaceFile => !!f)
                .map((f) => (
                  <span className="chip" key={f.file_id} style={{ cursor: 'default' }}>
                    <FileText size={12} /> {f.relative_path}
                  </span>
                ))}
            </div>
          )}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button
            className="btn"
            onClick={submit}
            disabled={blocked || missing.length > 0}
            title={
              blocked
                ? 'Requer conversa com projeto'
                : missing.length > 0
                  ? `Preencha: ${missing.map((f) => f.label).join(', ')}`
                  : 'Inserir o prompt preenchido na conversa'
            }
          >
            Inserir na conversa
          </button>
        </div>
      </div>
    </div>
  );
}
