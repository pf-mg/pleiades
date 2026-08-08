/**
 * AssistantsPanel — galeria e editor de personas (F1, RF-016/RF-017).
 *
 * Persona = assistente restrito: instruções de sistema + teto de sigilo + recursos +
 * quebra-gelos (spec docs/feature-f1-personas.md). "Conversar" cria conversa avulsa já
 * com a persona; em conversas de projeto a persona é escolhida no cabeçalho da thread.
 * Ordenação alfabética + busca (decisão §11.3); export/import JSON (F9 fase 1) espelha
 * a biblioteca de prompts (PromptsPanel): export client-side, import validado com origem.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Bot, Copy, Download, Eye, Lock, MessageSquarePlus, Pencil, Plus, Trash2, Upload } from 'lucide-react';
import {
  PERSONA_COLORS,
  isEndpointAllowed,
  parsePersonasExport,
  serializePersonas,
  type KnowledgeBundle,
  type ModelEndpoint,
  type Persona,
  type Project,
  type SavePersonaInput,
  type SecrecyProfile,
} from '@pleiades/contracts';
import { getClient } from '../client';
import { useApp } from '../store';
import { SECRECY_LABEL, downloadJson, personaColorVar, relativeTime, slugify } from '../util';
import { APP_EYEBROW } from '@shared/brand';
import { useEscapeToClose } from './common';

const COLOR_LABEL: Record<(typeof PERSONA_COLORS)[number], string> = {
  violet: 'Violeta',
  blue: 'Azul',
  green: 'Verde',
  amber: 'Âmbar',
  terracotta: 'Terracota',
  red: 'Vermelho',
};

const SECRECY_HELP: Record<SecrecyProfile, string> = {
  local_strict: 'Só modelos locais. O conteúdo nunca sai da máquina.',
  institutional_internal: 'Modelos locais e rotas de custódia institucional (PLEIADES Server ou servidor OpenAI-compat interno).',
  pi_subscriptions_allowed: 'Inclui provedores externos autenticados do Pi.',
  mixed_controlled: 'Todas as rotas, com confirmação antes de conteúdo sair da máquina.',
};

export function AssistantsPanel(): JSX.Element {
  const { personas, projects, deletePersona, importPersonas, startPersonaChat } = useApp();
  const [search, setSearch] = useState('');
  const [editor, setEditor] = useState<{ draft: SavePersonaInput; readOnly: boolean } | null>(null);
  const [projectChatPersona, setProjectChatPersona] = useState<Persona | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return personas;
    return personas.filter(
      (p) => p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q),
    );
  }, [personas, search]);

  const systemPersonas = useMemo(() => filtered.filter((p) => p.origin === 'system'), [filtered]);
  const userPersonas = useMemo(() => filtered.filter((p) => p.origin !== 'system'), [filtered]);

  const remove = async (persona: Persona): Promise<void> => {
    if (!window.confirm(`Excluir a persona "${persona.name}"? Conversas antigas mantêm o registro (hash) da versão usada.`)) return;
    try {
      await deletePersona(persona.persona_id);
    } catch (err) {
      window.alert(`Falha ao excluir: ${(err as Error).message}`);
    }
  };

  const exportOne = (persona: Persona): void => {
    if (persona.enabled_skill_ids.length > 0 || persona.enabled_tool_ids.length > 0 || persona.knowledge_bundle_ids.length > 0) {
      window.alert(persona.knowledge_bundle_ids.length > 0
        ? 'Este assistente depende de bases de projeto. Use “Exportar projeto” para preservar as wikis e seus vínculos.'
        : 'Este assistente possui dependências. Use o pacote de recursos para incluir skills e ferramentas automaticamente.');
      return;
    }
    downloadJson(`${slugify(persona.name, 'persona')}.pleiades-personas.json`, serializePersonas([persona]));
  };

  // Exporta só as personas do usuário: as de sistema são semeadas em todo harness.
  const exportAll = (): void => {
    const own = personas.filter((p) => p.origin !== 'system');
    if (own.length === 0) return;
    if (own.some((p) => p.enabled_skill_ids.length > 0 || p.enabled_tool_ids.length > 0 || p.knowledge_bundle_ids.length > 0)) {
      window.alert('Há assistentes com dependências. Use um pacote de recursos — ou “Exportar projeto” quando houver bases OKF associadas.');
      return;
    }
    downloadJson('assistentes.pleiades-personas.json', serializePersonas(own));
  };

  const onImportFile = async (file: File | undefined): Promise<void> => {
    if (!file) return;
    try {
      const json = await file.text();
      const incoming = parsePersonasExport(json);
      if (incoming.some((p) => p.enabled_skill_ids.length > 0 || p.enabled_tool_ids.length > 0 || p.knowledge_bundle_ids.length > 0)) {
        throw new Error('O JSON contém dependências sem os respectivos recursos. Importe um pacote de recursos ou um pacote de projeto.');
      }
      const added = await importPersonas(json);
      window.alert(added > 0 ? `${added} persona(s) importada(s).` : 'Nenhuma persona nova no arquivo.');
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
            <h2>Assistentes</h2>
            <p>
              Personas são assistentes restritos: instruções próprias, teto de sigilo, skills,
              ferramentas e bases de conhecimento — com trilha de auditoria.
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
            <button className="btn ghost" onClick={exportAll} disabled={!personas.some((p) => p.origin !== 'system')}>
              <Download size={15} /> Exportar tudo
            </button>
            <button className="btn" onClick={() => setEditor({ draft: { name: '', system_prompt: '' }, readOnly: false })}>
              <Plus size={15} /> Nova persona
            </button>
          </div>
        </div>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', margin: '4px 0 14px' }}>
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar por nome ou descrição…"
            style={{ maxWidth: 680, flex: 1 }}
          />
        </div>

        {filtered.length === 0 ? (
          <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
            {personas.length === 0 ? (
              <>
                Nenhuma persona ainda. Crie com <b>Nova persona</b>: dê instruções, um teto de
                sigilo e recursos opcionais — e converse com um assistente sob medida.
              </>
            ) : (
              'Nenhuma persona corresponde à busca.'
            )}
          </div>
        ) : (
          <>
            <PersonaGroup
              title="Assistentes do usuário"
              hint="Criados por você — edite, duplique ou exclua livremente."
              personas={userPersonas}
              emptyText={
                personas.some((p) => p.origin !== 'system')
                  ? 'Nenhum assistente do usuário corresponde à busca.'
                  : 'Você ainda não criou assistentes. Use "Nova persona" acima (ou duplique um do sistema).'
              }
              renderCard={(p) => (
                <PersonaCard
                  key={p.persona_id}
                  persona={p}
                  onChat={() => setProjectChatPersona(p)}
                  onEdit={() => setEditor({ draft: { ...p }, readOnly: false })}
                  onView={() => setEditor({ draft: { ...p }, readOnly: true })}
                  onDuplicate={() => setEditor({ draft: { ...p, persona_id: undefined, name: `${p.name} (cópia)` }, readOnly: false })}
                  onExport={() => exportOne(p)}
                  onDelete={() => void remove(p)}
                />
              )}
            />
            {systemPersonas.length > 0 && (
              <PersonaGroup
                title="Assistentes do sistema"
                hint="Embutidos no PLEIADES: somente leitura. Duplique para criar uma versão editável."
                personas={systemPersonas}
                renderCard={(p) => (
                  <PersonaCard
                    key={p.persona_id}
                    persona={p}
                    onChat={() => setProjectChatPersona(p)}
                    onEdit={() => setEditor({ draft: { ...p }, readOnly: false })}
                    onView={() => setEditor({ draft: { ...p }, readOnly: true })}
                    onDuplicate={() => setEditor({ draft: { ...p, persona_id: undefined, name: `${p.name} (cópia)` }, readOnly: false })}
                    onExport={() => exportOne(p)}
                    onDelete={() => void remove(p)}
                  />
                )}
              />
            )}
          </>
        )}
      </div>

      {editor && <PersonaEditorModal draft={editor.draft} readOnly={editor.readOnly} onClose={() => setEditor(null)} />}
      {projectChatPersona && (
        <ProjectChatModal
          persona={projectChatPersona}
          projects={projects}
          onClose={() => setProjectChatPersona(null)}
          onStart={async (projectId) => {
            await startPersonaChat(projectChatPersona.persona_id, projectId);
            setProjectChatPersona(null);
          }}
        />
      )}
    </div>
  );
}

/** Seção de assistentes com título e dica; renderiza os cards ou um texto de vazio. */
function PersonaGroup({
  title,
  hint,
  personas,
  emptyText,
  renderCard,
}: {
  title: string;
  hint: string;
  personas: Persona[];
  emptyText?: string;
  renderCard: (p: Persona) => JSX.Element;
}): JSX.Element | null {
  if (personas.length === 0 && !emptyText) return null;
  return (
    <div style={{ marginBottom: 20 }}>
      <div className="ctx-section-title eyebrow" style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
        {title}
        <span style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0, color: 'var(--faint)', fontSize: 11.5 }}>
          {hint}
        </span>
      </div>
      <div className="stack">
        {personas.length > 0
          ? personas.map(renderCard)
          : emptyText && (
              <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 12.5 }}>
                {emptyText}
              </div>
            )}
      </div>
    </div>
  );
}

