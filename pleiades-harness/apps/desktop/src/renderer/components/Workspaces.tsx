import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Archive,
  ArchiveRestore,
  Check,
  ChevronDown,
  Copy,
  Layers,
  Pencil,
  Plus,
  Search,
  Settings2,
  Trash2,
} from 'lucide-react';
import type { CreateWorkspaceInput, Workspace, WorkspaceDeletionCheck } from '@pleiades/contracts';
import { useApp } from '../store';
import { WORKSPACE_COLORS, workspaceColorVar } from '../util';
import { useEscapeToClose } from './common';
import { KnowledgeSection } from './KnowledgeSection';

/**
 * F19 §9 — a interface de Workspaces.
 *
 * Três superfícies, e a divisão entre elas é deliberada: o **seletor** da Sidebar cobre o que
 * o usuário faz todo dia (ver onde está, trocar, criar); a **aba de gestão** cobre o que ele
 * faz raramente (renomear, arquivar, excluir); o **"Copiar para…"** dos cards de skill e
 * ferramenta cobre o §7.5, e mora lá porque é ação sobre a capacidade, não sobre o ambiente.
 *
 * Nada aqui filtra dado por Workspace: o isolamento é do store (§6.1). Esta camada só troca
 * o ambiente ativo e zera o que ficou na tela.
 */

const COLOR_LABEL: Record<(typeof WORKSPACE_COLORS)[number], string> = {
  slate: 'Neutro',
  violet: 'Violeta',
  blue: 'Azul',
  green: 'Verde',
  amber: 'Âmbar',
  terracotta: 'Terracota',
  red: 'Vermelho',
};

/** Emojis sugeridos — ambientes de trabalho, não pessoas (as personas têm a sua paleta). */
const ICON_CHOICES = [
  '🗂', '🕵️', '⚖️', '🛡️', '🔬', '🏛️', '📊', '📚',
  '🧰', '🚨', '🔐', '🧾', '🌐', '🧪', '🗺️', '🎓',
];

/** Busca no seletor só a partir daqui — abaixo disso o campo é ruído (§9.1). */
const SEARCH_THRESHOLD = 8;

/** Espelha o atalho registrado no `store.tsx`; só a grafia muda por plataforma. */
const SWITCH_HINT = navigator.platform.toLowerCase().includes('mac') ? '⌘⇧E' : 'Ctrl+Shift+E';

/** Marca visual do ambiente: ícone sobre a cor escolhida. Mesmo desenho do avatar de persona. */
export function WorkspaceMark({
  workspace,
  size = 26,
}: {
  workspace: Pick<Workspace, 'icon' | 'color'>;
  size?: number;
}): JSX.Element {
  const hue = workspaceColorVar(workspace.color);
  return (
    <span
      aria-hidden
      style={{
        width: size,
        height: size,
        borderRadius: size >= 30 ? 9 : 7,
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontSize: size * 0.55,
        lineHeight: 1,
        background: `color-mix(in srgb, ${hue} 16%, transparent)`,
        border: `1px solid color-mix(in srgb, ${hue} 45%, transparent)`,
        flexShrink: 0,
      }}
    >
      {workspace.icon || '🗂'}
    </span>
  );
}

/* ── Seletor da Sidebar (§9.1) ───────────────────────────────────────────── */

/**
 * Fica acima da lista de projetos, dentro da Sidebar — não no Rail, que é só iconográfico:
 * um ambiente identificado apenas por ícone é indistinguível de outro, e errar o ambiente
 * ativo significa trabalhar no caso errado.
 *
 * Permanece visível com um único Workspace: é o que ensina que o conceito existe.
 */
