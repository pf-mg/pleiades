import { useEffect, useMemo, useRef, useState } from 'react';
import { AtSign, CornerDownLeft, FileText, ShieldCheck, X } from 'lucide-react';
import type { FileMention, WorkspaceFile } from '@pleiades/contracts';
import { getClient } from '../client';
import { useActiveProject, useActiveSession, useApp } from '../store';
import { PATH_IMPLICATION } from '../util';
import { ModelSelector } from './ModelSelector';

function flatten(nodes: WorkspaceFile[], acc: WorkspaceFile[] = []): WorkspaceFile[] {
  for (const n of nodes) {
    if (n.kind === 'file') acc.push(n);
    if (n.children) flatten(n.children, acc);
  }
  return acc;
}

export function Composer(): JSX.Element {
  const { sendMessage } = useApp();
  const session = useActiveSession();
  const project = useActiveProject();
  const [text, setText] = useState('');
  const [mentions, setMentions] = useState<FileMention[]>([]);
  const [files, setFiles] = useState<WorkspaceFile[]>([]);
  const [ac, setAc] = useState<{ open: boolean; query: string; index: number }>({
    open: false,
    query: '',
    index: 0,
  });
  const taRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    setMentions([]);
    setText('');
  }, [session?.session_id]);

  useEffect(() => {
    if (!project) {
      setFiles([]);
      return;
    }
    void getClient()
      .listWorkspaceFiles(project.project_id)
      .then((tree) => setFiles(flatten(tree)));
  }, [project?.project_id]);

  const candidates = useMemo(() => {
    const q = ac.query.toLowerCase();
    return files
      .filter((f) => !q || f.name.toLowerCase().includes(q) || f.relative_path.toLowerCase().includes(q))
      .slice(0, 6);
  }, [files, ac.query]);

  const path = session?.inference_path ?? 'local_only';
  const nonLocal = path !== 'local_only';

  const autosize = (): void => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, 200) + 'px';
  };

  const onChange = (v: string): void => {
    setText(v);
    const caret = taRef.current?.selectionStart ?? v.length;
    const before = v.slice(0, caret);
    const match = /(?:^|\s)@([\wÀ-ú.\-/]*)$/.exec(before);
    if (match && files.length > 0) {
      setAc({ open: true, query: match[1] ?? '', index: 0 });
    } else {
      setAc((a) => ({ ...a, open: false }));
    }
    requestAnimationFrame(autosize);
  };

  const choose = (f: WorkspaceFile): void => {
    setText((prev) => {
      const caret = taRef.current?.selectionStart ?? prev.length;
      const before = prev.slice(0, caret);
      const after = prev.slice(caret);
      const replaced = before.replace(/@([\wÀ-ú.\-/]*)$/, `@${f.name} `);
      return replaced + after;
    });
    setMentions((prev) =>
      prev.some((m) => m.file_id === f.file_id)
        ? prev
        : [
            ...prev,
            {
              file_id: f.file_id,
              label: `@${f.name}`,
              relative_path: f.relative_path,
              hash: null,
              size_bytes: f.size_bytes,
            },
          ],
    );
    setAc({ open: false, query: '', index: 0 });
    requestAnimationFrame(() => {
      taRef.current?.focus();
      autosize();
    });
  };

  const removeMention = (id: string): void => setMentions((prev) => prev.filter((m) => m.file_id !== id));

  const submit = (): void => {
    const t = text.trim();
    if (!t) return;
    if (nonLocal && mentions.length > 0) {
      const ok = window.confirm(
        `Enviar conteúdo de ${mentions.length} arquivo(s) para ${labelFor(path)} usando ${session?.model ?? 'modelo atual'}?`,
      );
      if (!ok) return;
    }
    void sendMessage(t, mentions);
    setText('');
    setMentions([]);
    requestAnimationFrame(autosize);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>): void => {
    if (ac.open && candidates.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setAc((a) => ({ ...a, index: (a.index + 1) % candidates.length }));
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        setAc((a) => ({ ...a, index: (a.index - 1 + candidates.length) % candidates.length }));
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        const f = candidates[ac.index];
        if (f) choose(f);
        return;
      }
      if (e.key === 'Escape') {
        setAc((a) => ({ ...a, open: false }));
        return;
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="composer">
      <div className="composer-inner">
        {mentions.length > 0 && (
          <div className="mention-chips">
            {mentions.map((m) => (
              <span className="chip" key={m.file_id}>
                <FileText size={12} />
                {m.relative_path}
                <button onClick={() => removeMention(m.file_id)} aria-label={`Remover ${m.label}`}>
                  <X size={12} />
                </button>
              </span>
            ))}
          </div>
        )}

        {nonLocal && mentions.length > 0 && (
          <div className="banner" style={{ marginBottom: 8 }}>
            <ShieldCheck size={16} />
            Conteúdo de {mentions.length} arquivo(s) será enviado a <b>{labelFor(path)}</b> — destino não local.
            Confirme ao enviar.
          </div>
        )}

        <div className="field">
          {ac.open && candidates.length > 0 && (
            <div className="autocomplete">
              <div className="ac-head eyebrow">Arquivos do projeto · {project?.name}</div>
              {candidates.map((f, i) => (
                <button
                  key={f.file_id}
                  className="ac-item"
                  data-active={i === ac.index}
                  onMouseEnter={() => setAc((a) => ({ ...a, index: i }))}
                  onClick={() => choose(f)}
                >
                  <FileText size={15} color="var(--blue)" />
                  <span className="acn">{f.name}</span>
                  <span className="acp">{f.relative_path}</span>
                </button>
              ))}
            </div>
          )}
          <textarea
            ref={taRef}
            value={text}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            placeholder={
              project
                ? `Converse ou peça uma tarefa. Use @ para upload de arquivos de ${project.name}…`
                : 'Pergunte qualquer coisa. Anexe um projeto para ativar o modo agentico…'
            }
          />
          <div className="composer-bar">
            <div className="left">
              <ModelSelector />
              {project && (
                <button
                  className="icon-btn"
                  title="Mencionar arquivo (@)"
                  onClick={() => {
                    setText((t) => t + (t.endsWith(' ') || t === '' ? '@' : ' @'));
                    setAc({ open: true, query: '', index: 0 });
                    taRef.current?.focus();
                  }}
                >
                  <AtSign size={16} />
                </button>
              )}
            </div>
            <span className="send-hint" title={PATH_IMPLICATION[path]}>
              {PATH_IMPLICATION[path]}
            </span>
            <button className="btn" onClick={submit} disabled={!text.trim()}>
              Enviar <CornerDownLeft size={14} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function labelFor(path: string): string {
  return path === 'pleiades_server'
    ? 'PLEIADES Server'
    : path === 'openshift_ai'
      ? 'Red Hat OpenShift AI'
      : 'Provedor Pi (externo)';
}