function PersonaAvatar({ icon, color, size = 38 }: { icon: string; color: string; size?: number }): JSX.Element {
  return (
    <span
      aria-hidden
      style={{
        width: size,
        height: size,
        borderRadius: 10,
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontSize: size * 0.55,
        background: `color-mix(in srgb, ${personaColorVar(color)} 16%, transparent)`,
        border: `1px solid color-mix(in srgb, ${personaColorVar(color)} 45%, transparent)`,
        flexShrink: 0,
      }}
    >
      {icon || '🤖'}
    </span>
  );
}

export function SecrecyBadge({ profile }: { profile: SecrecyProfile }): JSX.Element {
  return (
    <span className="tag" style={{ fontSize: 10 }} title={SECRECY_HELP[profile]}>
      <span className="secrecy-dot" style={{ background: secrecyHue(profile), marginRight: 4 }} />
      {SECRECY_LABEL[profile]}
    </span>
  );
}

function secrecyHue(profile: SecrecyProfile): string {
  switch (profile) {
    case 'local_strict':
      return 'var(--green)';
    case 'institutional_internal':
      return 'var(--blue)';
    case 'pi_subscriptions_allowed':
      return 'var(--terracotta)';
    default:
      return 'var(--amber)';
  }
}

function PersonaCard({
  persona,
  onChat,
  onEdit,
  onView,
  onDuplicate,
  onExport,
  onDelete,
}: {
  persona: Persona;
  onChat: () => void;
  onEdit: () => void;
  onView: () => void;
  onDuplicate: () => void;
  onExport: () => void;
  onDelete: () => void;
}): JSX.Element {
  const isSystem = persona.origin === 'system';
  return (
    <div className="card raise row-between">
      <div style={{ display: 'flex', gap: 12, minWidth: 0, alignItems: 'flex-start' }}>
        <PersonaAvatar icon={persona.icon} color={persona.color} />
        <div style={{ minWidth: 0 }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
            <b style={{ fontSize: 14 }}>{persona.name}</b>
            <SecrecyBadge profile={persona.secrecy_ceiling} />
            {isSystem && (
              <span className="tag" style={{ fontSize: 10, display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                <Lock size={9} /> sistema
              </span>
            )}
            {persona.origin === 'imported' && (
              <span className="tag" style={{ fontSize: 10 }}>
                importada
              </span>
            )}
          </div>
          {persona.description && (
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{persona.description}</div>
          )}
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, flexWrap: 'wrap', fontSize: 11, color: 'var(--faint)' }}>
            {persona.default_model && <span className="mono">{persona.default_model}</span>}
            {persona.enabled_skill_ids.length > 0 && (
              <span>{persona.enabled_skill_ids.length === 1 ? '1 skill' : `${persona.enabled_skill_ids.length} skills`}</span>
            )}
            {persona.enabled_tool_ids.length > 0 && (
              <span>{persona.enabled_tool_ids.length === 1 ? '1 ferramenta' : `${persona.enabled_tool_ids.length} ferramentas`}</span>
            )}
            {persona.knowledge_bundle_ids.length > 0 && (
              <span>{persona.knowledge_bundle_ids.length === 1 ? '1 base' : `${persona.knowledge_bundle_ids.length} bases`}</span>
            )}
            {persona.starter_questions.length > 0 && <span>{persona.starter_questions.length} quebra-gelo(s)</span>}
            <span>editada {relativeTime(persona.updated_at)}</span>
            {persona.last_used_at && <span>usada {relativeTime(persona.last_used_at)}</span>}
          </div>
        </div>
      </div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
        {isSystem ? (
          <button className="icon-btn" title="Visualizar (somente leitura)" aria-label={`Visualizar ${persona.name}`} onClick={onView}>
            <Eye size={15} />
          </button>
        ) : (
          <button className="icon-btn" title="Editar" aria-label={`Editar ${persona.name}`} onClick={onEdit}>
            <Pencil size={15} />
          </button>
        )}
        <button className="icon-btn" title="Duplicar" aria-label={`Duplicar ${persona.name}`} onClick={onDuplicate}>
          <Copy size={15} />
        </button>
        <button className="icon-btn" title="Exportar JSON" aria-label={`Exportar ${persona.name}`} onClick={onExport}>
          <Download size={15} />
        </button>
        {!isSystem && (
          <button className="icon-btn danger" title="Excluir" aria-label={`Excluir ${persona.name}`} onClick={onDelete}>
            <Trash2 size={15} />
          </button>
        )}
        <button className="btn" onClick={onChat} title="Iniciar conversa desta persona em um projeto">
          <MessageSquarePlus size={14} /> Conversar em projeto
        </button>
      </div>
    </div>
  );
}

function ProjectChatModal({
  persona,
  projects,
  onClose,
  onStart,
}: {
  persona: Persona;
  projects: Project[];
  onClose: () => void;
  onStart: (projectId: string) => Promise<void>;
}): JSX.Element {
  useEscapeToClose(onClose);
  const [projectId, setProjectId] = useState(projects[0]?.project_id ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async (): Promise<void> => {
    if (!projectId || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onStart(projectId);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal compact" role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Conversar em projeto</h3>
          <p>Escolha o projeto para iniciar uma conversa com {persona.icon} {persona.name}.</p>
        </div>
        <div className="modal-body">
          {projects.length === 0 ? (
            <div className="card" style={{ fontSize: 12 }}>Crie um projeto antes de iniciar esta conversa.</div>
          ) : (
            <div className="form-field">
              <label>Projeto</label>
              <select value={projectId} onChange={(e) => setProjectId(e.target.value)}>
                {projects.map((project) => (
                  <option key={project.project_id} value={project.project_id}>{project.name}</option>
                ))}
              </select>
            </div>
          )}
          {error && <div className="card" style={{ fontSize: 12, color: 'var(--danger)' }}>{error}</div>}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>Cancelar</button>
          <button className="btn" disabled={!projectId || busy} onClick={() => void start()}>
            <MessageSquarePlus size={14} /> {busy ? 'Abrindo…' : 'Iniciar conversa'}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── Editor ───────────────────────────────────────────────────────────────── */

/** Emojis sugeridos para personas (domínio pericial/institucional primeiro). */
const ICON_CHOICES = [
  '🤖', '🗂️', '📝', '🔍', '🕵️', '⚖️', '🛡️', '📊',
  '🧾', '📄', '📁', '✉️', '🌐', '🧠', '🔬', '🧮',
  '🗺️', '💬', '🚨', '🔐', '🏛️', '🧰', '🧪', '📚',
];

/** Avatar clicável que abre uma paleta de emojis (com campo livre para outros). */
function IconPicker({ icon, color, onPick }: { icon: string; color: string; onPick: (icon: string) => void }): JSX.Element {
  const [open, setOpen] = useState(false);
  const [custom, setCustom] = useState('');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const pick = (value: string): void => {
    onPick(value);
    setCustom('');
    setOpen(false);
  };

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        title="Escolher ícone"
        aria-label="Escolher ícone"
        style={{
          width: 38,
          height: 38,
          borderRadius: 'var(--r-sm)',
          border: `1px solid color-mix(in srgb, ${personaColorVar(color)} 45%, transparent)`,
          background: `color-mix(in srgb, ${personaColorVar(color)} 14%, transparent)`,
          fontSize: 20,
          cursor: 'pointer',
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: 0,
        }}
      >
        {icon || '🤖'}
      </button>
      {open && (
        <div className="popover" style={{ width: 292, padding: 10 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(8, 1fr)', gap: 2 }}>
            {ICON_CHOICES.map((e) => (
              <button
                key={e}
                type="button"
                onClick={() => pick(e)}
                aria-label={`Ícone ${e}`}
                style={{
                  fontSize: 18,
                  padding: '5px 0',
                  border: 'none',
                  borderRadius: 6,
                  cursor: 'pointer',
                  background: e === icon ? 'color-mix(in srgb, var(--green) 18%, transparent)' : 'transparent',
                }}
              >
                {e}
              </button>
            ))}
          </div>
          <div style={{ display: 'flex', gap: 6, marginTop: 10, alignItems: 'center' }}>
            <input
              type="text"
              value={custom}
              onChange={(e) => setCustom(e.target.value)}
              maxLength={4}
              placeholder="Outro emoji…"
              style={{ flex: 1, minWidth: 0, height: 30, padding: '0 8px', fontSize: 14 }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && custom.trim()) pick(custom.trim());
              }}
            />
            <button type="button" className="btn ghost" disabled={!custom.trim()} onClick={() => pick(custom.trim())} style={{ height: 30, padding: '0 10px' }}>
              Usar
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function PersonaEditorModal({
  draft,
  readOnly = false,
  onClose,
}: {
  draft: SavePersonaInput;
  readOnly?: boolean;
  onClose: () => void;
}): JSX.Element {
  useEscapeToClose(onClose);
  const { savePersona, models, skills, tools, projects } = useApp();
  const [name, setName] = useState(draft.name);
  const [description, setDescription] = useState(draft.description ?? '');
  const [icon, setIcon] = useState(draft.icon ?? '🤖');
  const [color, setColor] = useState(draft.color ?? 'violet');
  const [ceiling, setCeiling] = useState<SecrecyProfile>(draft.secrecy_ceiling ?? 'mixed_controlled');
  const [systemPrompt, setSystemPrompt] = useState(draft.system_prompt);
  const [startersText, setStartersText] = useState((draft.starter_questions ?? []).join('\n'));
  const [defaultModel, setDefaultModel] = useState(draft.default_model ?? '');
  const [skillIds, setSkillIds] = useState<string[]>(draft.enabled_skill_ids ?? []);
  const [toolIds, setToolIds] = useState<string[]>(draft.enabled_tool_ids ?? []);
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>(draft.knowledge_bundle_ids ?? []);
  const [knowledgeGroups, setKnowledgeGroups] = useState<KnowledgeGroup[] | null>(null);
  const [knowledgeLoadError, setKnowledgeLoadError] = useState(false);
  const [busy, setBusy] = useState(false);

  const callableTools = useMemo(() => tools.filter((tool) => !!tool.manifest.execution), [tools]);

  useEffect(() => {
    let cancelled = false;
    setKnowledgeGroups(null);
    void Promise.all(
      projects.map(async (project) => {
        try {
          return { project, bundles: await getClient().listKnowledgeBundles(project.project_id), failed: false };
        } catch {
          return { project, bundles: [], failed: true };
        }
      }),
    ).then((groups) => {
      if (cancelled) return;
      setKnowledgeGroups(groups.filter((group) => group.bundles.length > 0));
      setKnowledgeLoadError(groups.some((group) => group.failed));
    });
    return () => {
      cancelled = true;
    };
  }, [projects]);

  // Modelos elegíveis como padrão: apenas os endpoints dentro do teto de sigilo escolhido.
  // F16: por endpoint, porque a custódia de um provedor OpenAI-compat é declarada nele.
  const eligibleModels = useMemo(
    () => models.filter((m) => isEndpointAllowed(m, [ceiling])),
    [models, ceiling],
  );
  const defaultModelBlocked = !!defaultModel && !eligibleModels.some((m) => m.model_id === defaultModel);

  // Contagem aproximada de tokens (~4 caracteres/token) — orientação, não medida exata.
  const approxTokens = Math.round(systemPrompt.length / 4);

  const save = async (): Promise<void> => {
    if (!name.trim() || !systemPrompt.trim()) {
      window.alert('Nome e instruções são obrigatórios.');
      return;
    }
    const chosen: ModelEndpoint | undefined = eligibleModels.find((m) => m.model_id === defaultModel);
    setBusy(true);
    try {
      await savePersona({
        ...draft,
        name: name.trim(),
        description: description.trim(),
        icon: icon.trim() || '🤖',
        color,
        secrecy_ceiling: ceiling,
        system_prompt: systemPrompt,
        starter_questions: startersText
          .split('\n')
          .map((q) => q.trim())
          .filter(Boolean),
        default_model: chosen?.model_id ?? null,
        default_provider: chosen?.provider ?? null,
        enabled_skill_ids: skillIds,
        enabled_tool_ids: toolIds,
        knowledge_bundle_ids: knowledgeIds,
      });
      onClose();
    } catch (err) {
      window.alert(`Falha ao salvar: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const toggleSkill = (id: string): void => {
    setSkillIds((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  };

  const toggleTool = (id: string): void => {
    setToolIds((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  };

  const toggleKnowledge = (id: string): void => {
    setKnowledgeIds((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(860px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{readOnly ? 'Ver assistente do sistema' : draft.persona_id ? 'Editar persona' : 'Nova persona'}</h3>
          <p>
            {readOnly
              ? 'Assistente embutido do PLEIADES: somente leitura. Para uma versão sua, feche e use "Duplicar".'
              : 'As instruções valem nos dois caminhos (chat direto e agêntico via Pi). Cada resposta registra o hash da versão usada — editar aqui não altera conversas passadas.'}
          </p>
        </div>
        <div className="modal-body">
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end' }}>
            <div className="form-field" style={{ flexShrink: 0 }}>
              <label>Ícone</label>
              {readOnly ? <PersonaAvatar icon={icon} color={color} /> : <IconPicker icon={icon} color={color} onPick={setIcon} />}
            </div>
            <div className="form-field" style={{ flex: 1, minWidth: 0 }}>
              <label>Nome</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={readOnly}
                placeholder="Classificador DCI…"
                style={{ width: '100%', minWidth: 0, boxSizing: 'border-box' }}
              />
            </div>
            <div className="form-field" style={{ flexShrink: 0 }}>
              <label>Cor</label>
              <div style={{ display: 'flex', gap: 7, alignItems: 'center', height: 38 }}>
                {PERSONA_COLORS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    title={COLOR_LABEL[c]}
                    aria-label={`Cor ${COLOR_LABEL[c]}`}
                    onClick={() => setColor(c)}
                    disabled={readOnly}
                    style={{
                      width: 22,
                      height: 22,
                      borderRadius: '50%',
                      cursor: 'pointer',
                      background: personaColorVar(c),
                      border: '2px solid var(--raise)',
                      outline: color === c ? `2px solid ${personaColorVar(c)}` : '1px solid var(--line)',
                      outlineOffset: 1,
                      padding: 0,
                    }}
                  />
                ))}
              </div>
            </div>
          </div>
          <div className="form-field">
            <label>Descrição</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              disabled={readOnly}
              placeholder="Uma linha explicando o que esta persona faz"
            />
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, alignItems: 'start' }}>
            <div className="form-field">
              <label>Teto de sigilo</label>
              <select value={ceiling} onChange={(e) => setCeiling(e.target.value as SecrecyProfile)} disabled={readOnly}>
                {(Object.keys(SECRECY_LABEL) as SecrecyProfile[]).map((p) => (
                  <option key={p} value={p}>
                    {SECRECY_LABEL[p]}
                  </option>
                ))}
              </select>
              <span style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>{SECRECY_HELP[ceiling]}</span>
            </div>
            <div className="form-field">
              <label>Modelo padrão (opcional)</label>
              <select value={defaultModelBlocked ? '' : defaultModel} onChange={(e) => setDefaultModel(e.target.value)} disabled={readOnly}>
                <option value="">(usa o padrão do contexto)</option>
                {eligibleModels.map((m) => (
                  <option key={m.model_id} value={m.model_id}>
                    {m.display_name}
                  </option>
                ))}
              </select>
              {defaultModelBlocked && (
                <span style={{ fontSize: 11, color: 'var(--amber-ink)', marginTop: 4 }}>
                  ⚠ O modelo padrão anterior ficou acima do teto de sigilo e foi desmarcado.
                </span>
              )}
            </div>
          </div>

          <div className="form-field">
            <label>
              Instruções de sistema (markdown)
              <span style={{ float: 'right', fontWeight: 400, color: 'var(--faint)' }}>~{approxTokens} tokens</span>
            </label>
            <textarea
              rows={9}
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              disabled={readOnly}
              placeholder={'Você é um classificador de documentos… Para cada texto recebido:\n1. …'}
              style={{ fontFamily: 'var(--mono, monospace)', fontSize: 12.5 }}
            />
          </div>

          <div className="form-field">
            <label>Perguntas quebra-gelo (uma por linha)</label>
            <textarea
              rows={3}
              value={startersText}
              onChange={(e) => setStartersText(e.target.value)}
              disabled={readOnly}
              placeholder={'Classifique a mensagem que vou colar a seguir\nQuais categorias você usa?'}
            />
          </div>

          {skills.length > 0 && (
            <div className="form-field">
              <label>Skills habilitadas com esta persona</label>
              <div className="stack" style={{ gap: 6 }}>
                {skills.map((s) => (
                  <label
                    key={s.skill_package_id}
                    title={s.description || undefined}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '16px 190px 1fr',
                      gap: 8,
                      alignItems: 'center',
                      fontSize: 13,
                      minWidth: 0,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={skillIds.includes(s.skill_package_id)}
                      onChange={() => toggleSkill(s.skill_package_id)}
                      disabled={readOnly}
                    />
                    <span
                      className="mono"
                      style={{ fontSize: 12, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}
                    >
                      {s.name}
                    </span>
                    <span
                      style={{
                        fontSize: 11,
                        color: 'var(--muted)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        minWidth: 0,
                      }}
                    >
                      {s.description ?? ''}
                    </span>
                  </label>
                ))}
              </div>
              <span style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>
                No turno agêntico, com persona ativa valem apenas as skills marcadas aqui.
              </span>
            </div>
          )}

          {callableTools.length > 0 && (
            <div className="form-field">
              <label>Ferramentas habilitadas com esta persona</label>
              <div className="stack" style={{ gap: 6 }}>
                {callableTools.map((tool) => {
                  const checked = toolIds.includes(tool.tool_package_id);
                  return (
                    <label
                      key={tool.tool_package_id}
                      title={tool.description || undefined}
                      style={{
                        display: 'grid',
                        gridTemplateColumns: '16px 190px 1fr',
                        gap: 8,
                        alignItems: 'center',
                        fontSize: 13,
                        minWidth: 0,
                        opacity: tool.enabled ? 1 : 0.58,
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleTool(tool.tool_package_id)}
                        disabled={readOnly || (!tool.enabled && !checked)}
                      />
                      <span className="mono" style={{ fontSize: 12, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {tool.title}
                      </span>
                      <span style={{ fontSize: 11, color: 'var(--muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>
                        {tool.enabled ? tool.description : 'Desabilitada globalmente'}
                      </span>
                    </label>
                  );
                })}
              </div>
              <span style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>
                A ferramenta só entra no turno se continuar instalada, habilitada e configurada. Permissões de rede e escrita continuam sujeitas aos gates do harness.
              </span>
            </div>
          )}

          <div className="form-field">
            <label>Bases de conhecimento OKF</label>
            {knowledgeGroups === null ? (
              <span style={{ fontSize: 12, color: 'var(--muted)' }}>Carregando bases registradas…</span>
            ) : knowledgeGroups.length === 0 ? (
              <span style={{ fontSize: 12, color: 'var(--muted)' }}>
                Nenhuma base registrada nos projetos. Registre uma wiki nas configurações de um projeto.
              </span>
            ) : (
              <div className="stack" style={{ gap: 10 }}>
                {knowledgeGroups.map(({ project, bundles }) => (
                  <div key={project.project_id} className="card" style={{ padding: 10 }}>
                    <div style={{ fontSize: 11, fontWeight: 700, marginBottom: 6 }}>{project.name}</div>
                    <div className="stack" style={{ gap: 6 }}>
                      {bundles.map((bundle) => (
                        <label
                          key={bundle.bundle_id}
                          title={bundle.root_relative_path || 'Raiz do projeto'}
                          style={{
                            display: 'grid',
                            gridTemplateColumns: '16px 190px 1fr',
                            gap: 8,
                            alignItems: 'center',
                            fontSize: 13,
                            minWidth: 0,
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={knowledgeIds.includes(bundle.bundle_id)}
                            onChange={() => toggleKnowledge(bundle.bundle_id)}
                            disabled={readOnly}
                          />
                          <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{bundle.name}</span>
                          <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>
                            {bundle.root_relative_path || '(raiz do projeto)'}
                          </span>
                        </label>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {knowledgeLoadError && (
              <span style={{ fontSize: 11, color: 'var(--amber-ink)', marginTop: 4 }}>
                Algumas bases não puderam ser carregadas.
              </span>
            )}
            <span style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>
              Sem seleção, a persona herda as wikis padrão do projeto. Com seleção, usa somente as bases marcadas que pertencem ao projeto da conversa.
            </span>
          </div>
        </div>
        <div className="modal-foot">
          {readOnly ? (
            <button className="btn" onClick={onClose}>
              Fechar
            </button>
          ) : (
            <>
              <button className="btn ghost" onClick={onClose}>
                Cancelar
              </button>
              <button className="btn" onClick={() => void save()} disabled={busy}>
                <Bot size={14} /> Salvar persona
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

interface KnowledgeGroup {
  project: Project;
  bundles: KnowledgeBundle[];
}