export function WorkspaceSwitcher(): JSX.Element | null {
  const {
    workspaces,
    activeWorkspace,
    switchingWorkspace,
    switchWorkspace,
    generatingSessions,
    openSkillsTab,
    workspacePickerOpen: open,
    setWorkspacePickerOpen: setOpen,
  } = useApp();
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  /** Troca pedida enquanto havia turno em andamento, aguardando confirmação (§9.3). */
  const [confirming, setConfirming] = useState<Workspace | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open, setOpen]);

  useEffect(() => {
    if (!open) return undefined;
    setQuery('');
    const id = requestAnimationFrame(() => searchRef.current?.focus());
    return () => cancelAnimationFrame(id);
  }, [open]);

  // O aberto/fechado é do store (o atalho global precisa dele), então sair da conversa
  // desmonta o seletor sem fechá-lo. Sem isto ele reapareceria aberto na volta.
  useEffect(() => () => setOpen(false), [setOpen]);

  // O campo de busca só existe a partir de 8 workspaces, e é ele que trata Esc no seletor de
  // modelos. Aqui o Esc precisa valer sempre — inclusive quando o atalho abriu o popover e o
  // usuário não tem para onde clicar fora sem escolher algo.
  useEscapeToClose(() => setOpen(false), open);

  const selectable = useMemo(() => workspaces.filter((w) => !w.archived), [workspaces]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return selectable;
    return selectable.filter((w) => `${w.name} ${w.description}`.toLowerCase().includes(q));
  }, [selectable, query]);

  if (!activeWorkspace) return null;

  const pick = (ws: Workspace): void => {
    setOpen(false);
    if (ws.workspace_id === activeWorkspace.workspace_id) return;
    // Tecnicamente não há vazamento (o subprocesso é por sessão), mas a resposta apareceria
    // num ambiente que o usuário não está mais vendo. É problema de orientação, e ele decide.
    if (generatingSessions.size > 0) {
      setConfirming(ws);
      return;
    }
    void switchWorkspace(ws.workspace_id);
  };

  return (
    <div className="ws-switcher" ref={ref}>
      <button
        className="ws-trigger"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={switchingWorkspace}
        title={
          `Workspace ativo: ${activeWorkspace.name}` +
          (activeWorkspace.description ? ` — ${activeWorkspace.description}` : '') +
          `\nTrocar: ${SWITCH_HINT}`
        }
        onClick={() => setOpen(!open)}
      >
        <WorkspaceMark workspace={activeWorkspace} size={22} />
        <span className="ws-name">{switchingWorkspace ? 'Trocando…' : activeWorkspace.name}</span>
        <ChevronDown size={14} color="var(--muted)" />
      </button>

      {open && (
        <div className="popover ws-popover" role="menu">
          {selectable.length >= SEARCH_THRESHOLD && (
            <div className="pop-search">
              <Search size={14} color="var(--muted)" />
              <input
                ref={searchRef}
                type="text"
                placeholder="Buscar workspace…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') {
                    e.stopPropagation();
                    if (query) setQuery('');
                    else setOpen(false);
                  }
                }}
              />
            </div>
          )}
          {filtered.map((ws) => (
            <button
              key={ws.workspace_id}
              className="model-opt"
              role="menuitemradio"
              aria-checked={ws.workspace_id === activeWorkspace.workspace_id}
              data-active={ws.workspace_id === activeWorkspace.workspace_id}
              onClick={() => pick(ws)}
            >
              <WorkspaceMark workspace={ws} size={22} />
              <span className="mo-name">
                <b>{ws.name}</b>
                {ws.description && <span className="mo-sub">{ws.description}</span>}
              </span>
              {ws.workspace_id === activeWorkspace.workspace_id ? <Check size={15} color="var(--accent)" /> : <span />}
            </button>
          ))}
          {filtered.length === 0 && <div className="pop-empty">Nenhum workspace encontrado para “{query}”.</div>}

          <button
            className="model-opt"
            onClick={() => {
              setOpen(false);
              setCreating(true);
            }}
          >
            <Plus size={15} color="var(--muted)" />
            <span className="mo-name">
              <b>Novo workspace…</b>
            </span>
            <span />
          </button>
          <button
            className="model-opt"
            onClick={() => {
              setOpen(false);
              openSkillsTab('workspaces');
            }}
          >
            <Settings2 size={15} color="var(--muted)" />
            <span className="mo-name">
              <b>Gerenciar workspaces…</b>
            </span>
            <span />
          </button>
        </div>
      )}

      {creating && <NewWorkspaceModal onClose={() => setCreating(false)} />}

      {confirming && (
        <ConfirmSwitchDialog
          target={confirming}
          running={generatingSessions.size}
          onCancel={() => setConfirming(null)}
          onConfirm={() => {
            const id = confirming.workspace_id;
            setConfirming(null);
            void switchWorkspace(id);
          }}
        />
      )}
    </div>
  );
}

