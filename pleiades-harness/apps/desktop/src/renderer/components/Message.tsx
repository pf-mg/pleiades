import { useEffect, useMemo, useState } from 'react';
import { BookMarked, BookOpen, Check, ChevronRight, Copy, FileText, Paperclip, Trash2 } from 'lucide-react';
import type { ApprovalScope, KnowledgeBundle, KnowledgePageMode, KnowledgePageProposal, KnowledgePageType, TrustZone } from '@pleiades/contracts';
import { isWorkspaceKnowledgeBundle } from '@pleiades/contracts';
import { ImageThumb } from '../imageAttachments';
import { getClient } from '../client';
import { useActiveSession, useApp, useEffectiveShowAgentSteps, type UiMessage } from '../store';
import { PATH_IMPLICATION, PATH_LABEL, durationBetween, fullTimestamp, messageTimestamp, personaColorVar, zoneClass, zoneOfSession } from '../util';
import { Md, WorkspaceFileActions, isReadableDoc, useEscapeToClose, type FileReferenceContext } from './common';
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

/**
 * Carimbo de execução — o componente-assinatura do Pleiades.
 *
 * A procedência de um turno era uma pílula discreta ao lado do nome, competindo por espaço
 * com o título. Aqui ela é estrutura fixa da calha: sempre presente, sempre no mesmo lugar,
 * em mono, com a cor da camada de custódia na régua da esquerda. Fechado mostra o que se
 * decide de relance — onde rodou, qual modelo, quanto levou. Aberto vira a trilha de
 * auditoria completa, que antes só existia espalhada por tooltips.
 *
 * Só usa campos que já vêm no `ChatMessage`: nada aqui é inventado para a tela.
 */
