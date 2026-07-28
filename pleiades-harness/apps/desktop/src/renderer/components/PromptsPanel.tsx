/**
 * PromptsPanel — biblioteca de prompts (F2, RF-016).
 *
 * Galeria de templates globais organizados por área/tags (decisão §11: view própria no
 * Rail, escopo global, placeholders {{campo}}). Inclui editor com campos tipados,
 * exportação/importação em JSON e uso via formulário gerado (TemplateFormModal).
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Copy,
  Download,
  Link2,
  Pencil,
  Play,
  Plus,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import {
  applyDeepLinkValues,
  extractPlaceholders,
  isFilePromptField,
  lintPromptTemplate,
  requiresProject,
  serializePromptTemplates,
  type PromptField,
  type PromptFieldType,
  type PromptTemplate,
  type SavePromptTemplateInput,
} from '@pleiades/contracts';
import { useApp } from '../store';
import { APP_EYEBROW } from '@shared/brand';
import { downloadJson, relativeTime, slugify } from '../util';
import { TemplateFormModal, effectiveFields } from './TemplateForm';
import { TemplateLinkModal } from './TemplateLink';
import { useEscapeToClose } from './common';

const FIELD_TYPE_LABEL: Record<PromptFieldType, string> = {
  text: 'Texto',
  multiline: 'Texto longo',
  date: 'Data',
  select: 'Seleção',
  workspace_file: 'Arquivo do projeto',
  file: 'Arquivo adicionado ou de projeto',
};

export function PromptsPanel(): JSX.Element {
  const {
    templates,
    templateDraft,
    clearTemplateDraft,
    pendingDeepLink,
    clearPendingDeepLink,
    deleteTemplate,
    importTemplates,
    useTemplate,
  } = useApp();
  const [search, setSearch] = useState('');
  const [areaFilter, setAreaFilter] = useState<string | null>(null);
  const [editing, setEditing] = useState<SavePromptTemplateInput | null>(null);
  const [using, setUsing] = useState<PromptTemplate | null>(null);
  const [linking, setLinking] = useState<PromptTemplate | null>(null);
  const [linkPrefill, setLinkPrefill] = useState<{ values: Record<string, string>; notice?: string } | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  // "Salvar como template" vindo da conversa abre o editor pré-preenchido.
  useEffect(() => {
    if (templateDraft) {
      setEditing(templateDraft);
      clearTemplateDraft();
    }
  }, [templateDraft, clearTemplateDraft]);

  // Deep link pleiades://template/<id>?campo=valor (F2 fase 3): abre o formulário
  // do template já preenchido. Nunca cria template — id desconhecido é erro visível.
  useEffect(() => {
    if (!pendingDeepLink) return;
    clearPendingDeepLink();
    const tpl = templates.find((t) => t.template_id === pendingDeepLink.template_id);
    if (!tpl) {
      window.alert(
        `O link aponta para um template que não existe nesta máquina (${pendingDeepLink.template_id}).\n\n` +
          'Importe o template ou o pacote de recursos que o contém e abra o link de novo.',
      );
      return;
    }
    const { values, ignored } = applyDeepLinkValues(effectiveFields(tpl), pendingDeepLink.params);
    setLinkPrefill({
      values,
      notice:
        ignored.length > 0
          ? `Aberto por link. ${ignored.length} parâmetro(s) foram ignorados por não corresponderem a um campo preenchível deste template: ${ignored.join(', ')}.`
          : 'Aberto por link — revise os campos. Nada é enviado automaticamente.',
    });
    setUsing(tpl);
  }, [pendingDeepLink, clearPendingDeepLink, templates]);

  const closeForm = (): void => {
    setUsing(null);
    setLinkPrefill(null);
  };

  const areas = useMemo(
    () => [...new Set(templates.map((t) => t.area).filter(Boolean))].sort((a, b) => a.localeCompare(b)),
    [templates],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return templates.filter((t) => {
      if (areaFilter && t.area !== areaFilter) return false;
      if (!q) return true;
      return (
        t.title.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        t.area.toLowerCase().includes(q) ||
        t.tags.some((tag) => tag.toLowerCase().includes(q))
      );
    });
  }, [templates, search, areaFilter]);

  const use = (tpl: PromptTemplate): void => {
    if (effectiveFields(tpl).length === 0) {
      useTemplate(tpl.template_id, tpl.body, []);
    } else {
      setUsing(tpl);
    }
  };

  const remove = async (tpl: PromptTemplate): Promise<void> => {
    if (!window.confirm(`Excluir o template "${tpl.title}"?`)) return;
    try {
      await deleteTemplate(tpl.template_id);
    } catch (err) {
      window.alert(`Falha ao excluir: ${(err as Error).message}`);
    }
  };

  const exportOne = (tpl: PromptTemplate): void => {
    downloadJson(`${slugify(tpl.title)}.pleiades-prompts.json`, serializePromptTemplates([tpl]));
  };

  const exportAll = (): void => {
    if (templates.length === 0) return;
    downloadJson('biblioteca.pleiades-prompts.json', serializePromptTemplates(templates));
  };

  const onImportFile = async (file: File | undefined): Promise<void> => {
    if (!file) return;
    try {
      const added = await importTemplates(await file.text());
      window.alert(added > 0 ? `${added} template(s) importado(s).` : 'Nenhum template novo no arquivo.');
    } catch (err) {
      window.alert(`Falha ao importar: ${(err as Error).message}`);
    } finally {
      if (fileInput.current) fileInput.current.value = '';
    }
  };

  return (
    <div className="panel-view">
      <div className="pv-inner">
        <div className="row-between">
          <div className="pv-head">
            <span className="eyebrow">{APP_EYEBROW}</span>
            <h2>Biblioteca de prompts</h2>
            <p>
              Templates reutilizáveis com campos {'{{...}}'} preenchidos por formulário. Globais,
              organizados por área — use na conversa, salve das mensagens e compartilhe por JSON.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexShrink: 0 }}>
            <input
              ref={fileInput}
              type="file"
              accept="application/json,.json"
              style={{ display: 'none' }}
              onChange={(e) => void onImportFile(e.target.files?.[0])}
            />
            <button className="btn ghost" onClick={() => fileInput.current?.click()}>
              <Upload size={15} /> Importar…
            </button>
            <button className="btn ghost" onClick={exportAll} disabled={templates.length === 0}>
              <Download size={15} /> Exportar tudo
            </button>
            <button className="btn" onClick={() => setEditing({ title: '', body: '' })}>
              <Plus size={15} /> Novo template
            </button>
          </div>
        </div>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', margin: '4px 0 14px', flexWrap: 'wrap' }}>
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar por título, descrição, área ou tag…"
            style={{ maxWidth: 680, flex: 1 }}
          />
          {areas.length > 0 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button className="tag" data-on={areaFilter === null} onClick={() => setAreaFilter(null)} style={areaChip(areaFilter === null)}>
                Todas
              </button>
              {areas.map((a) => (
                <button key={a} className="tag" onClick={() => setAreaFilter(areaFilter === a ? null : a)} style={areaChip(areaFilter === a)}>
                  {a}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="stack">
          {filtered.map((tpl) => (
            <TemplateCard
              key={tpl.template_id}
              tpl={tpl}
              onUse={() => use(tpl)}
              onEdit={() => setEditing({ ...tpl })}
              onDuplicate={() =>
                setEditing({ ...tpl, template_id: undefined, title: `${tpl.title} (cópia)` })
              }
              onExport={() => exportOne(tpl)}
              onLink={() => setLinking(tpl)}
              onDelete={() => void remove(tpl)}
            />
          ))}
          {filtered.length === 0 && (
            <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
              {templates.length === 0 ? (
                <>
                  Nenhum template ainda. Crie com <b>Novo template</b>, importe um JSON compartilhado,
                  ou use <b>Salvar como template</b> em uma mensagem sua na conversa.
                </>
              ) : (
                'Nenhum template corresponde à busca.'
              )}
            </div>
          )}
        </div>
      </div>

      {editing && <TemplateEditorModal draft={editing} onClose={() => setEditing(null)} />}
      {linking && <TemplateLinkModal tpl={linking} onClose={() => setLinking(null)} />}
      {using && (
        <TemplateFormModal
          // Remonta ao trocar de origem, para o estado inicial refletir o link.
          key={`${using.template_id}:${linkPrefill ? 'link' : 'manual'}`}
          tpl={using}
          initialValues={linkPrefill?.values}
          notice={linkPrefill?.notice}
          onClose={closeForm}
          onSubmit={(text, mentions) => {
            useTemplate(using.template_id, text, mentions);
            closeForm();
          }}
        />
      )}
    </div>
  );
}

function areaChip(on: boolean): React.CSSProperties {
  return {
    cursor: 'pointer',
    border: on ? '1px solid var(--blue)' : undefined,
    color: on ? 'var(--blue)' : undefined,
  };
}

function TemplateCard({
  tpl,
  onUse,
  onEdit,
  onDuplicate,
  onExport,
  onLink,
  onDelete,
}: {
  tpl: PromptTemplate;
  onUse: () => void;
  onEdit: () => void;
  onDuplicate: () => void;
  onExport: () => void;
  onLink: () => void;
  onDelete: () => void;
}): JSX.Element {
  const fields = effectiveFields(tpl);
  const needsProject = requiresProject(fields);
  const lint = lintPromptTemplate(tpl);
  const problems = lint.filter((f) => f.severity !== 'info');
  return (
    <div className="card raise row-between">
      <div style={{ minWidth: 0 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
          <b style={{ fontSize: 14 }}>{tpl.title}</b>
          {tpl.area && <span className="tag">{tpl.area}</span>}
          {tpl.origin === 'imported' && (
            <span className="tag" style={{ fontSize: 10 }}>
              importado
            </span>
          )}
          {needsProject && (
            <span className="tag" style={{ fontSize: 10, color: 'var(--amber-ink)' }}>
              requer projeto
            </span>
          )}
          {problems.length > 0 && (
            <span
              className="tag"
              style={{ fontSize: 10, color: 'var(--red-ink, var(--amber-ink))', display: 'inline-flex', alignItems: 'center', gap: 4 }}
              title={problems.map((f) => f.message).join('\n\n')}
            >
              <AlertTriangle size={11} />
              {problems.length === 1 ? '1 problema' : `${problems.length} problemas`}
            </span>
          )}
        </div>
        {tpl.description && (
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{tpl.description}</div>
        )}
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, flexWrap: 'wrap' }}>
          {tpl.tags.map((t) => (
            <span className="tag" key={t} style={{ fontSize: 10 }}>
              {t}
            </span>
          ))}
          <span style={{ fontSize: 11, color: 'var(--faint)' }}>
            {fields.length === 1 ? '1 campo' : `${fields.length} campos`} · usado {tpl.usage_count}× ·
            editado {relativeTime(tpl.updated_at)}
          </span>
        </div>
      </div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
        <button className="icon-btn" title="Editar" aria-label={`Editar ${tpl.title}`} onClick={onEdit}>
          <Pencil size={15} />
        </button>
        <button className="icon-btn" title="Duplicar" aria-label={`Duplicar ${tpl.title}`} onClick={onDuplicate}>
          <Copy size={15} />
        </button>
        <button className="icon-btn" title="Exportar JSON" aria-label={`Exportar ${tpl.title}`} onClick={onExport}>
          <Download size={15} />
        </button>
        <button
          className="icon-btn"
          title="Gerar link pleiades:// para intranet ou apresentação"
          aria-label={`Gerar link de ${tpl.title}`}
          onClick={onLink}
        >
          <Link2 size={15} />
        </button>
        <button className="icon-btn danger" title="Excluir" aria-label={`Excluir ${tpl.title}`} onClick={onDelete}>
          <Trash2 size={15} />
        </button>
        <button className="btn" onClick={onUse} title="Preencher e inserir na conversa ativa">
          <Play size={14} /> Usar
        </button>
      </div>
    </div>
  );
}

/* ── Editor ───────────────────────────────────────────────────────────────── */

