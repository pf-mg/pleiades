/**
 * F6 — Rotinas em batch (fase 0: disparo imediato).
 *
 * A rotina define O QUÊ (template F2 ou tarefa de persona F1); o disparo define
 * SOBRE O QUÊ (pasta/glob do workspace) e passa por uma confirmação com estimativa
 * antes de qualquer execução (invariante §5.4 da spec). Cada item vira uma sessão
 * auditável, aberta pela lista de execuções.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CircleCheck,
  CircleSlash,
  CircleX,
  Loader2,
  ListChecks,
  Pause,
  Pencil,
  Play,
  Plus,
  Trash2,
  X,
} from 'lucide-react';
import {
  BATCH_ITEM_FILE_TOKEN,
  BATCH_RUN_STATUS_LABEL,
  effectiveConcurrency,
  isFilePromptField,
  rebaseRoutineToProject,
  ROUTINE_CONCURRENCY_CHOICES,
  type BatchInput,
  type BatchRun,
  type BatchRunItem,
  type BatchSchedule,
  type Routine,
  pathForMode,
  type RoutineAction,
  routineEligibleModels,
  type SaveRoutineInput,
} from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp } from '../store';
import { modeForEndpoint, PATH_LABEL, relativeTime } from '../util';
import { APP_EYEBROW } from '@shared/brand';
import { useEscapeToClose } from './common';

const client = getClient();

const RUN_STATUS_LABEL = BATCH_RUN_STATUS_LABEL;

const ITEM_STATUS_LABEL: Record<BatchRunItem['status'], string> = {
  pending: 'na fila',
  running: 'executando…',
  succeeded: 'ok',
  failed: 'erro',
  waiting_approval: 'aguardando aprovação',
  skipped: 'pulado',
  cancelled: 'cancelado',
};

/** Próxima ocorrência de HH:MM (hoje se ainda não passou; senão amanhã), em ISO local. */
function nextOccurrenceISO(hhmm: string): string {
  const [h, m] = hhmm.split(':').map((v) => parseInt(v, 10));
  const at = new Date();
  at.setHours(h ?? 0, m ?? 0, 0, 0);
  if (at.getTime() <= Date.now()) at.setDate(at.getDate() + 1);
  return at.toISOString();
}

function scheduledLabel(run: BatchRun): string | null {
  if (run.schedule.kind !== 'at') return null;
  const at = new Date(run.schedule.start_at);
  const overdue = at.getTime() <= Date.now() && run.status === 'scheduled';
  const when = at.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  return overdue ? `${when} (horário passou com o app fechado)` : when;
}

function runStatusTone(status: BatchRun['status']): string {
  switch (status) {
    case 'succeeded':
      return 'var(--accent)';
    case 'completed_with_errors':
    case 'waiting_approval':
    case 'paused':
      return 'var(--warn)';
    case 'cancelled':
      return 'var(--muted)';
    default:
      return 'var(--zone-inst)';
  }
}

