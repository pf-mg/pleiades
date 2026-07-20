/**
 * Anexo de Método (F-anexo, propostas-servidores-publicos.md §5.1) — compila, a partir do
 * que o harness já persiste, um relatório de reprodutibilidade em Markdown: que modelos e
 * rotas foram usados, que arquivos foram referenciados (com hash), que consultas SQL rodaram,
 * que fontes de conhecimento foram lidas e qual o estado de versionamento do projeto.
 *
 * Módulo puro (dados → Markdown), compartilhado pelo backend real (que grava o arquivo no
 * workspace) e pelo mock do preview web (que só exibe). O nível de detalhe é deliberadamente
 * o do contraditório — identificadores e hashes, nunca o conteúdo dos prompts (§8.4 do doc
 * de propostas; interage com payload_storage_policy).
 */
import type {
  AuditEvent,
  ChatMessage,
  DataSource,
  GitProjectState,
  Project,
  Session,
} from '@pleiades/contracts';

export interface MethodAnnexInput {
  project: Project;
  /** Sessões do projeto, com suas mensagens (na ordem do histórico). */
  sessions: { session: Session; messages: ChatMessage[] }[];
  dataSources: DataSource[];
  /** Trilha global de auditoria — o builder filtra o que menciona o projeto. */
  audit: AuditEvent[];
  git: GitProjectState | null;
  generatedAt: string; // ISO
}

export function methodAnnexFilename(generatedAt: string): string {
  const d = new Date(generatedAt);
  const pad = (n: number): string => String(n).padStart(2, '0');
  return `anexo-de-metodo-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}.md`;
}

const fmtData = (iso: string | null | undefined): string =>
  iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—';

const ROTA_LABEL: Record<string, string> = {
  local_only: 'local (nó do usuário)',
  pleiades_server: 'servidor institucional (PLEIADES Server)',
  openshift_ai: 'OpenShift AI institucional',
  pi_provider: 'provedor autenticado via Pi',
};