function TemplateEditorModal({
  draft,
  onClose,
}: {
  draft: SavePromptTemplateInput;
  onClose: () => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const { saveTemplate } = useApp();
  const [title, setTitle] = useState(draft.title);
  const [description, setDescription] = useState(draft.description ?? '');
  const [area, setArea] = useState(draft.area ?? '');
  const [tagsText, setTagsText] = useState((draft.tags ?? []).join(', '));
  const [body, setBody] = useState(draft.body);
  const [fields, setFields] = useState<PromptField[]>(draft.fields ?? []);
  const [busy, setBusy] = useState(false);

  const placeholders = useMemo(() => extractPlaceholders(body), [body]);
  const declaredNames = new Set(fields.map((f) => f.name));
  const undeclared = placeholders.filter((p) => !declaredNames.has(p));
  const lintFindings = useMemo(() => lintPromptTemplate({ body, fields }), [body, fields]);

  const addField = (name = ''): void => {
    setFields((list) => [
      ...list,
      { name, label: name ? name.replace(/_/g, ' ') : '', type: 'text', required: true },
    ]);
  };

  const patchField = (index: number, patch: Partial<PromptField>): void => {
    setFields((list) => list.map((f, i) => (i === index ? { ...f, ...patch } : f)));
  };

  const removeField = (index: number): void => {
    setFields((list) => list.filter((_, i) => i !== index));
  };

  const save = async (): Promise<void> => {
    if (!title.trim() || !body.trim()) {
      window.alert('Título e corpo são obrigatórios.');
      return;
    }
    const badField = fields.find((f) => !/^[a-z0-9_]+$/.test(f.name));
    if (badField) {
      window.alert(`Nome de campo inválido: "${badField.name}". Use apenas letras minúsculas, números e _.`);
      return;
    }
    setBusy(true);
    try {
      await saveTemplate({
        ...draft,
        title: title.trim(),
        description: description.trim(),
        area: area.trim(),
        tags: tagsText
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
        body,
        fields,
      });
      onClose();
    } catch (err) {
      window.alert(`Falha ao salvar: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(860px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{draft.template_id ? 'Editar template' : 'Novo template'}</h3>
          <p>
            Escreva o corpo em Markdown com placeholders {'{{campo}}'} — cada campo vira um item do
            formulário na hora do uso.
          </p>
        </div>
        <div className="modal-body">
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div className="form-field">
              <label>Título</label>
              <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Classificar documento…" />
            </div>
            <div className="form-field">
              <label>Área</label>
              <input type="text" value={area} onChange={(e) => setArea(e.target.value)} placeholder="Triagem, Redação…" />
            </div>
          </div>
          <div className="form-field">
            <label>Descrição</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Uma linha explicando quando usar este template"
            />
          </div>
          <div className="form-field">
            <label>Tags (separadas por vírgula)</label>
            <input type="text" value={tagsText} onChange={(e) => setTagsText(e.target.value)} placeholder="classificação, documentos" />
          </div>
          <div className="form-field">
            <label>Corpo do prompt</label>
            <textarea
              rows={8}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder={'Você é um analista… Classifique o arquivo {{arquivo}} nas categorias {{categorias}}.'}
              style={{ fontFamily: 'var(--mono, monospace)', fontSize: 12.5 }}
            />
          </div>

          {undeclared.length > 0 && (
            <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', fontSize: 12, color: 'var(--muted)' }}>
              Placeholders sem campo declarado:
              {undeclared.map((p) => (
                <button key={p} className="tag" style={{ cursor: 'pointer' }} onClick={() => addField(p)} title={`Declarar campo ${p}`}>
                  + {'{{' + p + '}}'}
                </button>
              ))}
            </div>
          )}

          {/* Achados do lint que o hint acima não cobre — sobretudo o {{MAIÚSCULO}},
              que hoje some do formulário e vaza literal para dentro do prompt. */}
          {lintFindings
            .filter((f) => f.code !== 'placeholder_sem_campo')
            .map((f) => (
              <div
                className="banner"
                key={`${f.code}:${f.target}`}
                style={f.severity === 'error' ? { borderColor: 'var(--red, #b91c1c)' } : undefined}
              >
                <AlertTriangle size={16} style={{ flexShrink: 0 }} />
                <span>{f.message}</span>
              </div>
            ))}

          <div className="form-field">
            <label>Campos do formulário</label>
            <div className="stack" style={{ gap: 8 }}>
              {fields.map((f, i) => {
                const orphan = !placeholders.includes(f.name);
                return (
                  <div className="card" key={i} style={{ display: 'grid', gap: 8 }}>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.4fr auto auto auto', gap: 8, alignItems: 'center' }}>
                      <input
                        type="text"
                        value={f.name}
                        onChange={(e) => patchField(i, { name: slugifyFieldName(e.target.value) })}
                        placeholder="nome_do_campo"
                        style={{ fontFamily: 'var(--mono, monospace)', fontSize: 12 }}
                        title="Identificador usado em {{...}} no corpo"
                      />
                      <input
                        type="text"
                        value={f.label}
                        onChange={(e) => patchField(i, { label: e.target.value })}
                        placeholder="Rótulo exibido no formulário"
                      />
                      <select value={f.type} onChange={(e) => patchField(i, { type: e.target.value as PromptFieldType })}>
                        {(Object.keys(FIELD_TYPE_LABEL) as PromptFieldType[]).map((t) => (
                          <option key={t} value={t}>
                            {FIELD_TYPE_LABEL[t]}
                          </option>
                        ))}
                      </select>
                      <label style={{ display: 'flex', gap: 4, alignItems: 'center', fontSize: 12, whiteSpace: 'nowrap' }}>
                        <input
                          type="checkbox"
                          checked={f.required}
                          onChange={(e) => patchField(i, { required: e.target.checked })}
                        />
                        obrigatório
                      </label>
                      <button className="icon-btn danger" title="Remover campo" onClick={() => removeField(i)}>
                        <X size={14} />
                      </button>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                      {f.type === 'select' ? (
                        <input
                          type="text"
                          value={(f.options ?? []).join(', ')}
                          onChange={(e) =>
                            patchField(i, {
                              options: e.target.value.split(',').map((o) => o.trim()).filter(Boolean),
                            })
                          }
                          placeholder="Opções separadas por vírgula"
                        />
                      ) : (
                        <input
                          type="text"
                          value={f.placeholder ?? ''}
                          onChange={(e) => patchField(i, { placeholder: e.target.value || undefined })}
                          placeholder="Placeholder (dica dentro do campo)"
                        />
                      )}
                      {!isFilePromptField(f.type) && (
                        <input
                          type="text"
                          value={f.default_value ?? ''}
                          onChange={(e) => patchField(i, { default_value: e.target.value || undefined })}
                          placeholder="Valor padrão (opcional)"
                        />
                      )}
                    </div>
                    {orphan && (
                      <span style={{ fontSize: 11, color: 'var(--amber-ink)' }}>
                        ⚠ Este campo não aparece como {'{{' + (f.name || '…') + '}}'} no corpo — não entrará no formulário.
                      </span>
                    )}
                  </div>
                );
              })}
              <button className="btn ghost" onClick={() => addField()} style={{ justifySelf: 'start' }}>
                <Plus size={14} /> Adicionar campo
              </button>
            </div>
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" onClick={() => void save()} disabled={busy}>
            <BookOpen size={14} /> Salvar template
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── helpers ─────────────────────────────────────────────────────────────── */

function slugifyFieldName(value: string): string {
  return value
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^a-z0-9_]+/g, '_')
    .replace(/^_+/, '');
}