export function RoutinesPanel(): JSX.Element {
  const { projects, templates, personas, sessions, selectSession, refreshSessions, showToast } = useApp();
  const [routines, setRoutines] = useState<Routine[]>([]);
  const [runs, setRuns] = useState<BatchRun[]>([]);
  const [editing, setEditing] = useState<SaveRoutineInput | null>(null);
  const [launching, setLaunching] = useState<Routine | null>(null);
  const [openRunId, setOpenRunId] = useState<string | null>(null);

  const reload = useCallback(async () => {
    const [r, br] = await Promise.all([client.listRoutines(), client.listBatchRuns()]);
    setRoutines(r);
    setRuns(br);
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  // Enquanto houver run em execução (ou agendado/aguardando gate, que mudam sozinhos),
  // atualiza a lista periodicamente (progresso vivo).
  const hasActive = runs.some((r) => r.status === 'running' || r.status === 'scheduled' || r.status === 'waiting_approval');
  useEffect(() => {
    if (!hasActive) return;
    const t = window.setInterval(() => void reload(), 1500);
    return () => window.clearInterval(t);
  }, [hasActive, reload]);

  const routineName = (id: string): string => routines.find((r) => r.routine_id === id)?.name ?? id;
  const projectName = (id: string): string => projects.find((p) => p.project_id === id)?.name ?? id;

  const actionSummary = (action: RoutineAction): string =>
    action.kind === 'prompt_template'
      ? `Template: ${templates.find((t) => t.template_id === action.template_id)?.title ?? action.template_id}`
      : `Persona: ${personas.find((p) => p.persona_id === action.persona_id)?.name ?? action.persona_id}`;

  return (
    <div className="panel-view">
      <div className="pv-inner">
        <div className="pv-head">
          <span className="eyebrow">{APP_EYEBROW}</span>
          <h2>Rotinas</h2>
          <p>
            Tarefas padronizadas aplicadas a um conjunto de arquivos do projeto — cada arquivo gera uma
            conversa auditável. Você confirma o alcance (quantos arquivos, qual rota) antes de cada disparo.
          </p>
        </div>

        <div className="row-between" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Minhas rotinas</h3>
          <button className="btn" onClick={() => setEditing(emptyRoutineDraft(projects[0]?.project_id ?? ''))}>
            <Plus size={15} /> Nova rotina
          </button>
        </div>

        {routines.length === 0 && (
          <div className="card">
            <ListChecks size={18} />
            <p style={{ margin: '6px 0 0' }}>
              Nenhuma rotina ainda. Crie uma a partir de um template da biblioteca de prompts (ex.:
              &quot;Classificar documento&quot;) e aplique-a a uma pasta inteira de uma vez.
            </p>
          </div>
        )}

        <div className="stack">
          {routines.map((r) => (
            <div key={r.routine_id} className="card raise row-between">
              <div style={{ minWidth: 0 }}>
                <strong>{r.name}</strong>
                {r.description && <p style={{ margin: '2px 0' }}>{r.description}</p>}
                <p style={{ margin: '2px 0', opacity: 0.75, fontSize: 12 }}>
                  {projectName(r.project_id)} · {actionSummary(r.action)} · rota:{' '}
                  {PATH_LABEL[r.inference_path ?? pathForMode(r.inference_route)]}
                  {r.output ? ` · saída: *${r.output.suffix}` : ''}
                  {effectiveConcurrency(r.max_concurrency) > 1 ? ` · ${effectiveConcurrency(r.max_concurrency)} simultâneos` : ''}
                  {r.model ? ` · modelo: ${r.model}` : ''}
                  {r.last_run_at ? ` · última execução ${relativeTime(r.last_run_at)}` : ''}
                </p>
              </div>
              <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                <button className="btn" onClick={() => setLaunching(r)}>
                  <Play size={14} /> Rodar…
                </button>
                <button className="icon-btn" title="Editar" onClick={() => setEditing({ ...r })}>
                  <Pencil size={15} />
                </button>
                <button
                  className="icon-btn danger"
                  title="Excluir"
                  onClick={() => {
                    if (!window.confirm(`Excluir a rotina "${r.name}"? O histórico de execuções é preservado.`)) return;
                    void client.deleteRoutine(r.routine_id).then(reload);
                  }}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            </div>
          ))}
        </div>

        <h3 style={{ marginTop: 28 }}>Execuções</h3>
        {runs.length === 0 && <p style={{ opacity: 0.7 }}>Nenhuma execução ainda.</p>}
        <div className="stack">
          {runs.map((run) => (
            <button
              key={run.run_id}
              className="card raise row-between"
              style={{ textAlign: 'left', cursor: 'pointer', width: '100%' }}
              onClick={() => setOpenRunId(run.run_id)}
            >
              <div style={{ minWidth: 0 }}>
                <strong>{routineName(run.routine_id)}</strong>
                <p style={{ margin: '2px 0', opacity: 0.75, fontSize: 12 }}>
                  {run.items_total} item(ns) · {relativeTime(run.created_at)}
                  {run.status === 'scheduled' && scheduledLabel(run) ? ` · início: ${scheduledLabel(run)}` : ''}
                  {run.summary ? ` · ${run.summary}` : ''}
                </p>
              </div>
              <span className="tag" style={{ color: runStatusTone(run.status), flexShrink: 0 }}>
                {run.status === 'running' && <Loader2 size={12} className="spin" style={{ marginRight: 4 }} />}
                {RUN_STATUS_LABEL[run.status]}
              </span>
            </button>
          ))}
        </div>
      </div>

      {editing && (
        <RoutineEditor
          draft={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            showToast('Rotina salva ✓');
            void reload();
          }}
        />
      )}
      {launching && (
        <RunWizard
          routine={launching}
          onClose={() => setLaunching(null)}
          onStarted={(run) => {
            setLaunching(null);
            setOpenRunId(run.run_id);
            void reload();
          }}
        />
      )}
      {openRunId && (
        <RunDetail
          runId={openRunId}
          routineName={routineName}
          onClose={() => {
            setOpenRunId(null);
            void reload();
          }}
          openSession={(sid) => {
            // A sessão foi criada pelo runner e pode ainda não estar na lista do renderer.
            void refreshSessions().then(() => selectSession(sid));
          }}
          hasSession={(sid) => sessions.some((s) => s.session_id === sid)}
        />
      )}
    </div>
  );
}

function emptyRoutineDraft(projectId: string): SaveRoutineInput {
  return {
    name: '',
    description: '',
    project_id: projectId,
    action: { kind: 'prompt_template', template_id: '', input_mapping: {} },
    output: null,
    model: null,
    inference_path: null,
    git_granularity: 'end_of_run',
    max_concurrency: 1,
  };
}

/* ── Editor de rotina (Ação → Revisão implícita no rodapé) ──────────────────── */

function RoutineEditor({
  draft,
  onClose,
  onSaved,
}: {
  draft: SaveRoutineInput;
  onClose: () => void;
  onSaved: () => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const { projects, templates, personas, models } = useApp();
  const [form, setForm] = useState<SaveRoutineInput>(draft);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const activeProjects = projects.filter((p) => !p.archived);
  const project = projects.find((p) => p.project_id === form.project_id);
  // Projeto de origem da edição: comparar com o do formulário diz se ESTE salvamento move a
  // rotina — é o gatilho do aviso de rota redefinida (o backend refaz a conta de todo modo).
  const originProjectId = useRef(draft.project_id).current;
  const movingProject = !!form.routine_id && form.project_id !== originProjectId;
  const action = form.action;
  const actionPersona =
    action.kind === 'persona_task' ? personas.find((p) => p.persona_id === action.persona_id) : undefined;
  /**
   * O que limita a escolha é a CUSTÓDIA permitida (F16 §4.1) — perfil de sigilo do projeto
   * ∩ teto da persona, quando a ação é tarefa de persona —, não a igualdade com a rota
   * padrão do projeto. Um projeto que permite assinatura externa também permite rodar
   * local, que é estritamente mais restritivo; filtrar por igualdade de rota escondia
   * justamente as opções mais seguras. Mesma regra do seletor de modelo da conversa
   * (`ModelSelector`) e do editor de personas (`AssistantsPanel`).
   */
  const secrecyProfiles = [project?.secrecy_profile, actionPersona?.secrecy_ceiling];
  const eligibleModels = routineEligibleModels(models, secrecyProfiles);
  const route = form.inference_route ?? project?.default_inference_policy ?? 'local_only';
  /**
   * O rótulo mostra o CAMINHO, não o modo: um servidor OpenAI-compat institucional tem modo
   * `openshift_ai_allowed` (o modo institucional que existe), e escrever "OpenShift AI" ao
   * lado de um vLLM do laboratório seria dizer ao usuário algo que não é verdade.
   */
  const routePath = form.inference_path ?? pathForMode(route);
  /** Modelo gravado que deixou de ser elegível (perfil do projeto ou da persona mudou depois). */
  const savedModelBlocked = !!form.model && !eligibleModels.some((m) => m.model_id === form.model);
  const template =
    action.kind === 'prompt_template' ? templates.find((t) => t.template_id === action.template_id) ?? null : null;

  /**
   * Modelo e rota andam juntos: o runner cria a sessão do item com o PROVEDOR derivado da
   * rota da rotina e o MODELO gravado nela. Gravados em desacordo, o lote rodaria mandando
   * o modelo de uma rota para o provedor de outra — daí a rota acompanhar a escolha do
   * modelo aqui, em vez de ficar presa ao padrão do projeto.
   */
  const pickModel = (modelId: string): void => {
    const chosen = modelId ? models.find((m) => m.model_id === modelId) : undefined;
    setForm((f) => ({
      ...f,
      model: modelId || null,
      inference_route: chosen ? modeForEndpoint(chosen) : project?.default_inference_policy ?? 'local_only',
      // O caminho concreto é o que o runner usa para escolher o provedor da sessão. Guardar
      // só o modo perderia DE QUAL servidor OpenAI-compat o modelo veio (a custódia daquela
      // rota é declarada por provedor), e o lote sairia no lugar errado.
      inference_path: chosen ? chosen.inference_path : null,
    }));
  };

  const setAction = (a: RoutineAction): void => setForm((f) => ({ ...f, action: a }));

  const save = async (): Promise<void> => {
    setError(null);
    if (!form.name.trim()) return setError('Informe um nome para a rotina.');
    if (!form.project_id) return setError('Escolha o projeto da rotina.');
    if (action.kind === 'prompt_template' && !action.template_id) return setError('Escolha o template da rotina.');
    if (action.kind === 'persona_task') {
      if (!action.persona_id) return setError('Escolha a persona da rotina.');
      if (!action.task_prompt.trim()) return setError('Descreva a tarefa da persona.');
    }
    if (form.output && !form.output.suffix.trim()) {
      return setError('Informe o sufixo do arquivo de saída (ex.: .txt).');
    }
    setBusy(true);
    try {
      await client.saveRoutine(form);
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onClick={onClose}>
      {/*
        Formulário largo em duas colunas: os campos curtos (nome/projeto, ação/alvo,
        resultado/execução, commit/modelo) emparelham por afinidade, e só os blocos que
        precisam de linha inteira — cartões, textarea e notas — ocupam as duas colunas.
        Sem isso a rotina virava uma coluna única de ~1300px, sempre com rolagem.
      */}
      <div className="modal form-wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{form.routine_id ? 'Editar rotina' : 'Nova rotina'}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Fechar">
            <X size={16} />
          </button>
        </div>
        <div className="modal-body">
          <div className="form-grid">
            <label className="form-field">
              Nome
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Ex.: Triagem da pasta de entrada" />
            </label>
            <label className="form-field">
              Projeto
              <select
                value={form.project_id}
                onChange={(e) => {
                  const target = projects.find((p) => p.project_id === e.target.value);
                  // Reprojeta no destino já aqui, para a tela mostrar a rota e os modelos do
                  // projeto novo antes de salvar. Voltar ao projeto de origem restaura o que
                  // estava gravado — desistir da troca não deve custar a config antiga.
                  setForm((f) => {
                    const next = { ...f, project_id: e.target.value };
                    if (e.target.value === originProjectId) {
                      return {
                        ...next,
                        inference_route: draft.inference_route,
                        inference_path: draft.inference_path ?? null,
                        model: draft.model ?? null,
                        git_granularity: draft.git_granularity,
                      };
                    }
                    return target ? rebaseRoutineToProject(next, target.default_inference_policy) : next;
                  });
                }}
              >
                <option value="">— escolha —</option>
                {activeProjects.map((p) => (
                  <option key={p.project_id} value={p.project_id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="form-field span-2">
              Descrição (opcional)
              <input value={form.description ?? ''} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            {movingProject && (
              <p className="span-2" style={{ fontSize: 12, color: 'var(--warn)', margin: 0 }}>
                Mover para outro projeto redefine a rota de inferência para a política do projeto de destino
                {project ? ` (${PATH_LABEL[pathForMode(project.default_inference_policy)]})` : ''} e volta o modelo e o commit
                automático ao padrão desse projeto — a rotina nunca leva permissão do projeto antigo. O histórico de
                execuções continua registrado no projeto em que rodou.
              </p>
            )}
          </div>

          <div className="form-grid">
            <label className="form-field">
              Tipo de ação
              <select
                value={action.kind}
                onChange={(e) =>
                  setAction(
                    e.target.value === 'persona_task'
                      ? { kind: 'persona_task', persona_id: '', task_prompt: '' }
                      : { kind: 'prompt_template', template_id: '', input_mapping: {} },
                  )
                }
              >
                <option value="prompt_template">Template da biblioteca de prompts (F2)</option>
                <option value="persona_task">Tarefa de persona (F1)</option>
              </select>
            </label>

            {action.kind === 'prompt_template' && (
              <>
                <label className="form-field">
                  Template
                  <select
                    value={action.template_id}
                    onChange={(e) => {
                      const tpl = templates.find((t) => t.template_id === e.target.value);
                      // Pré-mapeia: primeiro campo de arquivo ← arquivo do lote; demais ← default.
                      const mapping: Record<string, string> = {};
                      let fileMapped = false;
                      for (const f of tpl?.fields ?? []) {
                        if (!fileMapped && isFilePromptField(f.type)) {
                          mapping[f.name] = BATCH_ITEM_FILE_TOKEN;
                          fileMapped = true;
                        } else if (f.default_value !== undefined) {
                          mapping[f.name] = f.default_value;
                        }
                      }
                      setAction({ kind: 'prompt_template', template_id: e.target.value, input_mapping: mapping });
                    }}
                  >
                    <option value="">— escolha —</option>
                    {templates.map((t) => (
                      <option key={t.template_id} value={t.template_id}>
                        {t.title}
                      </option>
                    ))}
                  </select>
                </label>
                {template && template.fields.length > 0 && (
                  <div className="card span-2">
                    <strong style={{ fontSize: 13 }}>Campos do template</strong>
                    <div className="form-grid" style={{ marginTop: 8 }}>
                      {template.fields.map((f) => {
                        const value = action.input_mapping[f.name] ?? '';
                        const isItem = value === BATCH_ITEM_FILE_TOKEN;
                        return (
                          <div key={f.name} className="form-field">
                            {f.label}
                            <div style={{ display: 'flex', gap: 6 }}>
                              <select
                                value={isItem ? 'item' : 'fixed'}
                                onChange={(e) =>
                                  setAction({
                                    ...action,
                                    input_mapping: {
                                      ...action.input_mapping,
                                      [f.name]: e.target.value === 'item' ? BATCH_ITEM_FILE_TOKEN : f.default_value ?? '',
                                    },
                                  })
                                }
                              >
                                <option value="item">Arquivo do lote</option>
                                <option value="fixed">Valor fixo</option>
                              </select>
                              {!isItem && (
                                <input
                                  style={{ flex: 1 }}
                                  value={value}
                                  placeholder={f.placeholder ?? ''}
                                  onChange={(e) =>
                                    setAction({
                                      ...action,
                                      input_mapping: { ...action.input_mapping, [f.name]: e.target.value },
                                    })
                                  }
                                />
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </>
            )}

            {action.kind === 'persona_task' && (
              <>
                <label className="form-field">
                  Persona
                  <select value={action.persona_id} onChange={(e) => setAction({ ...action, persona_id: e.target.value })}>
                    <option value="">— escolha —</option>
                    {personas.map((p) => (
                      <option key={p.persona_id} value={p.persona_id}>
                        {p.icon} {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="form-field span-2">
                  Tarefa (use {BATCH_ITEM_FILE_TOKEN} para referenciar o arquivo do lote)
                  <textarea
                    rows={4}
                    value={action.task_prompt}
                    placeholder={`Ex.: Classifique o documento ${BATCH_ITEM_FILE_TOKEN} nas categorias padrão e liste as entidades citadas.`}
                    onChange={(e) => setAction({ ...action, task_prompt: e.target.value })}
                  />
                </label>
              </>
            )}
          </div>

          <div className="form-grid">
            <label className="form-field">
              Resultado
              <select
                value={form.output ? 'file' : 'chat'}
                onChange={(e) =>
                  setForm({
                    ...form,
                    output:
                      e.target.value === 'file'
                        ? { kind: 'file', suffix: '.txt', folder: null, on_existing: 'skip' }
                        : null,
                  })
                }
              >
                <option value="chat">Uma conversa auditável por arquivo</option>
                <option value="file">Gravar em arquivo (conversa-resumo única)</option>
              </select>
            </label>

            <label className="form-field">
              Execução
              <select
                value={String(form.max_concurrency ?? 1)}
                onChange={(e) => setForm({ ...form, max_concurrency: Number(e.target.value) })}
              >
                {ROUTINE_CONCURRENCY_CHOICES.map((n) => (
                  <option key={n} value={n}>
                    {n === 1 ? '1 arquivo por vez (padrão)' : `${n} arquivos simultaneamente`}
                  </option>
                ))}
              </select>
            </label>
            {(form.max_concurrency ?? 1) > 1 && (
              <p className="span-2" style={{ fontSize: 12, opacity: 0.7, margin: 0 }}>
                Processar em paralelo encurta lotes grandes, mas multiplica o consumo por minuto:
                cada arquivo simultâneo é um processo do Pi na sua máquina e uma requisição a mais
                contra o limite do provedor. Se aparecerem erros de excesso de requisições, reduza.
              </p>
            )}
            {form.output && (
              <div className="card span-2">
                <strong style={{ fontSize: 13 }}>Saída em arquivo</strong>
                <div className="form-grid" style={{ marginTop: 8 }}>
                    <div className="form-field">
                      {/*
                        O rótulo precisa ser UM item do grid: solto, cada `code` e cada trecho de
                        texto viravam linhas próprias e a frase quebrava em quatro.
                      */}
                      <span>
                        Sufixo do arquivo gerado (ex.: <code>.txt</code> → <code>S38932.xml.txt</code>)
                      </span>
                      <input
                        value={form.output.suffix}
                        onChange={(e) => setForm({ ...form, output: { ...form.output!, suffix: e.target.value } })}
                      />
                    </div>
                    <div className="form-field">
                      Pasta de destino (vazio = ao lado do arquivo de entrada)
                      <input
                        value={form.output.folder ?? ''}
                        placeholder="Ex.: resultados"
                        onChange={(e) =>
                          setForm({ ...form, output: { ...form.output!, folder: e.target.value.trim() || null } })
                        }
                      />
                    </div>
                    <div className="form-field">
                      Se o arquivo de saída já existir
                      <select
                        value={form.output.on_existing}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            output: { ...form.output!, on_existing: e.target.value as 'skip' | 'overwrite' },
                          })
                        }
                      >
                        <option value="skip">Pular (idempotente)</option>
                        <option value="overwrite">Sobrescrever</option>
                      </select>
                    </div>
                    <p className="span-2" style={{ margin: 0, fontSize: 12, opacity: 0.7 }}>
                      O harness grava a resposta final de cada item no arquivo — determinístico, sem depender do
                      modelo. Sucessos não geram conversa; falhas mantêm a conversa do item para diagnóstico.
                    </p>
                </div>
              </div>
            )}

            {project?.git_policy === 'auto_on_approval' && (
              <label className="form-field">
                Commit automático (Git)
                <select
                  value={form.git_granularity ?? 'end_of_run'}
                  onChange={(e) =>
                    setForm({ ...form, git_granularity: e.target.value as 'end_of_run' | 'per_file' | 'off' })
                  }
                >
                  <option value="end_of_run">Um commit único ao final da execução</option>
                  <option value="per_file">Um commit por arquivo processado</option>
                  <option value="off">Não commitar automaticamente</option>
                </select>
              </label>
            )}

            {/*
              Modelo ocupa a linha inteira: os rótulos trazem id do modelo + provedor + rota
              (ex.: "Intel/Qwen3.6-35B-A3B-int4-mixed-AutoRound · SEPINF Prod · Servidor
              OpenAI-compat") e em meia largura o nome fica cortado justamente no que
              distingue uma custódia da outra.
            */}
            <label className="form-field span-2">
              Modelo (rota: {PATH_LABEL[routePath]})
              <select value={form.model ?? ''} onChange={(e) => pickModel(e.target.value)}>
                <option value="">
                  Padrão do projeto{project?.default_model ? ` (${project.default_model})` : ''}
                </option>
                {savedModelBlocked && (
                  <option value={form.model ?? ''} disabled>
                    {form.model} — fora do sigilo permitido hoje
                  </option>
                )}
                {eligibleModels.map((m) => (
                  <option key={m.model_id} value={m.model_id}>
                    {m.display_name} · {PATH_LABEL[m.inference_path]}
                  </option>
                ))}
              </select>
            </label>
            {savedModelBlocked && (
              <p className="span-2" style={{ fontSize: 12, color: 'var(--warn)', margin: 0 }}>
                O modelo gravado nesta rotina não é mais permitido pelo sigilo do projeto
                {actionPersona ? ' ou da persona' : ''}. Escolha outro antes de salvar.
              </p>
            )}

            <p className="span-2" style={{ fontSize: 12, opacity: 0.7, margin: 0 }}>
              A lista traz os modelos que o sigilo do projeto
              {actionPersona ? ` e o teto da persona "${actionPersona.name}"` : ''} permite — inclusive os
              mais restritivos que o padrão do projeto. A rota acompanha o modelo escolhido e fica gravada
              na rotina; mudá-la exige editar aqui ou mover a rotina para outro projeto, atos registrados
              na auditoria. Cada arquivo do lote gera uma conversa auditável.
            </p>
          </div>

          {error && <p style={{ color: 'var(--danger)', margin: 0 }}>{error}</p>}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" disabled={busy} onClick={() => void save()}>
            Salvar rotina
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── Disparo: Entradas → Confirmação com estimativa (§5.4) ──────────────────── */

function RunWizard({
  routine,
  onClose,
  onStarted,
}: {
  routine: Routine;
  onClose: () => void;
  onStarted: (run: BatchRun) => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const { projects, templates, personas } = useApp();
  const [folder, setFolder] = useState('');
  const [glob, setGlob] = useState('*');
  const [skipProcessed, setSkipProcessed] = useState(true);
  const [when, setWhen] = useState<'now' | 'at'>('now');
  const [time, setTime] = useState('02:00');
  const [onMissed, setOnMissed] = useState<'ask' | 'run' | 'skip'>('ask');
  // Semeado com o valor da rotina e alterável só para ESTE disparo: dá para acelerar um
  // lote grande sem reconfigurar a rotina (e sem que a mudança sobreviva ao run).
  // Rotina gravada antes do campo existir chega sem `max_concurrency` — o normalizador dos
  // contratos é o mesmo que o runner usa, então tela e execução nunca divergem.
  const [concurrency, setConcurrency] = useState(() => effectiveConcurrency(routine.max_concurrency));
  const [files, setFiles] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const debounce = useRef<number | null>(null);

  const project = projects.find((p) => p.project_id === routine.project_id);
  const input: BatchInput = useMemo(
    () => ({ kind: 'folder', relative_path: folder.trim(), glob: glob.trim() || '*' }),
    [folder, glob],
  );

  // Preview vivo do conjunto: reconta os arquivos a cada mudança de pasta/glob.
  useEffect(() => {
    if (debounce.current !== null) window.clearTimeout(debounce.current);
    debounce.current = window.setTimeout(() => {
      client
        .previewBatchInput(routine.project_id, input)
        .then((f) => {
          setFiles(f);
          setError(null);
        })
        .catch((err) => setError((err as Error).message));
    }, 300);
    return () => {
      if (debounce.current !== null) window.clearTimeout(debounce.current);
    };
  }, [routine.project_id, input]);

  const actionLabel =
    routine.action.kind === 'prompt_template'
      ? `template "${templates.find((t) => t.template_id === (routine.action as { template_id: string }).template_id)?.title ?? '?'}"`
      : `persona "${personas.find((p) => p.persona_id === (routine.action as { persona_id: string }).persona_id)?.name ?? '?'}"`;

  const start = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      const schedule: BatchSchedule =
        when === 'at'
          ? { kind: 'at', start_at: nextOccurrenceISO(time), run_on_next_launch: onMissed }
          : { kind: 'now' };
      const run = await client.startBatchRun(routine.routine_id, input, {
        skip_processed: skipProcessed,
        schedule,
        max_concurrency: concurrency,
      });
      onStarted(run);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const scheduledFor = when === 'at' ? new Date(nextOccurrenceISO(time)) : null;
  /** Padrão gravado na rotina — rotula a opção correspondente e explica o override. */
  const routineDefault = effectiveConcurrency(routine.max_concurrency);

  return (
    <div className="scrim" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Rodar &quot;{routine.name}&quot;</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Fechar">
            <X size={16} />
          </button>
        </div>
        <div className="modal-body stack">
          <label className="form-field">
            Pasta do workspace (vazio = raiz do projeto)
            <input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="Ex.: documentos" />
          </label>
          <label className="form-field">
            Filtro de arquivos (glob)
            <input value={glob} onChange={(e) => setGlob(e.target.value)} placeholder="Ex.: *.pdf" />
          </label>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
            <input type="checkbox" checked={skipProcessed} onChange={(e) => setSkipProcessed(e.target.checked)} />
            Pular arquivos já processados com sucesso por esta rotina
          </label>

          <label className="form-field">
            Execução
            <select value={String(concurrency)} onChange={(e) => setConcurrency(Number(e.target.value))}>
              {ROUTINE_CONCURRENCY_CHOICES.map((n) => (
                <option key={n} value={n}>
                  {n === 1 ? '1 arquivo por vez' : `${n} arquivos simultaneamente`}
                  {n === routineDefault ? ' — padrão da rotina' : ''}
                </option>
              ))}
            </select>
          </label>
          <p style={{ fontSize: 12, opacity: 0.7, margin: '-4px 0 0' }}>
            {concurrency === routineDefault
              ? 'Vale só para este disparo — para mudar o padrão, edite a rotina.'
              : `Só para este disparo (o padrão da rotina, ${routineDefault === 1 ? '1 arquivo por vez' : `${routineDefault} simultâneos`}, fica como está). ` +
                'Processar em paralelo encurta lotes grandes, mas multiplica o consumo por minuto: ' +
                'cada arquivo simultâneo é um processo do Pi e uma requisição a mais contra o limite do provedor.'}
          </p>

          <label className="form-field">
            Quando
            <select value={when} onChange={(e) => setWhen(e.target.value as 'now' | 'at')}>
              <option value="now">Agora</option>
              <option value="at">Em um horário (ex.: madrugada, com menos carga)</option>
            </select>
          </label>
          {when === 'at' && (
            <div className="card">
              <div className="form-field">
                Iniciar às
                <input type="time" value={time} onChange={(e) => setTime(e.target.value)} />
              </div>
              <div className="form-field" style={{ marginTop: 8 }}>
                Se o app estiver fechado no horário
                <select value={onMissed} onChange={(e) => setOnMissed(e.target.value as 'ask' | 'run' | 'skip')}>
                  <option value="ask">Perguntar na próxima abertura</option>
                  <option value="run">Executar na próxima abertura</option>
                  <option value="skip">Não executar (cancelar)</option>
                </select>
              </div>
              <p style={{ margin: '8px 0 0', fontSize: 12, opacity: 0.7 }}>
                O run só executa com o PLEIADES aberto — mantenha o app aberto (a máquina pode ficar
                bloqueada). Gates encontrados sem você presente pausam o lote em &quot;Aguardando
                aprovação&quot; até sua decisão.
              </p>
            </div>
          )}

          <div className="card">
            <strong style={{ fontSize: 13 }}>Confirmação</strong>
            {files === null && !error && <p style={{ margin: '6px 0 0' }}>Contando arquivos…</p>}
            {files !== null && (
              <p style={{ margin: '6px 0 0' }}>
                <strong>{files.length} arquivo(s)</strong> × {actionLabel} · projeto {project?.name ?? '?'} · rota{' '}
                <strong>{PATH_LABEL[routine.inference_path ?? pathForMode(routine.inference_route)]}</strong>
                {' · modelo '}
                <strong>{routine.model ?? project?.default_model ?? '?'}</strong>
                {routine.model ? '' : ' (padrão do projeto)'}
                {/* O ritmo é parte do alcance que este clique autoriza (spec §5.4). */}
                {concurrency > 1 && (
                  <>
                    {' · até '}
                    <strong>{concurrency} simultâneos</strong>
                  </>
                )}
                {scheduledFor && (
                  <>
                    {' · início às '}
                    <strong>
                      {scheduledFor.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}
                    </strong>
                  </>
                )}
              </p>
            )}
            {files && files.length > 0 && (
              <p style={{ margin: '6px 0 0', fontSize: 12, opacity: 0.7 }}>
                {files.slice(0, 5).join(' · ')}
                {files.length > 5 ? ` · +${files.length - 5}…` : ''}
              </p>
            )}
            {files !== null && routine.output && (
              <p style={{ margin: '6px 0 0' }}>
                Gravará até <strong>{files.length} arquivo(s)</strong> <code>{`<arquivo>${routine.output.suffix}`}</code>{' '}
                {routine.output.folder !== null
                  ? `na pasta ${routine.output.folder || '(raiz)'}`
                  : 'ao lado de cada arquivo de entrada'}
                {routine.output.on_existing === 'skip' ? ' (existentes serão pulados)' : ' (existentes serão sobrescritos)'}
                . Uma única conversa-resumo registrará a execução.
              </p>
            )}
            <p style={{ margin: '6px 0 0', fontSize: 12, opacity: 0.7 }}>
              {routine.output
                ? 'Falhas mantêm a conversa do item para diagnóstico. '
                : 'Cada arquivo gera uma conversa auditável. '}
              Você pode parar o processamento a qualquer momento.
            </p>
          </div>
          {error && <p style={{ color: 'var(--danger)', margin: 0 }}>{error}</p>}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" disabled={busy || !files || files.length === 0} onClick={() => void start()}>
            <Play size={14} /> {when === 'at' ? 'Agendar' : 'Iniciar agora'}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── Detalhe de execução: progresso, Parar/Retomar, sessão por item ─────────── */

function RunDetail({
  runId,
  routineName,
  onClose,
  openSession,
  hasSession,
}: {
  runId: string;
  routineName: (id: string) => string;
  onClose: () => void;
  openSession: (sessionId: string) => void;
  hasSession: (sessionId: string) => boolean;
}): JSX.Element {
  useEscapeToClose(onClose);
  const { showToast } = useApp();
  const [run, setRun] = useState<BatchRun | null>(null);
  const [items, setItems] = useState<BatchRunItem[]>([]);

  const reload = useCallback(async () => {
    const [r, it] = await Promise.all([client.getBatchRun(runId), client.listBatchRunItems(runId)]);
    setRun(r);
    setItems(it);
  }, [runId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    if (run?.status !== 'running' && run?.status !== 'scheduled' && run?.status !== 'waiting_approval') return;
    const t = window.setInterval(() => void reload(), 1200);
    return () => window.clearInterval(t);
  }, [run?.status, reload]);

  const done = items.filter((i) => i.status !== 'pending' && i.status !== 'running').length;

  const itemIcon = (status: BatchRunItem['status']): JSX.Element => {
    switch (status) {
      case 'succeeded':
        return <CircleCheck size={15} style={{ color: 'var(--accent)' }} />;
      case 'failed':
        return <CircleX size={15} style={{ color: 'var(--danger)' }} />;
      case 'running':
        return <Loader2 size={15} className="spin" />;
      case 'skipped':
      case 'cancelled':
        return <CircleSlash size={15} style={{ opacity: 0.5 }} />;
      default:
        return <CircleSlash size={15} style={{ opacity: 0.25 }} />;
    }
  };

  return (
    <div className="scrim" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 640 }}>
        <div className="modal-head">
          <h3>{run ? routineName(run.routine_id) : 'Execução'}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Fechar">
            <X size={16} />
          </button>
        </div>
        <div className="modal-body stack">
          {run && (
            <div className="row-between">
              <span className="tag" style={{ color: runStatusTone(run.status) }}>
                {RUN_STATUS_LABEL[run.status]}
              </span>
              <span style={{ fontSize: 13, opacity: 0.8 }}>
                {done}/{run.items_total} item(ns)
                {effectiveConcurrency(run.max_concurrency) > 1
                  ? ` · até ${effectiveConcurrency(run.max_concurrency)} simultâneos`
                  : ''}
                {run.summary ? ` · ${run.summary}` : ''}
              </span>
              <span style={{ display: 'flex', gap: 6 }}>
                {run.summary_session_id && (
                  <button
                    className="btn ghost"
                    onClick={() => {
                      onClose();
                      openSession(run.summary_session_id!);
                    }}
                  >
                    Abrir resumo
                  </button>
                )}
                {run.status === 'running' && (
                  <button
                    className="btn ghost"
                    onClick={() => {
                      void client.stopBatchRun(runId).then(() => {
                        showToast(
                          effectiveConcurrency(run.max_concurrency) > 1
                            ? 'Parada solicitada — os itens em execução serão interrompidos.'
                            : 'Parada solicitada — o item atual será interrompido.',
                        );
                        void reload();
                      });
                    }}
                  >
                    <Pause size={14} /> Parar
                  </button>
                )}
                {run.status === 'paused' && (
                  <button
                    className="btn"
                    onClick={() => {
                      void client.resumeBatchRun(runId).then(() => void reload());
                    }}
                  >
                    <Play size={14} /> Retomar
                  </button>
                )}
                {run.status === 'scheduled' && (
                  <>
                    <button
                      className="btn"
                      onClick={() => {
                        void client.resumeBatchRun(runId).then(() => void reload());
                      }}
                    >
                      <Play size={14} /> Executar agora
                    </button>
                    <button
                      className="btn ghost"
                      onClick={() => {
                        void client.stopBatchRun(runId).then(() => void reload());
                      }}
                    >
                      <CircleX size={14} /> Cancelar
                    </button>
                  </>
                )}
              </span>
            </div>
          )}
          {run?.status === 'scheduled' && (
            <p style={{ margin: 0, fontSize: 13, opacity: 0.8 }}>
              Início programado: <strong>{scheduledLabel(run)}</strong>. O run só executa com o PLEIADES aberto.
            </p>
          )}
          {run?.status === 'waiting_approval' && (
            <p style={{ margin: 0, fontSize: 13, color: 'var(--warn)' }}>
              O lote ficou sem item executável: todo item ainda em curso aguarda um gate de
              permissão. Abra a conversa de cada item marcado &quot;aguardando aprovação&quot; para
              aprovar ou negar; o lote retoma sozinho a cada decisão.
            </p>
          )}
          <div className="stack" style={{ maxHeight: 380, overflowY: 'auto' }}>
            {items.map((item) => (
              <div key={item.item_id} className="card row-between">
                <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', minWidth: 0 }}>
                  {itemIcon(item.status)}
                  <div style={{ minWidth: 0 }}>
                    <strong style={{ fontSize: 13 }}>{item.input_ref}</strong>
                    <p style={{ margin: '2px 0 0', fontSize: 12, opacity: 0.75 }}>
                      {ITEM_STATUS_LABEL[item.status]}
                      {item.summary ? ` — ${item.summary}` : ''}
                      {item.error && item.status === 'failed' ? ` — ${item.error}` : ''}
                    </p>
                  </div>
                </div>
                {item.session_id && (
                  <button
                    className="btn ghost"
                    style={{ flexShrink: 0 }}
                    onClick={() => {
                      if (item.session_id) {
                        onClose();
                        openSession(item.session_id);
                        if (!hasSession(item.session_id)) showToast('Abrindo conversa do item…');
                      }
                    }}
                  >
                    Abrir conversa
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