function ExecutionStamp({
  m,
  zone,
  personaName,
  personaTint,
}: {
  m: UiMessage;
  /** Custódia efetiva do turno — é ela, e não a rota, que dá a cor da régua do carimbo. */
  zone: TrustZone | null;
  /** Nome da persona vigente no turno, quando houver. O hash identifica a versão do prompt. */
  personaName: string | null;
  /** Cor da persona, para ela continuar reconhecível de relance depois de sair do cabeçalho. */
  personaTint: string | null;
}): JSX.Element | null {
  const [open, setOpen] = useState(false);
  if (!m.inference_path && !m.model) return null;

  const path = m.inference_path;
  const duration = m.completed_at ? durationBetween(m.created_at, m.completed_at) : null;
  const steps = m.tool_call_ids.length;
  const sources = m.bundle_sources?.length ?? 0;

  return (
    <div className={`stamp ${zoneClass(zone)}`}>
      <button
        className="stamp-toggle"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        title={path ? PATH_IMPLICATION[path] : 'Detalhes da execução'}
      >
        <ChevronRight size={11} className="stamp-caret" aria-hidden="true" />
        <span className="stamp-zone">{path ? PATH_LABEL[path] : 'Execução'}</span>
      </button>

      {m.model && (
        <div className="stamp-row">
          <span className="stamp-k">modelo</span>
          <span className="stamp-v" title={m.model}>{m.model}</span>
        </div>
      )}
      {duration && (
        <div className="stamp-row">
          <span className="stamp-k">duração</span>
          <span className="stamp-v">{duration}</span>
        </div>
      )}

      {open && (
        <div className="stamp-more">
          {path && (
            <div className="stamp-row wrap">
              <span className="stamp-k">custódia</span>
              <span className="stamp-v">{PATH_IMPLICATION[path]}</span>
            </div>
          )}
          {personaName && (
            <div className="stamp-row wrap">
              <span className="stamp-k">persona</span>
              <span className="stamp-v" style={personaTint ? { color: personaTint } : undefined}>
                {personaName}
                {m.persona_prompt_hash && ` · sha256 ${m.persona_prompt_hash.slice(0, 12)}…`}
              </span>
            </div>
          )}
          <div className="stamp-row wrap">
            <span className="stamp-k">início</span>
            <span className="stamp-v">{fullTimestamp(m.created_at)}</span>
          </div>
          {m.completed_at && (
            <div className="stamp-row wrap">
              <span className="stamp-k">fim</span>
              <span className="stamp-v">{fullTimestamp(m.completed_at)}</span>
            </div>
          )}
          {steps > 0 && (
            <div className="stamp-row">
              <span className="stamp-k">etapas</span>
              <span className="stamp-v">{steps}</span>
            </div>
          )}
          {sources > 0 && (
            <div className="stamp-row">
              <span className="stamp-k">fontes</span>
              <span className="stamp-v">{sources}</span>
            </div>
          )}
          {m.startup_notice && (
            <div className="stamp-row wrap">
              <span className="stamp-k">cwd</span>
              <span className="stamp-v">{m.startup_notice.cwd}</span>
            </div>
          )}
          <div className="stamp-row wrap">
            <span className="stamp-k">id</span>
            <span className="stamp-v">{m.message_id}</span>
          </div>
        </div>
      )}
    </div>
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
    models,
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
  const governed = m.inference_path === 'pleiades_server';
  const waitingGoverned = m.streaming && governed && m.content.length === 0;
  const sourceLabels = useMemo(() => bundleSourceLabels(m.bundle_sources ?? []), [m.bundle_sources]);
  const [saveLearningOpen, setSaveLearningOpen] = useState(false);

  // Resumo de transição (F5 §5.4): primeira mensagem da sessão continuada, com estilo
  // distinto — não é fala do assistente nem do usuário.
  if (m.role === 'system') {
    return (
      <div className="msg system">
        <div className="msg-gutter">
          <div className="msg-who">Sistema</div>
        </div>
        <div className="msg-body">
          <div className="handoff-note">
            <div className="hn-head eyebrow">Resumo de transição</div>
            <Md fileContext={fileContext}>{m.content}</Md>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={`msg ${isUser ? 'user' : 'assistant'}`}>
      {/* Calha: quem falou, quando, e — no turno do assistente — o carimbo de execução.
          Tudo o que é METADADO vive aqui; a coluna da direita é só o que foi dito. Antes
          esses itens dividiam uma linha com o nome e o primeiro a sumir num título longo
          era justamente a procedência. */}
      <div className="msg-gutter">
        <div className="msg-who">{isUser ? 'Você' : 'PLEIADES'}</div>
        <MessageTime m={m} isUser={isUser} />
        {!isUser && (
          <ExecutionStamp
            m={m}
            zone={zoneOfSession({ inference_path: m.inference_path ?? session!.inference_path, model: m.model ?? session!.model }, models)}
            personaName={withPersona ? (persona ? `${persona.icon} ${persona.name}` : 'persona') : null}
            personaTint={persona ? personaColorVar(persona.color) : null}
          />
        )}
      </div>

      <div className="msg-body">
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
          {!isUser && fileContext?.projectId && (
            <button
              className="msg-action"
              title="Salvar esta resposta como aprendizado revisável numa base OKF"
              aria-label="Salvar aprendizado"
              onClick={(e) => {
                e.currentTarget.blur();
                setSaveLearningOpen(true);
              }}
            >
              <BookMarked size={14} />
              <span>Salvar aprendizado</span>
            </button>
          )}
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

      </div>

      {/* Blocos largos ficam FORA da coluna do texto: atravessam a linha inteira, calha
          inclusive. Tabela, gráfico e cartão de aprovação são a saída mais larga que o
          produto gera — prendê-los à medida de leitura era o defeito da bolha. */}

      {/* agentic artifacts attached to an assistant turn */}
      {!isUser && ((showAgentSteps && m.tool_call_ids.length > 0) || m.permission_request_ids.length > 0 || m.diff_proposal_id) && (
        <div className="msg-wide">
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
        <div className="msg-wide">
          {m.artifact_ids.map((id) => {
            const a = artifacts[id];
            if (!a) return null;
            if (a.kind === 'data_table') return <DataTableCard key={id} artifact={a} />;
            if (a.kind === 'image') return <ImageCard key={id} artifact={a} />;
            if (a.kind === 'chart') return <ChartCard key={id} artifact={a} />;
            return null;
          })}
        </div>
      )}
      {saveLearningOpen && fileContext?.projectId && (
        <SaveLearningModal
          projectId={fileContext.projectId}
          messageId={m.message_id}
          onClose={() => setSaveLearningOpen(false)}
        />
      )}
    </div>
  );
}

function SaveLearningModal({ projectId, messageId, onClose }: { projectId: string; messageId: string; onClose: () => void }): JSX.Element {
  useEscapeToClose(onClose);
  const { showToast, reloadAudit } = useApp();
  const [bundles, setBundles] = useState<KnowledgeBundle[] | null>(null);
  const [bundleId, setBundleId] = useState('');
  const [mode, setMode] = useState<KnowledgePageMode>('create_page');
  const [pageType, setPageType] = useState<KnowledgePageType>('note');
  const [requestedPath, setRequestedPath] = useState('');
  const [proposal, setProposal] = useState<KnowledgePageProposal | null>(null);
  const [path, setPath] = useState('');
  const [markdown, setMarkdown] = useState('');
  const [tab, setTab] = useState<'preview' | 'edit' | 'compare'>('preview');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selectedBundle = bundles?.find((b) => b.bundle_id === bundleId) ?? null;

  useEffect(() => {
    let alive = true;
    // F19 Fase 2 §6 — os dois níveis, projeto primeiro. O padrão continua sendo o projeto:
    // promover um aprendizado a todo o ambiente deve ser um ato deliberado, nunca o caminho
    // de menor resistência.
    void Promise.all([getClient().listKnowledgeBundles(projectId), getClient().listWorkspaceKnowledgeBundles()])
      .then(([doProjeto, doAmbiente]) => {
        if (!alive) return;
        const list = [...doProjeto, ...doAmbiente];
        setBundles(list);
        setBundleId(list[0]?.bundle_id ?? '');
      })
      .catch((err) => {
        if (!alive) return;
        setBundles([]);
        setError((err as Error).message);
      });
    return () => { alive = false; };
  }, [projectId]);

  const propose = async (): Promise<void> => {
    if (!bundleId) return;
    setBusy(true);
    setError(null);
    try {
      const next = await getClient().proposeKnowledgePageUpdate({
        project_id: projectId,
        bundle_id: bundleId,
        source_message_ids: [messageId],
        page_type: pageType,
        mode,
        target_relative_path: requestedPath.trim() || undefined,
      });
      setProposal(next);
      setPath(next.target_relative_path);
      setMarkdown(next.markdown);
      setTab('preview');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const save = async (acceptScanRisk = false): Promise<void> => {
    if (!proposal || !path.trim() || !markdown.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await getClient().saveKnowledgePageUpdate({
        project_id: projectId,
        bundle_id: bundleId,
        target_relative_path: path,
        markdown,
        source_message_ids: [messageId],
        mode,
        accept_scan_risk: acceptScanRisk,
      });
      showToast(result.scan && (result.scan.risk === 'medium' || result.scan.risk === 'high')
        ? `Aprendizado salvo com alerta de segurança em ${result.relative_path}`
        : `Aprendizado salvo em ${result.relative_path} ✓`);
      void reloadAudit();
      onClose();
    } catch (err) {
      const message = (err as Error).message;
      if (message.startsWith('CONFIRM_SCAN:')) {
        const payload = message.slice('CONFIRM_SCAN:'.length);
        const separator = payload.indexOf(':');
        const risk = separator >= 0 ? payload.slice(0, separator) : payload;
        const details = separator >= 0 ? payload.slice(separator + 1) : '';
        const confirmed = window.confirm(`A checagem encontrou risco ${risk}: ${details}\n\nGravar mesmo assim?`);
        setBusy(false);
        if (confirmed) await save(true);
        return;
      }
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  const finalText = proposal && mode === 'append_section'
    ? `${proposal.existing_markdown.trimEnd()}\n\n${markdown.trim()}\n`
    : markdown;

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(920px, 100%)' }} role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Salvar aprendizado</h3>
          <p>Revise o caminho e o Markdown. Nada será gravado antes da confirmação.</p>
        </div>
        <div className="modal-body">
          {bundles === null ? (
            <span style={{ fontSize: 12, color: 'var(--muted)' }}>Carregando bases…</span>
          ) : bundles.length === 0 ? (
            <div className="card" style={{ fontSize: 12 }}>
              Nenhuma base de conhecimento registrada — nem neste projeto, nem no workspace ativo.
            </div>
          ) : !proposal ? (
            <div className="stack" style={{ gap: 12 }}>
              <div className="form-field">
                <label>Base de conhecimento</label>
                {/* Os dois níveis em grupos nomeados: sem a distinção, salvar no ambiente
                    errado é um clique — e num ambiente de investigação isso é vazamento de
                    contexto entre casos (F19 Fase 2 §6). */}
                <select value={bundleId} onChange={(e) => setBundleId(e.target.value)}>
                  <optgroup label="Wikis deste projeto">
                    {bundles
                      .filter((b) => !isWorkspaceKnowledgeBundle(b))
                      .map((b) => <option key={b.bundle_id} value={b.bundle_id}>{b.name}</option>)}
                  </optgroup>
                  {bundles.some(isWorkspaceKnowledgeBundle) && (
                    <optgroup label="Wikis do ambiente — valem para todos os projetos">
                      {bundles
                        .filter(isWorkspaceKnowledgeBundle)
                        .map((b) => <option key={b.bundle_id} value={b.bundle_id}>{b.name}</option>)}
                    </optgroup>
                  )}
                </select>
                {selectedBundle && isWorkspaceKnowledgeBundle(selectedBundle) && (
                  <span style={{ fontSize: 11.5, color: 'var(--warn-ink)', marginTop: 4 }}>
                    Esta página passa a valer para todos os projetos deste workspace, inclusive os futuros.
                  </span>
                )}
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div className="form-field">
                  <label>Operação</label>
                  <select value={mode} onChange={(e) => setMode(e.target.value as KnowledgePageMode)}>
                    <option value="create_page">Criar página</option>
                    <option value="append_section">Acrescentar seção</option>
                  </select>
                </div>
                <div className="form-field">
                  <label>Tipo OKF</label>
                  <select value={pageType} onChange={(e) => setPageType(e.target.value as KnowledgePageType)}>
                    <option value="note">Nota</option>
                    <option value="decision">Decisão</option>
                    <option value="concept">Conceito</option>
                    <option value="procedure">Procedimento</option>
                    <option value="dataset">Conjunto de dados</option>
                  </select>
                </div>
              </div>
              {mode === 'append_section' && (
                <div className="form-field">
                  <label>Página existente</label>
                  <input className="mono" value={requestedPath} onChange={(e) => setRequestedPath(e.target.value)} placeholder="notes/pagina-existente.md" />
                </div>
              )}
            </div>
          ) : (
            <div className="stack" style={{ gap: 10 }}>
              <div className="form-field">
                <label>Caminho relativo à base</label>
                <input value={path} onChange={(e) => setPath(e.target.value)} className="mono" />
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                {(['preview', 'edit', 'compare'] as const).map((value) => (
                  <button key={value} className={`btn ${tab === value ? '' : 'ghost'}`} onClick={() => setTab(value)}>
                    {value === 'preview' ? 'Ler' : value === 'edit' ? 'Editar' : 'Comparar'}
                  </button>
                ))}
              </div>
              {tab === 'preview' && <div className="card" style={{ maxHeight: 420, overflow: 'auto' }}><Md>{finalText}</Md></div>}
              {tab === 'edit' && <textarea rows={18} className="mono" value={markdown} onChange={(e) => setMarkdown(e.target.value)} />}
              {tab === 'compare' && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <div><div className="eyebrow">Antes</div><pre className="card" style={{ maxHeight: 380, overflow: 'auto', whiteSpace: 'pre-wrap' }}>{proposal.existing_markdown || '(arquivo novo)'}</pre></div>
                  <div><div className="eyebrow">Depois</div><pre className="card" style={{ maxHeight: 380, overflow: 'auto', whiteSpace: 'pre-wrap' }}>{finalText}</pre></div>
                </div>
              )}
            </div>
          )}
          {error && <div className="card" style={{ marginTop: 10, fontSize: 12, borderColor: 'var(--danger)' }}>{error}</div>}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>Cancelar</button>
          {!proposal && bundles && bundles.length > 0 && <button className="btn" disabled={busy || !bundleId || (mode === 'append_section' && !requestedPath.trim())} onClick={() => void propose()}>{busy ? 'Preparando…' : 'Preparar rascunho'}</button>}
          {proposal && <button className="btn" disabled={busy || !path.trim() || !markdown.trim()} onClick={() => void save()}>{busy ? 'Gravando…' : 'Gravar na wiki'}</button>}
        </div>
      </div>
    </div>
  );
}
