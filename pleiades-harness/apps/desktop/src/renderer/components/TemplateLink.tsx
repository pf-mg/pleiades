/**
 * TemplateLinkModal — gera o deep link `pleiades://template/<id>` de um template (F2 fase 3).
 *
 * Sem isto o recurso é inutilizável na prática: para montar um link seria preciso ler o
 * `template_id` direto do `store.json`. Aqui o usuário escolhe valores opcionais e leva
 * a URL pronta, mais o trecho HTML já escapado para colar em página de intranet ou slide.
 *
 * Campos de arquivo não aparecem: a invariante de segurança do deep link nunca os
 * preenche por URL, então oferecê-los aqui só produziria um link com aviso de ignorado.
 */
import { useMemo, useState } from 'react';
import { Check, Copy, Link2 } from 'lucide-react';
import { buildTemplateDeepLink, isFilePromptField, type PromptTemplate } from '@pleiades/contracts';
import { effectiveFields } from './TemplateForm';
import { useEscapeToClose } from './common';

/** Escapa `&` para uso dentro de um atributo href — o erro clássico ao colar em HTML. */
function toHtmlSnippet(url: string, label: string): string {
  return `<a href="${url.replace(/&/g, '&amp;')}">${label}</a>`;
}

function CopyButton({ value, label }: { value: string; label: string }): JSX.Element {
  const [done, setDone] = useState(false);
  return (
    <button
      className="btn ghost"
      onClick={() => {
        void navigator.clipboard.writeText(value).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1600);
        });
      }}
    >
      {done ? <Check size={14} /> : <Copy size={14} />} {done ? 'Copiado' : label}
    </button>
  );
}

export function TemplateLinkModal({
  tpl,
  onClose,
}: {
  tpl: PromptTemplate;
  onClose: () => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const fields = useMemo(() => effectiveFields(tpl), [tpl]);
  const linkable = fields.filter((f) => !isFilePromptField(f.type));
  const fileFields = fields.filter((f) => isFilePromptField(f.type));

  const [values, setValues] = useState<Record<string, string>>({});
  const url = buildTemplateDeepLink(tpl.template_id, values);
  const snippet = toHtmlSnippet(url, `Abrir "${tpl.title}" no PLEIADES`);

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Link para “{tpl.title}”</h3>
          <p>
            Abre o PLEIADES com o formulário deste template preenchido. Nada é enviado
            automaticamente — quem clica revisa e confirma.
          </p>
        </div>
        <div className="modal-body">
          {linkable.length > 0 && (
            <>
              <p style={{ fontSize: 12, color: 'var(--muted)', margin: '0 0 8px' }}>
                Valores opcionais. Campo em branco não entra no link.
              </p>
              {linkable.map((f) => (
                <div className="form-field" key={f.name}>
                  <label>
                    {f.label}
                    <span style={{ color: 'var(--faint)', fontWeight: 400 }}> ({f.type})</span>
                  </label>
                  {f.type === 'select' ? (
                    <select
                      value={values[f.name] ?? ''}
                      onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                    >
                      <option value="">— não incluir —</option>
                      {(f.options ?? []).map((o) => (
                        <option key={o} value={o}>
                          {o}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type={f.type === 'date' ? 'date' : 'text'}
                      value={values[f.name] ?? ''}
                      placeholder={f.placeholder ?? 'deixe vazio para não incluir'}
                      onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                    />
                  )}
                </div>
              ))}
            </>
          )}

          {fileFields.length > 0 && (
            <div className="banner">
              <Link2 size={16} style={{ flexShrink: 0 }} />
              <span>
                {fileFields.length === 1 ? 'O campo' : 'Os campos'}{' '}
                <b>{fileFields.map((f) => f.label).join(', ')}</b>{' '}
                {fileFields.length === 1 ? 'é de arquivo do projeto e não entra' : 'são de arquivo do projeto e não entram'}{' '}
                no link — um link nunca escolhe qual arquivo seu vai para a conversa. Quem abrir
                escolhe no formulário, e a conversa precisa ter projeto anexado.
              </span>
            </div>
          )}

          <div className="form-field">
            <label>URL</label>
            <textarea readOnly rows={2} value={url} style={{ fontFamily: 'var(--mono, monospace)', fontSize: 12 }} />
          </div>
          <div className="form-field">
            <label>Para colar em HTML</label>
            <textarea readOnly rows={2} value={snippet} style={{ fontFamily: 'var(--mono, monospace)', fontSize: 12 }} />
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Fechar
          </button>
          <CopyButton value={snippet} label="Copiar HTML" />
          <CopyButton value={url} label="Copiar URL" />
        </div>
      </div>
    </div>
  );
}
