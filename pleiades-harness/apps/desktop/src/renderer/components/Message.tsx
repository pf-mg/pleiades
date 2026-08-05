import { useEffect, useMemo, useState } from 'react';
import { BookMarked, BookOpen, Check, Copy, FileText, Paperclip, Trash2 } from 'lucide-react';
import type { ApprovalScope } from '@pleiades/contracts';
import { ImageThumb } from '../imageAttachments';
import { useActiveSession, useApp, useEffectiveShowAgentSteps, type UiMessage } from '../store';
import { durationBetween, fullTimestamp, messageTimestamp, personaColorVar } from '../util';
import { Md, PathPill, WorkspaceFileActions, isReadableDoc, type FileReferenceContext } from './common';
import { bundleSourceLabels } from './wikiDoc';
import { ChartCard, DataTableCard, DiffCard, ImageCard, PermissionCard, ToolCallCard } from './artifacts';

function CopyButton({ text }: { text: string }): JSX.Element {
  const [copied, setCopied] = useState(false);
  const copy = async (): Promise<void> => {
    let ok = false;
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      // Fallback for contexts where the async Clipboard API is blocked
      // (e.g. unfocused document): copy via a temporary selection.
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.top = '-9999px';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch {
        ok = false;
      }
    }
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }
  };
  return (
    <button
      className={`msg-action${copied ? ' copied' : ''}`}
      onClick={(e) => {
        // Drop focus so :focus-within no longer pins the action bar open after the click —
        // it then hides when the pointer leaves, like Claude/ChatGPT.
        e.currentTarget.blur();
        void copy();
      }}
      title={copied ? 'Copiado' : 'Copiar mensagem'}
      aria-label={copied ? 'Copiado' : 'Copiar mensagem'}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
      <span>{copied ? 'Copiado' : 'Copiar'}</span>
    </button>
  );
}

/**
 * Indicador de atividade do turno agêntico: modelos de reasoning passam minutos emitindo
 * apenas raciocínio e tool calls, sem nenhum token de texto — a bolha ficava parada
 * exatamente na fase de mais trabalho. Esta linha mostra o que está acontecendo agora
 * (ferramenta em execução + último log do Pi), etapas concluídas e o tempo decorrido,
 * a partir dos eventos tool_call_start/end que o renderer já recebe.
 */
