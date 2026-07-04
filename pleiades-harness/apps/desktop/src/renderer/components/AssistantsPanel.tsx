/**
 * AssistantsPanel — galeria e editor de personas (F1, RF-016/RF-017).
 *
 * Persona = assistente restrito: instruções de sistema + teto de sigilo + skills +
 * quebra-gelos (spec docs/feature-f1-personas.md). "Conversar" cria conversa avulsa já
 * com a persona; em conversas de projeto a persona é escolhida no cabeçalho da thread.
 * Ordenação alfabética + busca (decisão §11.3); export/import JSON chega na fase 4.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Bot, Copy, MessageSquarePlus, Pencil, Plus, Trash2 } from 'lucide-react';
import {
  PERSONA_COLORS,
  effectiveAllowedPaths,
  type ModelEndpoint,
  type Persona,
  type SavePersonaInput,
  type SecrecyProfile,
} from '@pleiades/contracts';
import { useApp } from '../store';
import { SECRECY_LABEL, personaColorVar, relativeTime } from '../util';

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
  institutional_internal: 'Modelos locais e rotas institucionais (PLEIADES Server / OpenShift AI).',
  pi_subscriptions_allowed: 'Inclui provedores externos autenticados do Pi.',
  mixed_controlled: 'Todas as rotas, com confirmação antes de conteúdo sair da máquina.',
};

export function AssistantsPanel(): JSX.Element {
  const { personas, deletePersona, startPersonaChat } = useApp();
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<SavePersonaInput | null>(null);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return personas;
    return personas.filter(
      (p) => p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q),
    );
  }, [personas, search]);

  const remove = async (persona: Persona): Promise<void> => {
    if (!window.confirm(`Excluir a persona "${persona.name}"? Conversas antigas mantêm o registro (hash) da versão usada.`)) return;
    try {
      await deletePersona(persona.persona_id);
    } catch (err) {
      window.alert(`Falha ao excluir: ${(err as Error).message}`);
    }
  };

  return (
    <div className="panel-view">
      <div className="pv-inner">
        <div className="row-between">
          <div className="pv-head">
            <span className="eyebrow">PLEIADES Harness</span>
            <h2>Assistentes</h2>
            <p>
              Personas são assistentes restritos: instruções próprias, teto de sigilo e skills
              habilitadas — dentro do perímetro institucional, com trilha de auditoria.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexShrink: 0 }}>
            <button className="btn" onClick={() => setEditing({ name: '', system_prompt: '' })}>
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

        <div className="stack">
          {filtered.map((p) => (
            <PersonaCard
              key={p.persona_id}
              persona={p}
              onChat={() => void startPersonaChat(p.persona_id)}
              onEdit={() => setEditing({ ...p })}
              onDuplicate={() => setEditing({ ...p, persona_id: undefined, name: `${p.name} (cópia)` })}
              onDelete={() => void remove(p)}
            />
          ))}
          {filtered.length === 0 && (
            <div className="card" style={{ textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
              {personas.length === 0 ? (
                <>
                  Nenhuma persona ainda. Crie com <b>Nova persona</b>: dê instruções, um teto de
                  sigilo e (opcional) skills — e converse com um assistente sob medida.
                </>
              ) : (
                'Nenhuma persona corresponde à busca.'
              )}
            </div>
          )}
        </div>
      </div>

      {editing && <PersonaEditorModal draft={editing} onClose={() => setEditing(null)} />}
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
  onDuplicate,
  onDelete,
}: {
  persona: Persona;
  onChat: () => void;
  onEdit: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
}): JSX.Element {
  return (
    <div className="card raise row-between">
      <div style={{ display: 'flex', gap: 12, minWidth: 0, alignItems: 'flex-start' }}>
        <PersonaAvatar icon={persona.icon} color={persona.color} />
        <div style={{ minWidth: 0 }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
            <b style={{ fontSize: 14 }}>{persona.name}</b>
            <SecrecyBadge profile={persona.secrecy_ceiling} />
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
            {persona.starter_questions.length > 0 && <span>{persona.starter_questions.length} quebra-gelo(s)</span>}
            <span>editada {relativeTime(persona.updated_at)}</span>
            {persona.last_used_at && <span>usada {relativeTime(persona.last_used_at)}</span>}
          </div>
        </div>
      </div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
        <button className="icon-btn" title="Editar" aria-label={`Editar ${persona.name}`} onClick={onEdit}>
          <Pencil size={15} />
        </button>
        <button className="icon-btn" title="Duplicar" aria-label={`Duplicar ${persona.name}`} onClick={onDuplicate}>
          <Copy size={15} />
        </button>
        <button className="icon-btn danger" title="Excluir" aria-label={`Excluir ${persona.name}`} onClick={onDelete}>
          <Trash2 size={15} />
        </button>
        <button className="btn" onClick={onChat} title="Iniciar conversa avulsa com esta persona">
          <MessageSquarePlus size={14} /> Conversar
        </button>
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

function PersonaEditorModal({ draft, onClose }: { draft: SavePersonaInput; onClose: () => void }): JSX.Element {
  const { savePersona, models, skills } = useApp();
  const [name, setName] = useState(draft.name);
  const [description, setDescription] = useState(draft.description ?? '');
  const [icon, setIcon] = useState(draft.icon ?? '🤖');
  const [color, setColor] = useState(draft.color ?? 'violet');
  const [ceiling, setCeiling] = useState<SecrecyProfile>(draft.secrecy_ceiling ?? 'mixed_controlled');
  const [systemPrompt, setSystemPrompt] = useState(draft.system_prompt);
  const [startersText, setStartersText] = useState((draft.starter_questions ?? []).join('\n'));
  const [defaultModel, setDefaultModel] = useState(draft.default_model ?? '');
  const [skillIds, setSkillIds] = useState<string[]>(draft.enabled_skill_ids ?? []);
  const [busy, setBusy] = useState(false);

  // Modelos elegíveis como padrão: apenas rotas dentro do teto de sigilo escolhido.
  const allowedPaths = useMemo(() => new Set(effectiveAllowedPaths([ceiling])), [ceiling]);
  const eligibleModels = useMemo(
    () => models.filter((m) => allowedPaths.has(m.inference_path)),
    [models, allowedPaths],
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

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" style={{ width: 'min(860px, 100%)' }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{draft.persona_id ? 'Editar persona' : 'Nova persona'}</h3>
          <p>
            As instruções valem nos dois caminhos (chat direto e agêntico via Pi). Cada resposta
            registra o hash da versão usada — editar aqui não altera conversas passadas.
          </p>
        </div>
        <div className="modal-body">
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end' }}>
            <div className="form-field" style={{ flexShrink: 0 }}>
              <label>Ícone</label>
              <IconPicker icon={icon} color={color} onPick={setIcon} />
            </div>
            <div className="form-field" style={{ flex: 1, minWidth: 0 }}>
              <label>Nome</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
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
              placeholder="Uma linha explicando o que esta persona faz"
            />
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, alignItems: 'start' }}>
            <div className="form-field">
              <label>Teto de sigilo</label>
              <select value={ceiling} onChange={(e) => setCeiling(e.target.value as SecrecyProfile)}>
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
              <select value={defaultModelBlocked ? '' : defaultModel} onChange={(e) => setDefaultModel(e.target.value)}>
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
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose}>
            Cancelar
          </button>
          <button className="btn" onClick={() => void save()} disabled={busy}>
            <Bot size={14} /> Salvar persona
          </button>
        </div>
      </div>
    </div>
  );
}
