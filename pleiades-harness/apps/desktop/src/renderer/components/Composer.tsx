import { useEffect, useMemo, useRef, useState } from 'react';
import { AtSign, BookOpen, CornerDownLeft, FileText, Paperclip, Plus, ShieldAlert, ShieldCheck, Square, TriangleAlert, X } from 'lucide-react';
import type { FileMention, ImageAttachment, PromptTemplate, TrustZone, WorkspaceFile } from '@pleiades/contracts';
import { getClient } from '../client';
import { ImageThumb, putImageDataUrl } from '../imageAttachments';
import { useActiveProject, useActiveSession, useApp } from '../store';
import { PATH_LABEL, ZONE_IMPLICATION, ZONE_LABEL, zoneClass, zoneOfSession } from '../util';
import { ContextMeter } from './Handoff';
import { ModelSelector } from './ModelSelector';
import { TemplateFormModal, effectiveFields } from './TemplateForm';

/**
 * O chip ao lado de Enviar é a última coisa que o usuário lê antes de o conteúdo sair — e
 * portanto o lugar onde a pergunta certa é "o dado sai daqui?", não "que rota é esta".
 * Por isso ele passou a rotular a CUSTÓDIA. A rota continua no tooltip, para o suporte.
 *
 * O mapa por rota que existia aqui não tinha entrada para `openai_compat`: nessa rota o
 * chip aparecia em branco, justamente a rota em que a custódia não é óbvia.
 */
const ZONE_SHORT_LABEL: Record<TrustZone, string> = {
  machine: 'Local',
  institutional: 'Institucional',
  external: 'Externo',
};

/* Rascunho por conversa: texto + menções + imagens coladas sobrevivem à troca
   de sessão e ao fechamento do app (localStorage do Electron é persistente em
   disco). As imagens em si já vivem em arquivo (savePastedImage); o rascunho
   guarda só os metadados (ImageAttachment) e a miniatura se rehidrata via
   readPastedImage, como no histórico. */
const DRAFT_PREFIX = 'pleiades.composer-draft.';

type ComposerDraft = { text: string; mentions: FileMention[]; images: ImageAttachment[] };

function readDraft(sessionId: string): ComposerDraft | null {
  try {
    const raw = localStorage.getItem(DRAFT_PREFIX + sessionId);
    if (!raw) return null;
    const d = JSON.parse(raw) as Partial<ComposerDraft>;
    if (typeof d.text !== 'string' || !Array.isArray(d.mentions)) return null;
    return { text: d.text, mentions: d.mentions, images: Array.isArray(d.images) ? d.images : [] };
  } catch {
    return null;
  }
}

function writeDraft(sessionId: string, draft: ComposerDraft): void {
  try {
    if (!draft.text.trim() && draft.mentions.length === 0 && draft.images.length === 0) {
      localStorage.removeItem(DRAFT_PREFIX + sessionId);
    } else {
      localStorage.setItem(DRAFT_PREFIX + sessionId, JSON.stringify(draft));
    }
  } catch {
    // storage cheio/indisponível: rascunho segue só em memória
  }
}