/** §9.3 — trocar com turno em andamento é permitido, mas nunca sem o usuário saber. */
function ConfirmSwitchDialog({
  target,
  running,
  onCancel,
  onConfirm,
}: {
  target: Workspace;
  running: number;
  onCancel: () => void;
  onConfirm: () => void;
}): JSX.Element {
  useEscapeToClose(onCancel);
  return (
    <div className="scrim" onMouseDown={onCancel}>
      <div
        className="modal compact"
        role="dialog"
        aria-modal="true"
        aria-labelledby="ws-switch-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <h3 id="ws-switch-title">Trocar para "{target.name}"?</h3>
          <p>
            {running === 1
              ? 'Há uma conversa gerando resposta agora.'
              : `Há ${running} conversas gerando resposta agora.`}{' '}
            A geração continua e a resposta é gravada normalmente, mas ela ficará no workspace
            atual — você não a verá até voltar para cá.
          </p>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onCancel}>
            Cancelar
          </button>
          <button className="btn primary" onClick={onConfirm}>
            Trocar mesmo assim
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── Criação (§9.4) ──────────────────────────────────────────────────────── */

/** Espelha o `NewProjectModal`: mesma anatomia de modal, mesmos controles de escolha. */
export function NewWorkspaceModal({ onClose }: { onClose: () => void }): JSX.Element {
  const { workspaces, activeWorkspace, createWorkspace, switchWorkspace, showToast } = useApp();
  useEscapeToClose(onClose);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [icon, setIcon] = useState('🗂');
  const [color, setColor] = useState<string>('slate');
  const [startFrom, setStartFrom] = useState<CreateWorkspaceInput['start_from']>('minimal');
  const [sourceId, setSourceId] = useState<string>(activeWorkspace?.workspace_id ?? '');
  const [activateAfter, setActivateAfter] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sources = workspaces.filter((w) => !w.archived);

  const submit = async (): Promise<void> => {
    if (!name.trim()) {
      setError('Informe um nome para o workspace.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const ws = await createWorkspace({
        name: name.trim(),
        description: description.trim(),
        icon,
        color,
        start_from: startFrom,
        ...(startFrom === 'duplicate' ? { source_workspace_id: sourceId } : {}),
      });
      onClose();
      if (activateAfter) await switchWorkspace(ws.workspace_id);
      else showToast(`Workspace "${ws.name}" criado ✓`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>Novo workspace</h3>
          <p>
            Um ambiente de trabalho separado: projetos, conversas, assistentes, prompts e —
            fisicamente, em disco — as skills e ferramentas instaladas. Nada de um workspace
            aparece no outro.
          </p>
        </div>
        <div className="modal-body">
          <div className="form-field">
            <label>Nome</label>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <IconPicker icon={icon} color={color} onPick={setIcon} />
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Investigação Cibernética"
                style={{ flex: 1, minWidth: 0 }}
                autoFocus
              />
            </div>
          </div>

          <div className="form-field">
            <label>Descrição (opcional)</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Crimes cibernéticos — perícia e análise de artefatos"
            />
          </div>

          <div className="form-field">
            <label>Cor</label>
            <ColorPicker color={color} onPick={setColor} />
          </div>

          <div className="form-field">
            <label>Ponto de partida</label>
            <div className="choice-grid">
              <button
                type="button"
                className="choice"
                data-on={startFrom === 'minimal'}
                onClick={() => setStartFrom('minimal')}
              >
                <span className="radio" />
                <span className="c-body">
                  <b>Mínimo</b>
                  <p>Assistentes de sistema e os padrões da instalação. Nada mais.</p>
                </span>
              </button>
              <button
                type="button"
                className="choice"
                data-on={startFrom === 'duplicate'}
                onClick={() => setStartFrom('duplicate')}
                disabled={sources.length === 0}
              >
                <span className="radio" />
                <span className="c-body">
                  <b>Duplicar um existente</b>
                  <p>
                    Copia assistentes, prompts, skills e ferramentas de outro workspace — não
                    copia projetos nem conversas. As cópias ganham identidade própria: editar
                    aqui não muda lá.
                  </p>
                </span>
              </button>
            </div>
          </div>

          {startFrom === 'duplicate' && (
            <div className="form-field">
              <label>Copiar de</label>
              <select value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
                {sources.map((w) => (
                  <option key={w.workspace_id} value={w.workspace_id}>
                    {w.icon} {w.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="set-row" style={{ borderBottom: 0, paddingBottom: 0 }}>
            <div className="sr-info">
              <b>Ativar depois de criar</b>
              <p>Troca para o workspace novo assim que ele existir.</p>
            </div>
            <span
              className="toggle"
              data-on={activateAfter}
              onClick={() => setActivateAfter((v) => !v)}
              role="switch"
              aria-checked={activateAfter}
            />
          </div>

          {error && <div className="install-error">{error}</div>}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
          <button className="btn" onClick={() => void submit()} disabled={busy}>
            {busy ? 'Criando…' : 'Criar workspace'}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Paleta de emojis com campo livre — mesmo padrão do editor de personas. */
function IconPicker({
  icon,
  color,
  onPick,
}: {
  icon: string;
  color: string;
  onPick: (icon: string) => void;
}): JSX.Element {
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
        style={{ padding: 0, border: 0, background: 'transparent', cursor: 'pointer' }}
      >
        <WorkspaceMark workspace={{ icon, color }} size={38} />
      </button>
      {open && (
        <div className="popover" style={{ width: 232, left: 0, padding: 10 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(8, 1fr)', gap: 4 }}>
            {ICON_CHOICES.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => pick(c)}
                title={c}
                style={{
                  border: 0,
                  background: c === icon ? 'color-mix(in srgb, var(--ink) 8%, transparent)' : 'transparent',
                  borderRadius: 'var(--r-xs)',
                  fontSize: 17,
                  padding: 3,
                  cursor: 'pointer',
                }}
              >
                {c}
              </button>
            ))}
          </div>
          <input
            type="text"
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && custom.trim()) {
                e.preventDefault();
                pick(custom.trim());
              }
            }}
            placeholder="Outro emoji + Enter"
            style={{ width: '100%', marginTop: 8, boxSizing: 'border-box' }}
          />
        </div>
      )}
    </div>
  );
}

function ColorPicker({ color, onPick }: { color: string; onPick: (c: string) => void }): JSX.Element {
  return (
    <div style={{ display: 'flex', gap: 7, alignItems: 'center', height: 30 }}>
      {WORKSPACE_COLORS.map((c) => (
        <button
          key={c}
          type="button"
          title={COLOR_LABEL[c]}
          aria-label={`Cor ${COLOR_LABEL[c]}`}
          aria-pressed={color === c}
          onClick={() => onPick(c)}
          style={{
            width: 22,
            height: 22,
            borderRadius: '50%',
            cursor: 'pointer',
            background: workspaceColorVar(c),
            border: color === c ? '2px solid var(--ink)' : '1px solid var(--line)',
            outline: 'none',
          }}
        />
      ))}
    </div>
  );
}

/* ── Aba de gerenciamento (§9.4) ─────────────────────────────────────────── */

export const WORKSPACES_TAB_DESC =
  'Cada workspace é um ambiente isolado: projetos, conversas, assistentes, prompts e as skills e ferramentas instaladas. Trocar de workspace troca tudo isso de uma vez.';

export function WorkspacesTab(): JSX.Element {
  const { workspaces, activeWorkspace, refreshWorkspaces } = useApp();
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<Workspace | null>(null);

  // A tela de gestão é a autoridade sobre a lista: relê do backend ao abrir, em vez de
  // confiar no que o estado acumulou desde o boot (uma importação de pacote, por exemplo,
  // pode ter mexido nos recursos sem passar por aqui).
  useEffect(() => {
    void refreshWorkspaces();
  }, [refreshWorkspaces]);

  const live = workspaces.filter((w) => !w.archived);
  const archived = workspaces.filter((w) => w.archived);

  return (
    <div className="stack">
      <div className="row-between" style={{ alignItems: 'center' }}>
        <span style={{ color: 'var(--faint)', fontSize: 12, maxWidth: '64ch' }}>
          Skills e ferramentas ficam em pastas separadas por workspace — instalar em um não
          instala no outro. Use <b>Copiar para…</b> nas abas Skills e Ferramentas para levar uma
          capacidade a outro ambiente sem reinstalar da origem.
        </span>
        <button className="btn ghost" onClick={() => setCreating(true)} style={{ flexShrink: 0 }}>
          <Plus size={15} /> Novo workspace…
        </button>
      </div>

      {live.map((ws) => (
        <WorkspaceCard
          key={ws.workspace_id}
          ws={ws}
          active={ws.workspace_id === activeWorkspace?.workspace_id}
          onDelete={() => setDeleting(ws)}
        />
      ))}

      {archived.length > 0 && (
        <>
          <h3 className="eyebrow" style={{ margin: '10px 0 0' }}>
            Arquivados ({archived.length})
          </h3>
          {archived.map((ws) => (
            <WorkspaceCard key={ws.workspace_id} ws={ws} active={false} onDelete={() => setDeleting(ws)} />
          ))}
        </>
      )}

      {creating && <NewWorkspaceModal onClose={() => setCreating(false)} />}
      {deleting && <DeleteWorkspaceDialog ws={deleting} onClose={() => setDeleting(null)} />}
    </div>
  );
}

function WorkspaceCard({
  ws,
  active,
  onDelete,
}: {
  ws: Workspace;
  active: boolean;
  onDelete: () => void;
}): JSX.Element {
  const { switchWorkspace, updateWorkspace, setWorkspaceArchived, generatingSessions, showToast } = useApp();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(ws.name);
  const [description, setDescription] = useState(ws.description);
  const [icon, setIcon] = useState(ws.icon);
  const [color, setColor] = useState(ws.color);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (fn: () => Promise<unknown>): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const save = (): void => {
    void run(async () => {
      await updateWorkspace(ws.workspace_id, { name: name.trim() || ws.name, description, icon, color });
      setEditing(false);
    });
  };

  const activate = (): void => {
    if (generatingSessions.size > 0 && !window.confirm('Há conversa gerando resposta. Trocar de workspace mesmo assim?'))
      return;
    void run(() => switchWorkspace(ws.workspace_id));
  };

  const toggleArchived = (): void => {
    void run(async () => {
      await setWorkspaceArchived(ws.workspace_id, !ws.archived);
      showToast(ws.archived ? `"${ws.name}" desarquivado ✓` : `"${ws.name}" arquivado ✓`);
    });
  };

  return (
    <div className="card raise" data-disabled={ws.archived || undefined}>
      <div className="row-between" style={{ alignItems: 'flex-start', gap: 12 }}>
        <div style={{ display: 'flex', gap: 10, minWidth: 0, alignItems: 'flex-start' }}>
          <WorkspaceMark workspace={ws} size={34} />
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
              <b style={{ fontSize: 14 }}>{ws.name}</b>
              <span className="mono" style={{ fontSize: 11, color: 'var(--faint)' }}>
                {ws.slug}
              </span>
              {active && (
                <span className="tag" style={{ color: 'var(--accent-ink)' }}>
                  <Check size={12} /> ativo
                </span>
              )}
              {ws.builtin && (
                <span className="tag" style={{ fontSize: 10 }} title="Workspace reservado: não pode ser arquivado nem excluído">
                  padrão
                </span>
              )}
              {ws.archived && (
                <span className="tag" style={{ fontSize: 10 }}>
                  arquivado
                </span>
              )}
            </div>
            {ws.description && (
              <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{ws.description}</div>
            )}
          </div>
        </div>

        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
          {!active && !ws.archived && (
            <button className="btn ghost" onClick={activate} disabled={busy}>
              Ativar
            </button>
          )}
          <button
            className="icon-btn"
            title="Editar workspace"
            aria-label={`Editar ${ws.name}`}
            onClick={() => setEditing((v) => !v)}
            disabled={busy}
          >
            <Pencil size={15} />
          </button>
          <button
            className="icon-btn"
            title={
              ws.builtin
                ? 'O workspace padrão não pode ser arquivado'
                : active
                  ? 'Troque de workspace antes de arquivar este'
                  : ws.archived
                    ? 'Desarquivar workspace'
                    : 'Arquivar workspace'
            }
            aria-label={ws.archived ? `Desarquivar ${ws.name}` : `Arquivar ${ws.name}`}
            onClick={toggleArchived}
            disabled={busy || ws.builtin || active}
          >
            {ws.archived ? <ArchiveRestore size={15} /> : <Archive size={15} />}
          </button>
          <button
            className="icon-btn danger"
            title={
              ws.builtin
                ? 'O workspace padrão não pode ser excluído'
                : active
                  ? 'Troque de workspace antes de excluir este'
                  : 'Excluir workspace'
            }
            aria-label={`Excluir ${ws.name}`}
            onClick={onDelete}
            disabled={busy || ws.builtin || active}
          >
            <Trash2 size={15} />
          </button>
        </div>
      </div>

      {editing && (
        <div className="stack" style={{ marginTop: 12, gap: 10 }}>
          <div className="form-field">
            <label>Nome</label>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <IconPicker icon={icon} color={color} onPick={setIcon} />
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ flex: 1, minWidth: 0 }}
              />
            </div>
          </div>
          <div className="form-field">
            <label>Descrição</label>
            <input type="text" value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <div className="form-field">
            <label>Cor</label>
            <ColorPicker color={color} onPick={setColor} />
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button
              className="btn ghost"
              onClick={() => {
                setName(ws.name);
                setDescription(ws.description);
                setIcon(ws.icon);
                setColor(ws.color);
                setEditing(false);
              }}
              disabled={busy}
            >
              Cancelar
            </button>
            <button className="btn" onClick={save} disabled={busy}>
              Salvar
            </button>
          </div>
        </div>
      )}

      {/* F19 Fase 2d §9.1 — conhecimento do ambiente, só no card do Workspace ATIVO.
          Bundles são resolvidos pelo ativo (§6 da Fase 1), e oferecer registro num ambiente
          inativo exigiria um caminho de escrita fora dele que a Fase 1 não tem. */}
      {active && (
        <div style={{ marginTop: 14, borderTop: '1px solid var(--line-soft)', paddingTop: 12 }}>
          <div className="ctx-section-title eyebrow" style={{ marginBottom: 8 }}>
            Conhecimento do ambiente
          </div>
          <KnowledgeSection owner={{ kind: 'workspace', workspace: ws }} />
        </div>
      )}

      {error && (
        <div className="install-error" style={{ marginTop: 10 }}>
          {error}
        </div>
      )}
    </div>
  );
}

/**
 * §9.4 — a vistoria antes de destruir, no mesmo molde do preview de pacote e do
 * `inspectProjectMove`: o usuário vê o estrago antes de autorizá-lo, e o que NÃO some
 * aparece com o mesmo peso do que some. "Arquivar em vez disso" fica no próprio diálogo:
 * quem chegou até aqui costuma querer sumir com o ambiente, não destruí-lo.
 */
function DeleteWorkspaceDialog({ ws, onClose }: { ws: Workspace; onClose: () => void }): JSX.Element {
  const { inspectWorkspaceDeletion, deleteWorkspace, setWorkspaceArchived, showToast } = useApp();
  useEscapeToClose(onClose);
  const [check, setCheck] = useState<WorkspaceDeletionCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    inspectWorkspaceDeletion(ws.workspace_id)
      .then((c) => alive && setCheck(c))
      .catch((err) => alive && setError((err as Error).message));
    return () => {
      alive = false;
    };
  }, [inspectWorkspaceDeletion, ws.workspace_id]);

  const act = async (fn: () => Promise<unknown>, done: string): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onClose();
      showToast(done);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const n = (value: number, one: string, many: string): string => `${value} ${value === 1 ? one : many}`;

  return (
    <div className="scrim" onMouseDown={onClose}>
      <div
        className="modal compact"
        role="dialog"
        aria-modal="true"
        aria-labelledby="ws-delete-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <h3 id="ws-delete-title">Excluir "{ws.name}"?</h3>
        </div>
        <div className="modal-body">
          {!check && !error && <p style={{ color: 'var(--muted)', fontSize: 13 }}>Verificando o conteúdo…</p>}
          {check && (
            <>
              <div className="form-field">
                <label>Serão removidos</label>
                <ul style={{ margin: '2px 0 0 16px', fontSize: 13, color: 'var(--ink-soft)' }}>
                  <li>
                    {n(check.projects, 'projeto', 'projetos')}, {n(check.sessions, 'conversa', 'conversas')},{' '}
                    {n(check.routines, 'rotina', 'rotinas')}
                  </li>
                  <li>
                    {n(check.skill_packages, 'skill instalada', 'skills instaladas')} e{' '}
                    {n(check.tool_packages, 'ferramenta instalada', 'ferramentas instaladas')} deste workspace
                  </li>
                  {/* F19 Fase 2 §7 — a única linha desta lista que destrói CONTEÚDO do usuário:
                      as pastas de projeto sobrevivem logo abaixo, estas não. Merece o destaque. */}
                  {check.knowledge_bundles > 0 && (
                    <li style={{ color: 'var(--danger-ink)' }}>
                      <b>
                        {n(check.knowledge_bundles, 'wiki do ambiente', 'wikis do ambiente')} — com as
                        páginas escritas {check.knowledge_bundles === 1 ? 'nela' : 'nelas'}
                      </b>
                    </li>
                  )}
                  {check.batch_runs > 0 && <li>{n(check.batch_runs, 'execução em lote', 'execuções em lote')}</li>}
                </ul>
              </div>
              <div className="form-field">
                <label>NÃO serão removidos</label>
                <ul style={{ margin: '2px 0 0 16px', fontSize: 13, color: 'var(--ink-soft)' }}>
                  <li>
                    {check.untouched_root_paths.length === 0
                      ? 'nenhuma pasta de projeto no disco (não há projetos aqui)'
                      : `as pastas dos projetos no disco (${check.untouched_root_paths.length})`}
                  </li>
                  <li>a trilha de auditoria desta máquina</li>
                </ul>
                {check.untouched_root_paths.length > 0 && (
                  <div className="mono" style={{ fontSize: 11, color: 'var(--faint)', marginTop: 6 }}>
                    {check.untouched_root_paths.slice(0, 6).map((p) => (
                      <div key={p}>{p}</div>
                    ))}
                    {check.untouched_root_paths.length > 6 && <div>…e mais {check.untouched_root_paths.length - 6}</div>}
                  </div>
                )}
              </div>
              <p style={{ fontSize: 13, color: 'var(--danger-ink)', margin: 0 }}>Esta ação não pode ser desfeita.</p>
            </>
          )}
          {error && <div className="install-error">{error}</div>}
        </div>
        <div className="modal-foot" style={{ justifyContent: 'space-between' }}>
          <button
            className="btn ghost"
            disabled={busy || ws.builtin}
            onClick={() =>
              void act(() => setWorkspaceArchived(ws.workspace_id, true), `"${ws.name}" arquivado ✓`)
            }
          >
            <Archive size={15} /> Arquivar em vez disso
          </button>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn ghost" onClick={onClose} disabled={busy}>
              Cancelar
            </button>
            <button
              className="btn danger"
              disabled={busy || !check}
              onClick={() => void act(() => deleteWorkspace(ws.workspace_id), `"${ws.name}" excluído`)}
            >
              Excluir
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── Copiar para… (§7.5) ─────────────────────────────────────────────────── */

/**
 * Leva uma skill ou ferramenta já instalada a outro Workspace, sem passar de novo pela
 * origem (Git/npm/pasta) — que pode ter mudado, sumido, ou nem estar acessível.
 *
 * O popover mostra a presença por ambiente: onde já existe, em que versão, e o destino
 * fica desabilitado. É a resposta à pergunta que o usuário faz antes de copiar ("já não
 * está lá?"), e ela custa uma chamada só, feita na abertura.
 */
export function CopyToWorkspaceButton({
  packageId,
  kind,
  name,
  version,
}: {
  packageId: string;
  kind: 'skill' | 'tool';
  name: string;
  version: string;
}): JSX.Element | null {
  const { workspaces, activeWorkspace, copySkillToWorkspace, copyToolToWorkspace, listPackagePresence, showToast } =
    useApp();
  const [open, setOpen] = useState(false);
  const [presence, setPresence] = useState<{ workspace_id: string; version: string }[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent): void => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    let alive = true;
    setError(null);
    listPackagePresence(packageId, kind)
      .then((p) => alive && setPresence(p))
      .catch((err) => alive && setError((err as Error).message));
    return () => {
      alive = false;
    };
  }, [open, listPackagePresence, packageId, kind]);

  const targets = workspaces.filter((w) => !w.archived && w.workspace_id !== activeWorkspace?.workspace_id);
  // Com um único ambiente não há para onde copiar, e um botão que só sabe dizer "não" é ruído.
  if (targets.length === 0) return null;

  const copy = async (target: Workspace): Promise<void> => {
    setBusy(target.workspace_id);
    setError(null);
    try {
      await (kind === 'skill'
        ? copySkillToWorkspace(packageId, target.workspace_id)
        : copyToolToWorkspace(packageId, target.workspace_id));
      setPresence((prev) => [...(prev ?? []), { workspace_id: target.workspace_id, version }]);
      showToast(`"${name}" copiada para ${target.name} ✓`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="project-menu" ref={ref}>
      <button
        className="icon-btn"
        title="Copiar para outro workspace"
        aria-label={`Copiar ${name} para outro workspace`}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <Copy size={15} />
      </button>
      {open && (
        <div className="popover right ws-copy-popover" style={{ width: 320 }} role="menu">
          <div className="pop-section eyebrow">Copiar para…</div>
          {presence === null && !error && <div className="pop-empty">Verificando onde já existe…</div>}
          {presence !== null &&
            targets.map((ws) => {
              const there = presence.find((p) => p.workspace_id === ws.workspace_id);
              return (
                <button
                  key={ws.workspace_id}
                  className="model-opt"
                  disabled={!!there || busy !== null}
                  title={there ? `Já existe aqui (versão ${there.version})` : undefined}
                  onClick={() => void copy(ws)}
                >
                  <WorkspaceMark workspace={ws} size={22} />
                  <span className="mo-name">
                    <b>{ws.name}</b>
                    <span className="mo-sub">
                      {there ? `já instalada · ${there.version}` : busy === ws.workspace_id ? 'copiando…' : 'não está aqui'}
                    </span>
                  </span>
                  {there ? <Check size={15} color="var(--muted)" /> : <Layers size={15} color="var(--muted)" />}
                </button>
              );
            })}
          {error && (
            <div className="pop-empty" style={{ color: 'var(--danger-ink)' }}>
              {error}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