function StreamingActivity({ m }: { m: UiMessage }): JSX.Element | null {
  const { toolCalls } = useApp();
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!m.streaming) return;
    const t = window.setInterval(() => setTick((x) => x + 1), 1000);
    return () => window.clearInterval(t);
  }, [m.streaming]);
  if (!m.streaming) return null;

  const calls = m.tool_call_ids.map((id) => toolCalls[id]).filter((tc) => tc != null);
  // A ferramenta "da vez": a mais recente em execução que não seja o wrapper 'pi'
  // (o tool call sintético do processo fica 'running' o turno inteiro — é o fallback).
  const running =
    [...calls].reverse().find((tc) => tc!.status === 'running' && tc!.tool_name !== 'pi') ??
    [...calls].reverse().find((tc) => tc!.status === 'running');
  const concluidas = calls.filter((tc) => tc!.status === 'succeeded' || tc!.status === 'failed').length;
  // Sem ferramenta ativa e com texto já fluindo, o caret basta — não polui.
  if (!running && m.content.trim().length > 0) return null;

  const segundos = Math.max(0, Math.round((Date.now() - Date.parse(m.created_at)) / 1000));
  const tempo = segundos >= 60 ? `${Math.floor(segundos / 60)}min ${String(segundos % 60).padStart(2, '0')}s` : `${segundos}s`;
  const rotulo = !running
    ? 'O modelo está trabalhando (raciocínio e planejamento)'
    : running.tool_name === 'pi'
      ? 'Agentes trabalhando'
      : `Executando ${running.tool_name}`;
  const ultimoLog = running?.log_lines.at(-1)?.trim();

  return (
    <div className="progress-line" style={{ marginTop: 6, display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
      <span className="spinner" />
      <span style={{ fontSize: 12, color: 'var(--muted)' }}>
        {rotulo}… · {tempo}
        {concluidas > 0 && ` · ${concluidas} etapa(s) concluída(s)`}
      </span>
      {ultimoLog && (
        <span className="mono" style={{ fontSize: 10.5, color: 'var(--faint)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '100%' }}>
          {ultimoLog.length > 90 ? `${ultimoLog.slice(0, 90)}…` : ultimoLog}
        </span>
      )}
    </div>
  );
}

/**
 * F3 — chip de uma fonte citada no turno. Sendo uma página Markdown de projeto
 * conhecido, o chip inteiro abre o leitor embutido: conferir a citação é a ação
 * óbvia, e antes ela exigia sair do app para o editor externo.
 */
function BundleSourceChip({
  relativePath,
  label,
  fileContext,
}: {
  relativePath: string;
  /** Nome curto exibido; o caminho completo fica no tooltip e nas ações. */
  label: string;
  fileContext?: FileReferenceContext;
}): JSX.Element {
  const { openWikiDoc } = useApp();
  const projectId = fileContext?.projectId;
  const readable = !!projectId && isReadableDoc(relativePath);
  const open = (): void => {
    if (!readable || !fileContext) return;
    openWikiDoc({ projectId: projectId!, rootPath: fileContext.rootPath, relativePath });
  };

  return (
    <span
      className="chip file-ref"
      style={{ cursor: readable ? 'pointer' : 'default' }}
      role={readable ? 'button' : undefined}
      tabIndex={readable ? 0 : undefined}
      title={
        readable
          ? `${relativePath}\nLer no Pleiades`
          : `${relativePath}\nConsultado neste turno`
      }
      onClick={open}
      onKeyDown={(e) => {
        if (readable && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          open();
        }
      }}
    >
      <FileText size={12} /> {label}
      {fileContext && (
        <WorkspaceFileActions
          rootPath={fileContext.rootPath}
          relativePath={relativePath}
          projectId={projectId}
        />
      )}
    </span>
  );
}

// Usuário: hora de envio. Assistente: hora de término (quando disponível) + duração
// do processamento; durante o streaming não mostra nada para não sugerir término.
function MessageTime({ m, isUser }: { m: UiMessage; isUser: boolean }): JSX.Element | null {
  if (isUser) {
    if (!m.created_at) return null;
    return (
      <span className="msg-time" title={fullTimestamp(m.created_at)}>
        <span className="msg-time-compact">{messageTimestamp(m.created_at)}</span>
        <span className="msg-time-full">{fullTimestamp(m.created_at)}</span>
      </span>
    );
  }

  if (m.streaming) return null;
  const endedAt = m.completed_at ?? m.created_at;
  if (!endedAt) return null;
  const duration = m.completed_at ? durationBetween(m.created_at, m.completed_at) : '';
  const suffix = duration ? ` · ${duration}` : '';
  return (
    <span
      className="msg-time"
      title={`Concluída em ${fullTimestamp(endedAt)}${duration ? ` · processamento: ${duration}` : ''}`}
    >
      <span className="msg-time-compact">{`${messageTimestamp(endedAt)}${suffix}`}</span>
      <span className="msg-time-full">{`${fullTimestamp(endedAt)}${suffix}`}</span>
    </span>
  );
}

export function Message({
  m,
  fileContext,
}: {
  m: UiMessage;
  fileContext?: FileReferenceContext;
}): JSX.Element {
  const {
    toolCalls,
    artifacts,
    perms,
    diffs,
    resolvePermission,
    resolveDiff,
    openTemplateEditor,
    deleteMessagesFrom,
    messages,
    personas,
  } = useApp();
  const session = useActiveSession();
  const showAgentSteps = useEffectiveShowAgentSteps();
  // Selo da persona (F1 §6): a persona trava antes da primeira mensagem, então toda
  // resposta da sessão foi gerada sob ela. O hash (persistido por mensagem) identifica
  // a VERSÃO do prompt no tooltip; durante o streaming ele ainda não está disponível.
  const withPersona = !!session?.persona_id;
  const persona = withPersona ? personas.find((p) => p.persona_id === session!.persona_id) ?? null : null;
  const isUser = m.role === 'user';
  const sessionMessages = session ? messages[session.session_id] ?? [] : [];
  const messageIndex = sessionMessages.findIndex((msg) => msg.message_id === m.message_id);
  const deleteCount = messageIndex >= 0 ? sessionMessages.length - messageIndex : 0;
  const governed = m.inference_path === 'pleiades_server' || m.inference_path === 'openshift_ai';
  const waitingGoverned = m.streaming && governed && m.content.length === 0;
  const sourceLabels = useMemo(() => bundleSourceLabels(m.bundle_sources ?? []), [m.bundle_sources]);

  // Resumo de transição (F5 §5.4): primeira mensagem da sessão continuada, com estilo
  // distinto — não é fala do assistente nem do usuário.
  if (m.role === 'system') {
    return (
      <div className="msg system">
        <div className="handoff-note">
          <div className="hn-head eyebrow">Resumo de transição</div>
          <Md fileContext={fileContext}>{m.content}</Md>
        </div>
      </div>
    );
  }

  return (
    <div className={`msg ${isUser ? 'user' : 'assistant'}`}>
      <div className="who">
        <span className="av">{isUser ? 'V' : 'P'}</span>
        {isUser ? 'Você' : 'PLEIADES'}
        {!isUser && m.inference_path && <PathPill path={m.inference_path} xs />}
        {!isUser && withPersona && (
          <span
            className="tag"
            style={{
              fontSize: 10,
              borderColor: persona ? `color-mix(in srgb, ${personaColorVar(persona.color)} 45%, transparent)` : undefined,
              background: persona ? `color-mix(in srgb, ${personaColorVar(persona.color)} 10%, transparent)` : undefined,
            }}
            title={
              m.persona_prompt_hash
                ? `Resposta gerada com persona · versão do prompt: sha256 ${m.persona_prompt_hash.slice(0, 12)}…`
                : 'Resposta gerada com persona'
            }
          >
            {persona ? `${persona.icon} ${persona.name}` : 'persona'}
          </span>
        )}
        {!isUser && m.model && (
          <span className="mono" style={{ fontSize: 10.5, color: 'var(--faint)' }}>
            {m.model}
          </span>
        )}
        <MessageTime m={m} isUser={isUser} />
      </div>

      <div className="bubble">
        {waitingGoverned ? (
          <span className="progress-line">
            <span className="spinner" /> Processando no caminho governado…
          </span>
        ) : (
          <>
            {/* Procedência do turno (qual API, em que diretório). É metadado da execução,
                não fala do assistente: fica fora de `content` para não entrar no que o
                botão Copiar e a exportação em Markdown levam. */}
            {m.startup_notice && (
              <div className="startup-notice">
                {m.startup_notice.label} em <code>{m.startup_notice.cwd}</code>
              </div>
            )}
            <Md fileContext={fileContext}>{m.content || ' '}</Md>
            {m.streaming && !governed && <span className="caret" />}
          </>
        )}
      </div>
      {!isUser && !waitingGoverned && <StreamingActivity m={m} />}

      {!m.streaming && !waitingGoverned && m.content.trim().length > 0 && (
        <div className="msg-actions">
          <CopyButton text={m.content} />
          {isUser && (
            <>
              <button
                className="msg-action"
                title="Salvar como template de prompt"
                aria-label="Salvar como template de prompt"
                onClick={(e) => {
                  e.currentTarget.blur();
                  openTemplateEditor({ title: '', body: m.content });
                }}
              >
                <BookOpen size={14} />
                <span>Salvar template</span>
              </button>
              <button
                className="msg-action danger"
                title="Apagar esta mensagem e tudo que veio depois"
                aria-label="Apagar mensagens a partir daqui"
                onClick={(e) => {
                  e.currentTarget.blur();
                  const total = deleteCount || 1;
                  const ok = window.confirm(
                    `Apagar ${total} mensagem(ns) e resposta(s) a partir deste ponto? Esta ação não pode ser desfeita.`,
                  );
                  if (ok) void deleteMessagesFrom(m.message_id);
                }}
              >
                <Trash2 size={14} />
                <span>Apagar daqui</span>
              </button>
            </>
          )}
        </div>
      )}

      {/* F11 — imagens coladas enviadas com o turno (miniatura + preview ao clicar) */}
      {isUser && (m.images?.length ?? 0) > 0 && (
        <div className="field-attachments" style={{ padding: 0 }}>
          {(m.images ?? []).map((img) => (
            <ImageThumb key={img.image_id} sessionId={m.session_id} img={img} />
          ))}
        </div>
      )}

      {/* file mentions referenced by a user turn (§12A.2A) */}
      {isUser && m.mentions.length > 0 && (
        <div className="mention-chips" style={{ marginBottom: 0 }}>
          {m.mentions.map((mn) => (
            // `file-ref` dá o posicionamento do menu flutuante de ações (mesmo padrão dos
            // caminhos inline em crases nas respostas), ancorado no hover/focus do chip.
            <span
              className="chip file-ref"
              key={mn.file_id}
              style={{ cursor: 'default' }}
              title={mn.attach ? 'Conteúdo foi anexado a esta mensagem' : 'Só referência — conteúdo não foi enviado'}
            >
              {mn.attach ? <Paperclip size={12} /> : <FileText size={12} />} {mn.relative_path}
              {fileContext && (
                <WorkspaceFileActions
                  rootPath={fileContext.rootPath}
                  relativePath={mn.relative_path}
                  projectId={fileContext.projectId}
                />
              )}
            </span>
          ))}
        </div>
      )}

      {/* F3 — 📚 Fontes: arquivos da base de conhecimento efetivamente lidos no turno */}
      {!isUser && !m.streaming && (m.bundle_sources?.length ?? 0) > 0 && (
        <div style={{ marginTop: 2 }}>
          <div className="eyebrow" style={{ display: 'flex', alignItems: 'center', gap: 5, marginBottom: 4 }}>
            <BookMarked size={12} /> Fontes
          </div>
          <div className="mention-chips" style={{ marginBottom: 0 }}>
            {m.bundle_sources!.map((p, i) => (
              <BundleSourceChip
                key={p}
                relativePath={p}
                label={sourceLabels[i] ?? p}
                fileContext={fileContext}
              />
            ))}
          </div>
        </div>
      )}

      {/* agentic artifacts attached to an assistant turn */}
      {!isUser && ((showAgentSteps && m.tool_call_ids.length > 0) || m.permission_request_ids.length > 0 || m.diff_proposal_id) && (
        <div style={{ display: 'grid', gap: 10, marginTop: 2 }}>
          {showAgentSteps &&
            m.tool_call_ids.map((id) => {
              const tc = toolCalls[id];
              return tc ? <ToolCallCard key={id} tc={tc} /> : null;
            })}
          {m.permission_request_ids.map((id) => {
            const perm = perms[id];
            return perm ? (
              <PermissionCard
                key={id}
                perm={perm}
                onResolve={(d: 'approved' | 'denied', scope: ApprovalScope) =>
                  void resolvePermission(id, d, scope)
                }
              />
            ) : null;
          })}
          {m.diff_proposal_id && diffs[m.diff_proposal_id] && (
            <DiffCard
              diff={diffs[m.diff_proposal_id]!}
              onResolve={(decisions) => void resolveDiff(m.diff_proposal_id!, decisions)}
            />
          )}
        </div>
      )}

      {/* F4 — artefatos de dados (tabela/gráfico): saída PRIMÁRIA, sempre visível (não sob showAgentSteps) */}
      {!isUser && m.artifact_ids.length > 0 && (
        <div style={{ display: 'grid', gap: 10, marginTop: 8 }}>
          {m.artifact_ids.map((id) => {
            const a = artifacts[id];
            if (!a) return null;
            if (a.kind === 'data_table') return <DataTableCard key={id} artifact={a} />;
            if (a.kind === 'image') return <ImageCard key={id} artifact={a} />;
            return <ChartCard key={id} artifact={a} />;
          })}
        </div>
      )}
    </div>
  );
}