export function Composer(): JSX.Element {
  const { sendMessage, stopGeneration, generatingSessions, templates, pendingInsert, clearPendingInsert, useTemplate, models } =
    useApp();
  const session = useActiveSession();
  const project = useActiveProject();
  const [text, setText] = useState('');
  const [mentions, setMentions] = useState<FileMention[]>([]);
  // F11 — imagens coladas (Ctrl/Cmd+V) ainda não enviadas; já persistidas em disco pelo
  // backend (savePastedImage), então remover o chip precisa descartá-las de lá também.
  const [images, setImages] = useState<ImageAttachment[]>([]);
  // Candidatos do dropdown @/+ vêm de uma busca no backend (searchWorkspaceFiles), não de uma
  // lista pré-carregada: listWorkspaceFiles trunca a exibição por pasta (Files tab), então um
  // arquivo além desse limite não apareceria para citar/anexar se dependêssemos dela aqui.
  const [candidates, setCandidates] = useState<WorkspaceFile[]>([]);
  // "reference": @ digitado/autocompletado — só texto, sem ler o arquivo.
  // "attach": botão "+" — anexa o conteúdo do arquivo, além do texto "@nome".
  const [ac, setAc] = useState<{ open: boolean; query: string; index: number; mode: 'reference' | 'attach' }>({
    open: false,
    query: '',
    index: 0,
    mode: 'reference',
  });
  const [tplPicker, setTplPicker] = useState<{ open: boolean; query: string; index: number }>({
    open: false,
    query: '',
    index: 0,
  });
  const [insertedFlash, setInsertedFlash] = useState(false);
  const [formTpl, setFormTpl] = useState<PromptTemplate | null>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const flashTimerRef = useRef<number | null>(null);

  // Publica a altura de REPOUSO do composer (texto vazio, sem menções) em --composer-h.
  // O CSS usa max(--composer-h, --sidebar-foot-h) nos dois docks inferiores (ver Sidebar.tsx),
  // então o mais alto dos dois "vence" e os topos ficam alinhados, independente de fonte/plataforma.
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const publish = (): void => {
      if (taRef.current?.value) return; // digitando/multilinha: mantém a última altura de repouso
      // Chips/anexos/avisos também não são repouso — sem este guard, colar uma imagem
      // inflava --composer-h e os dois docks do rodapé cresciam juntos (F11).
      if (el.querySelector('.mention-chips, .field-attachments, .field-note, .banner')) return;
      document.documentElement.style.setProperty('--composer-h', `${el.getBoundingClientRect().height}px`);
    };
    publish();
    const ro = new ResizeObserver(publish);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Rascunho: espelhos em ref para gravar o estado da sessão anterior no momento
  // exato da troca (o debounce por efeito já cobre a digitação normal).
  const textRef = useRef(text);
  textRef.current = text;
  const mentionsRef = useRef(mentions);
  mentionsRef.current = mentions;
  const imagesRef = useRef(images);
  imagesRef.current = images;
  // id da sessão cujo rascunho já foi carregado — evita gravar texto da sessão
  // antiga sob a chave da nova no commit em que a troca acontece.
  const draftSessionRef = useRef<string | null>(null);

  useEffect(() => {
    // grava o rascunho da sessão que está sendo deixada (imagens incluídas —
    // os arquivos ficam no disco e voltam como chips quando a sessão reabrir)
    if (draftSessionRef.current && draftSessionRef.current !== session?.session_id) {
      writeDraft(draftSessionRef.current, {
        text: textRef.current,
        mentions: mentionsRef.current,
        images: imagesRef.current,
      });
    }
    draftSessionRef.current = session?.session_id ?? null;
    // restaura o rascunho da sessão que está entrando
    const draft = session ? readDraft(session.session_id) : null;
    setText(draft?.text ?? '');
    setMentions(draft?.mentions ?? []);
    setImages(draft?.images ?? []);
    setTplPicker({ open: false, query: '', index: 0 });
    requestAnimationFrame(autosize);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.session_id]);

  // Auto-grava o rascunho a cada edição. Deps sem session_id de propósito: no
  // commit da troca de sessão o texto ainda é o antigo — só o efeito acima pode
  // decidir onde gravá-lo. Aqui só grava quando o texto/menções mudam de fato,
  // e nesse ponto draftSessionRef já aponta para a sessão dona do conteúdo.
  useEffect(() => {
    if (draftSessionRef.current) writeDraft(draftSessionRef.current, { text, mentions, images });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, mentions, images]);

  useEffect(() => {
    return () => {
      if (flashTimerRef.current !== null) window.clearTimeout(flashTimerRef.current);
    };
  }, []);

  // Consome texto/menções pendentes vindos de um template, quebra-gelo ou sugestão.
  useEffect(() => {
    if (!pendingInsert || !session) return;
    const { text: insert, mentions: newMentions } = pendingInsert;
    if (text.trim() && !window.confirm('Já existe uma mensagem em edição. Deseja sobrescrever pelo prompt escolhido?')) {
      clearPendingInsert();
      return;
    }
    setText(insert);
    setMentions(newMentions);
    setInsertedFlash(true);
    if (flashTimerRef.current !== null) window.clearTimeout(flashTimerRef.current);
    flashTimerRef.current = window.setTimeout(() => {
      setInsertedFlash(false);
      flashTimerRef.current = null;
    }, 950);
    clearPendingInsert();
    requestAnimationFrame(() => {
      taRef.current?.focus();
      autosize();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingInsert, session?.session_id, text]);

  // Busca (com debounce) toda vez que o dropdown está aberto e a consulta muda — cobre o
  // projeto inteiro no backend, não só a fatia truncada que a aba Arquivos mostra.
  useEffect(() => {
    if (!ac.open || !project) {
      setCandidates([]);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      void getClient()
        .searchWorkspaceFiles(project.project_id, ac.query)
        .then((results) => {
          if (alive) setCandidates(results);
        });
    }, 150);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [ac.open, ac.query, project?.project_id]);

  const tplCandidates = useMemo(() => {
    const q = tplPicker.query.toLowerCase();
    return templates
      .filter(
        (t) =>
          !q ||
          t.title.toLowerCase().includes(q) ||
          t.area.toLowerCase().includes(q) ||
          t.tags.some((tag) => tag.toLowerCase().includes(q)),
      )
      .slice(0, 6);
  }, [templates, tplPicker.query]);

  const path = session?.inference_path ?? 'local_only';
  const zone = session ? zoneOfSession(session, models) : 'machine';
  const nonLocal = path !== 'local_only';

  // F11 — bloqueio explícito quando a rota/modelo não aceita imagem (§7 da spec): nunca
  // enviar silenciosamente nem degradar para texto; capacidade desconhecida = sem visão.
  const endpoint = session ? models.find((m) => m.model_id === session.model) : undefined;
  const imageBlockReason =
    images.length === 0
      ? null
      : path === 'pleiades_server'
        ? 'Esta rota ainda não suporta imagens. Troque para um modelo local ou provedor externo, ou remova a imagem colada.'
        : !endpoint?.capabilities.includes('vision')
          ? `O modelo ${session?.model ?? 'atual'} não declara suporte a imagens (visão). Troque para um modelo com visão ou remova a imagem colada.`
          : endpoint.runtime === 'lm_studio'
            ? 'O envio de imagens ainda não é suportado para modelos do LM Studio. Use um modelo do Ollama com visão ou remova a imagem colada.'
            : null;

  /** F11 — Ctrl/Cmd+V com imagem no clipboard vira anexo com miniatura, sem picker. */
  const onPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>): void => {
    if (!session) return;
    const imageItems = Array.from(e.clipboardData?.items ?? []).filter(
      (it) => it.kind === 'file' && it.type.startsWith('image/'),
    );
    if (imageItems.length === 0) return;
    e.preventDefault();
    for (const item of imageItems) {
      const blob = item.getAsFile();
      if (blob) void saveImageBlob(blob);
    }
  };

  const saveImageBlob = async (blob: File): Promise<void> => {
    if (!session) return;
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(reader.error ?? new Error('falha ao ler a imagem do clipboard'));
        reader.readAsDataURL(blob);
      });
      const base64 = dataUrl.slice(dataUrl.indexOf(',') + 1);
      const attachment = await getClient().savePastedImage(session.session_id, base64, blob.type);
      putImageDataUrl(attachment.image_id, dataUrl);
      setImages((prev) => [...prev, attachment]);
    } catch (err) {
      window.alert(`Não foi possível colar a imagem: ${(err as Error).message}`);
    }
  };

  const removeImage = (imageId: string): void => {
    // origin cobre o caso de rascunho restaurado após reinício do app, quando o
    // backend não tem mais o path desta imagem em memória
    const img = images.find((i) => i.image_id === imageId);
    void getClient().discardPastedImage(
      imageId,
      session && img ? { session_id: session.session_id, relative_path: img.relative_path } : undefined,
    );
    setImages((prev) => prev.filter((i) => i.image_id !== imageId));
  };

  const autosize = (): void => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, 200) + 'px';
  };

  const onChange = (v: string): void => {
    // "/" como primeiro caractere da composer vazia abre o picker de templates (F2 §11.5).
    if (v === '/' && templates.length > 0) {
      setText('');
      setTplPicker({ open: true, query: '', index: 0 });
      return;
    }
    setText(v);
    const caret = taRef.current?.selectionStart ?? v.length;
    const before = v.slice(0, caret);
    // A consulta aceita espaço (muitos nomes de arquivo têm espaço) — só não cruza quebra de
    // linha nem outro "@" (aí seria uma nova menção). O dropdown fecha sozinho quando a consulta
    // cresce além de qualquer resultado (candidates.length chega a 0).
    const match = /(?:^|\s)@([^\n@]*)$/.exec(before);
    if (match && project) {
      // Preserva o modo (attach/reference) enquanto o dropdown já estava aberto — é assim que
      // continuar digitando após clicar "+" filtra a lista sem perder o modo "attach". Um "@"
      // digitado do zero (dropdown ainda fechado) começa sempre em modo "reference".
      setAc((a) => ({ open: true, query: match[1] ?? '', index: 0, mode: a.open ? a.mode : 'reference' }));
    } else {
      setAc((a) => ({ ...a, open: false }));
    }
    requestAnimationFrame(autosize);
  };

  /** Insere "@" no fim do texto e abre o dropdown de busca de arquivos no modo dado. */
  const triggerPicker = (mode: 'reference' | 'attach'): void => {
    setText((t) => {
      const next = t + (t.endsWith(' ') || t === '' ? '@' : ' @');
      requestAnimationFrame(() => {
        const ta = taRef.current;
        if (!ta) return;
        ta.focus();
        ta.setSelectionRange(next.length, next.length);
      });
      return next;
    });
    setAc({ open: true, query: '', index: 0, mode });
  };

  // Conversa avulsa — anexo via diálogo do SO: o backend copia o arquivo para o diretório
  // da sessão (sandbox da avulsa) e devolve a menção pronta; aqui só viram chips.
  const [attachError, setAttachError] = useState<string | null>(null);
  const attachExternal = async (): Promise<void> => {
    if (!session) return;
    setAttachError(null);
    const paths = await window.pleiades?.selectFiles?.();
    if (!paths || paths.length === 0) return;
    try {
      const added = await getClient().importAttachedFiles(session.session_id, paths);
      setMentions((prev) => {
        const byPath = new Map(prev.map((m) => [m.relative_path, m]));
        for (const m of added) byPath.set(m.relative_path, m);
        return [...byPath.values()];
      });
    } catch (e) {
      setAttachError((e as Error).message);
    }
  };

  const chooseTemplate = (tpl: PromptTemplate): void => {
    setTplPicker({ open: false, query: '', index: 0 });
    if (effectiveFields(tpl).length === 0) {
      // Sem campos: insere direto (via pendingInsert, mesmo caminho da view Prompts).
      useTemplate(tpl.template_id, tpl.body, []);
    } else {
      setFormTpl(tpl);
    }
  };

  const choose = (f: WorkspaceFile): void => {
    const attach = ac.mode === 'attach';
    setText((prev) => {
      const caret = taRef.current?.selectionStart ?? prev.length;
      const before = prev.slice(0, caret);
      const after = prev.slice(caret);
      const replaced = before.replace(/@([^\n@]*)$/, `@${f.name} `);
      return replaced + after;
    });
    setMentions((prev) => {
      const existing = prev.findIndex((m) => m.file_id === f.file_id);
      const next: FileMention = {
        file_id: f.file_id,
        label: `@${f.name}`,
        relative_path: f.relative_path,
        hash: null,
        size_bytes: f.size_bytes,
        attach,
      };
      if (existing === -1) return [...prev, next];
      // Já mencionado: se desta vez veio pelo "+", promove a referência existente a anexo.
      const prior = prev[existing]!;
      const copy = [...prev];
      copy[existing] = { ...prior, attach: prior.attach || attach };
      return copy;
    });
    setAc({ open: false, query: '', index: 0, mode: 'reference' });
    requestAnimationFrame(() => {
      taRef.current?.focus();
      autosize();
    });
  };

  const removeMention = (id: string): void => setMentions((prev) => prev.filter((m) => m.file_id !== id));

  const generating = !!session && generatingSessions.has(session.session_id);
  const stop = (): void => {
    if (session) void stopGeneration(session.session_id);
  };

  const submit = (): void => {
    const t = text.trim();
    if (!t) return;
    if (imageBlockReason) return; // banner de bloqueio já explica o porquê
    const attachedCount = mentions.filter((m) => m.attach).length;
    if (nonLocal && (attachedCount > 0 || images.length > 0)) {
      const parts = [
        ...(attachedCount > 0 ? [`${attachedCount} arquivo(s)`] : []),
        ...(images.length > 0 ? [`${images.length} imagem(ns)`] : []),
      ];
      const ok = window.confirm(
        `Enviar conteúdo de ${parts.join(' e ')} para ${labelFor(path)} usando ${session?.model ?? 'modelo atual'}?`,
      );
      if (!ok) return;
    }
    void sendMessage(t, mentions, images);
    setText('');
    setMentions([]);
    setImages([]);
    requestAnimationFrame(autosize);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>): void => {
    if (tplPicker.open && e.key === 'Escape') {
      setTplPicker((p) => ({ ...p, open: false }));
      return;
    }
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
    <div className="composer" ref={rootRef}>
      <div className="composer-inner">
        {mentions.length > 0 && (
          <div className="mention-chips">
            {mentions.map((m) => (
              <span className="chip" key={m.file_id} title={m.attach ? 'Conteúdo anexado' : 'Só referência — conteúdo não enviado'}>
                {m.attach ? <Paperclip size={12} /> : <FileText size={12} />}
                {m.relative_path}
                <button onClick={() => removeMention(m.file_id)} aria-label={`Remover ${m.label}`}>
                  <X size={12} />
                </button>
              </span>
            ))}
          </div>
        )}

        {nonLocal && (mentions.some((m) => m.attach) || images.length > 0) && (
          <div className="banner" style={{ marginBottom: 8 }}>
            <ShieldCheck size={16} />
            Conteúdo de{' '}
            {[
              ...(mentions.some((m) => m.attach) ? [`${mentions.filter((m) => m.attach).length} arquivo(s)`] : []),
              ...(images.length > 0 ? [`${images.length} imagem(ns)`] : []),
            ].join(' e ')}{' '}
            será enviado a <b>{labelFor(path)}</b> — destino não local. Confirme ao enviar.
          </div>
        )}

        <div className="field" data-inserted={insertedFlash}>
          {insertedFlash && <div className="insert-feedback">Prompt incorporado</div>}
          {tplPicker.open && (
            <div className="autocomplete">
              <div className="ac-head eyebrow">Templates de prompt</div>
              <input
                autoFocus
                type="text"
                value={tplPicker.query}
                placeholder="Buscar template…"
                style={{ margin: '6px 8px', width: 'calc(100% - 16px)' }}
                onChange={(e) => setTplPicker((p) => ({ ...p, query: e.target.value, index: 0 }))}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setTplPicker((p) => ({ ...p, index: (p.index + 1) % Math.max(tplCandidates.length, 1) }));
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setTplPicker((p) => ({
                      ...p,
                      index: (p.index - 1 + Math.max(tplCandidates.length, 1)) % Math.max(tplCandidates.length, 1),
                    }));
                  } else if (e.key === 'Enter') {
                    e.preventDefault();
                    const tpl = tplCandidates[tplPicker.index];
                    if (tpl) chooseTemplate(tpl);
                  } else if (e.key === 'Escape') {
                    setTplPicker((p) => ({ ...p, open: false }));
                    taRef.current?.focus();
                  }
                }}
              />
              <div className="ac-list">
                {tplCandidates.map((t, i) => (
                  <button
                    key={t.template_id}
                    className="ac-item"
                    data-active={i === tplPicker.index}
                    onMouseEnter={() => setTplPicker((p) => ({ ...p, index: i }))}
                    onClick={() => chooseTemplate(t)}
                  >
                    <span className="ac-row">
                      <BookOpen size={15} color="var(--zone-inst)" />
                      <span className="acn">{t.title}</span>
                    </span>
                    <span className="acp">{t.area || t.description}</span>
                  </button>
                ))}
                {tplCandidates.length === 0 && (
                  <div style={{ padding: '8px 12px', fontSize: 12, color: 'var(--faint)' }}>
                    Nenhum template encontrado.
                  </div>
                )}
              </div>
            </div>
          )}
          {ac.open && candidates.length > 0 && (
            <div className="autocomplete">
              <div className="ac-head eyebrow">Arquivos do projeto · {project?.name}</div>
              <div className="ac-list">
                {candidates.map((f, i) => (
                  <button
                    key={f.file_id}
                    className="ac-item"
                    data-active={i === ac.index}
                    onMouseEnter={() => setAc((a) => ({ ...a, index: i }))}
                    onClick={() => choose(f)}
                  >
                    <span className="ac-row">
                      <FileText size={15} color="var(--zone-inst)" />
                      <span className="acn">{f.name}</span>
                    </span>
                    <span className="acp">{f.relative_path}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {images.length > 0 && (
            <div className="field-attachments">
              {images.map((img) => (
                <ImageThumb key={img.image_id} sessionId={session?.session_id} img={img} onRemove={() => removeImage(img.image_id)} />
              ))}
            </div>
          )}
          {attachError && (
            <div className="field-note">
              <ShieldCheck size={14} style={{ flexShrink: 0 }} />
              {attachError}
            </div>
          )}
          {imageBlockReason && (
            <div className="field-note">
              <TriangleAlert size={13} style={{ flexShrink: 0 }} />
              {imageBlockReason}
            </div>
          )}
          <textarea
            ref={taRef}
            value={text}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={onKeyDown}
            onPaste={onPaste}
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
              {templates.length > 0 && (
                <button
                  className="icon-btn"
                  title="Usar template de prompt (/)"
                  onClick={() => setTplPicker((p) => ({ open: !p.open, query: '', index: 0 }))}
                >
                  <BookOpen size={16} />
                </button>
              )}
              {project && (
                <button
                  className="icon-btn"
                  title="Anexar arquivo (envia o conteúdo)"
                  onClick={() => triggerPicker('attach')}
                >
                  <Plus size={16} />
                </button>
              )}
              {!project && session && !!window.pleiades?.selectFiles && (
                <button
                  className="icon-btn"
                  title="Anexar arquivo — copiado para esta conversa e enviado com o turno"
                  onClick={() => void attachExternal()}
                >
                  <Plus size={16} />
                </button>
              )}
              {project && (
                <button
                  className="icon-btn"
                  title="Mencionar arquivo (@) — só referência, sem enviar o conteúdo"
                  onClick={() => triggerPicker('reference')}
                >
                  <AtSign size={16} />
                </button>
              )}
            </div>
            <span
              className={`send-hint ${zoneClass(zone)}`}
              title={
                zone
                  ? `${ZONE_LABEL[zone]} · via ${PATH_LABEL[path]}\n${ZONE_IMPLICATION[zone]}`
                  : `${PATH_LABEL[path]}\nCustódia não declarada para este servidor — declare-a em Configurações › Provedores antes de enviar conteúdo sensível.`
              }
              aria-label={zone ? `Custódia: ${ZONE_LABEL[zone]}` : 'Custódia não declarada'}
            >
              {zone === 'external' ? <ShieldAlert size={13} aria-hidden="true" /> : <ShieldCheck size={13} aria-hidden="true" />}
              {zone ? ZONE_SHORT_LABEL[zone] : 'Custódia?'}
            </span>
            {generating ? (
              <button className="btn stop" onClick={stop} title="Parar geração">
                <Square size={13} fill="currentColor" /> Parar
              </button>
            ) : (
              <button className="btn" onClick={submit} disabled={!text.trim() || !!imageBlockReason}>
                Enviar <CornerDownLeft size={14} />
              </button>
            )}
          </div>
        </div>
        <ContextMeter
          draftChars={text.length + mentions.filter((m) => m.attach).reduce((acc, m) => acc + (m.size_bytes ?? 0), 0)}
        />
      </div>
      {formTpl && (
        <TemplateFormModal
          tpl={formTpl}
          onClose={() => setFormTpl(null)}
          onSubmit={(rendered, newMentions) => {
            useTemplate(formTpl.template_id, rendered, newMentions);
            setFormTpl(null);
          }}
        />
      )}
    </div>
  );
}

function labelFor(path: string): string {
  return path === 'pleiades_server' ? 'PLEIADES Server' : 'Provedor Pi (externo)';
}