export function buildMethodAnnex(input: MethodAnnexInput): string {
  const { project, sessions, dataSources, audit, git, generatedAt } = input;
  const out: string[] = [];
  const linhas = (rows: string[][]): string[] => rows.map((r) => `| ${r.join(' | ')} |`);

  out.push(`# Anexo de Método — ${project.name}`);
  out.push('');
  out.push(
    `Relatório de reprodutibilidade gerado automaticamente pelo PLEIADES Harness em ${fmtData(generatedAt)}, ` +
      'a partir dos registros persistidos do projeto. Descreve **como** as conclusões assistidas por IA ' +
      'foram produzidas: modelos e rotas de inferência, arquivos referenciados (com hash), consultas ' +
      'executadas e trilha de versionamento — sem reproduzir o conteúdo de prompts ou documentos.',
  );
  out.push('');

  /* ── 1. Sessões, modelos e personas ── */
  out.push('## 1. Sessões de trabalho, modelos e rotas de inferência');
  out.push('');
  if (sessions.length === 0) {
    out.push('Nenhuma sessão registrada neste projeto.');
  } else {
    out.push('| Sessão | Início | Última atividade | Modelo(s) | Rota(s) | Hash(es) de persona |');
    out.push('|---|---|---|---|---|---|');
    for (const { session, messages } of sessions) {
      const modelos = new Set<string>([session.model]);
      const rotas = new Set<string>([session.inference_path]);
      const personas = new Set<string>();
      for (const m of messages) {
        if (m.role !== 'assistant') continue;
        if (m.model) modelos.add(m.model);
        if (m.inference_path) rotas.add(m.inference_path);
        if (m.persona_prompt_hash) personas.add(m.persona_prompt_hash);
      }
      out.push(
        ...linhas([[
          session.title || session.session_id,
          fmtData(session.created_at),
          fmtData(session.last_activity_at),
          [...modelos].join(', '),
          [...rotas].map((r) => ROTA_LABEL[r] ?? r).join(', '),
          personas.size ? [...personas].map((h) => `\`${h.slice(0, 12)}…\``).join(', ') : '—',
        ]]),
      );
    }
  }
  out.push('');

  /* ── 2. Arquivos de entrada referenciados ── */
  out.push('## 2. Arquivos de entrada referenciados nas conversas');
  out.push('');
  const arquivos = new Map<string, { hash: string | null; size: number | null; anexado: boolean }>();
  for (const { messages } of sessions) {
    for (const m of messages) {
      for (const men of m.mentions ?? []) {
        const atual = arquivos.get(men.relative_path);
        arquivos.set(men.relative_path, {
          hash: men.hash ?? atual?.hash ?? null,
          size: men.size_bytes ?? atual?.size ?? null,
          anexado: (atual?.anexado ?? false) || men.attach,
        });
      }
    }
  }
  if (arquivos.size === 0) {
    out.push('Nenhum arquivo do workspace foi referenciado via @-menção ou anexo.');
  } else {
    out.push('| Arquivo | SHA-256 | Tamanho (bytes) | Conteúdo enviado ao modelo |');
    out.push('|---|---|---|---|');
    for (const [rel, info] of [...arquivos.entries()].sort(([a], [b]) => a.localeCompare(b))) {
      out.push(
        ...linhas([[rel, info.hash ? `\`${info.hash}\`` : 'não registrado', info.size != null ? String(info.size) : '—', info.anexado ? 'sim (anexo)' : 'não (referência)']]),
      );
    }
  }
  out.push('');

  /* ── 3. Fontes de dados registradas ── */
  out.push('## 3. Fontes de dados registradas (análise F4)');
  out.push('');
  if (dataSources.length === 0) {
    out.push('Nenhuma fonte de dados tabular registrada.');
  } else {
    out.push('| View | Arquivo | Formato | Registrada em | Linhas |');
    out.push('|---|---|---|---|---|');
    for (const s of dataSources) {
      out.push(...linhas([[`\`${s.view_name}\``, s.relative_path, s.format, fmtData(s.registered_at), s.row_count != null ? String(s.row_count) : '—']]));
    }
  }
  out.push('');

  /* ── 4. Consultas SQL executadas ── */
  out.push('## 4. Consultas SQL executadas');
  out.push('');
  const consultas: { quando: string; sql: string; sessao: string }[] = [];
  for (const { session, messages } of sessions) {
    for (const m of messages) {
      for (const art of m.artifacts ?? []) {
        if ('sql' in art && art.sql && art.sql.trim()) {
          consultas.push({ quando: m.created_at, sql: art.sql.trim(), sessao: session.title || session.session_id });
        }
      }
    }
  }
  if (consultas.length === 0) {
    out.push('Nenhuma consulta SQL registrada nos artefatos das conversas.');
  } else {
    for (const c of consultas) {
      out.push(`**${fmtData(c.quando)}** — sessão "${c.sessao}":`);
      out.push('');
      out.push('```sql');
      out.push(c.sql);
      out.push('```');
      out.push('');
    }
  }

  /* ── 5. Fontes de conhecimento lidas ── */
  out.push('## 5. Fontes de conhecimento (wikis OKF) lidas');
  out.push('');
  const fontes = new Set<string>();
  for (const { messages } of sessions) {
    for (const m of messages) for (const f of m.bundle_sources ?? []) fontes.add(f);
  }
  if (fontes.size === 0) {
    out.push('Nenhuma leitura de base de conhecimento registrada.');
  } else {
    for (const f of [...fontes].sort()) out.push(`- \`${f}\``);
  }
  out.push('');

  /* ── 6. Versionamento ── */
  out.push('## 6. Versionamento do workspace (Git)');
  out.push('');
  if (!git?.is_git_repo) {
    out.push('O workspace **não** está sob controle de versão Git — a trilha de alterações de arquivos não é verificável por commits.');
  } else {
    out.push(`- Branch: \`${git.current_branch ?? '—'}\``);
    out.push(`- Política de commit: ${git.commit_policy === 'manual' ? 'manual' : 'automático a cada resposta'}`);
    if (git.last_commit_hash) out.push(`- Último commit: \`${git.last_commit_hash}\` em ${fmtData(git.last_commit_at)}`);
    const s = git.working_tree_status;
    if (s && s.staged + s.unstaged + s.untracked > 0) {
      out.push(`- **Atenção:** havia ${s.staged + s.unstaged + s.untracked} alteração(ões) não commitada(s) no momento da geração.`);
    }
  }
  out.push('');

  /* ── 7. Trilha de auditoria ── */
  out.push('## 7. Eventos de auditoria relacionados ao projeto');
  out.push('');
  const nome = project.name.toLowerCase();
  const relevantes = audit.filter((e) => e.summary.toLowerCase().includes(nome));
  if (relevantes.length === 0) {
    out.push('Nenhum evento da trilha global menciona este projeto.');
  } else {
    out.push('| Quando | Tipo | Evento |');
    out.push('|---|---|---|');
    for (const e of [...relevantes].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))) {
      out.push(...linhas([[fmtData(e.timestamp), `\`${e.kind}\``, e.summary]]));
    }
  }
  out.push('');

  /* ── Limitações ── */
  out.push('## Limitações desta versão');
  out.push('');
  out.push('- Parâmetros completos de chamadas de ferramenta não são persistidos entre execuções do aplicativo; constam apenas os efeitos registrados (consultas, artefatos, auditoria).');
  out.push('- A trilha de auditoria é global; a seção 7 filtra por menção ao nome do projeto e pode omitir eventos redigidos sem esse nome.');
  out.push('- Conteúdo de prompts e respostas não é reproduzido neste anexo, por política de sigilo do projeto.');
  out.push('');

  return out.join('\n');
}
