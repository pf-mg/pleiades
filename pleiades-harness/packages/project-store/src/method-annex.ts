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
  /**
   * Nível de detalhe (§8.4 do doc de propostas): 'summary' (padrão) referencia as sessões
   * sem transcrevê-las; 'transcript' anexa a transcrição das conversas — útil quando o
   * contraditório pede o diálogo completo. Mesmo em 'transcript', sessões cuja
   * storage_policy não seja 'clear' são omitidas (a política da sessão prevalece).
   */
  detail?: 'summary' | 'transcript';
}

export function methodAnnexFilename(generatedAt: string): string {
  const d = new Date(generatedAt);
  const pad = (n: number): string => String(n).padStart(2, '0');
  return `anexo-de-metodo-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}.md`;
}

const fmtData = (iso: string | null | undefined): string =>
  iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—';

/** JSON numa linha, truncado, sem pipes/quebras — seguro para célula de tabela Markdown. */
function compactJson(value: unknown, max: number): string {
  let json: string;
  try {
    json = JSON.stringify(value) ?? '{}';
  } catch {
    json = '(não serializável)';
  }
  const plano = json.replace(/\|/g, '\\|').replace(/\s*\n\s*/g, ' ');
  return `\`${plano.length > max ? `${plano.slice(0, max)}…` : plano}\``;
}

const ROTA_LABEL: Record<string, string> = {
  local_only: 'local (nó do usuário)',
  pleiades_server: 'servidor institucional (PLEIADES Server)',
  openai_compat: 'servidor OpenAI-compat configurado',
  pi_provider: 'provedor autenticado via Pi',
};

export function buildMethodAnnex(input: MethodAnnexInput): string {
  const { project, sessions, dataSources, audit, git, generatedAt, detail = 'summary' } = input;
  const out: string[] = [];
  const linhas = (rows: string[][]): string[] => rows.map((r) => `| ${r.join(' | ')} |`);

  out.push(`# Anexo de Método — ${project.name}`);
  out.push('');
  out.push(
    `Relatório de reprodutibilidade gerado automaticamente pelo PLEIADES Harness em ${fmtData(generatedAt)}, ` +
      'a partir dos registros persistidos do projeto. Descreve **como** as conclusões assistidas por IA ' +
      'foram produzidas: modelos e rotas de inferência, arquivos referenciados (com hash), consultas ' +
      'executadas e trilha de versionamento' +
      (detail === 'transcript'
        ? '. Este anexo foi gerado no nível de detalhe **com transcrição**: inclui, ao final, o teor das conversas das sessões sem restrição de sigilo.'
        : ' — sem reproduzir o conteúdo de prompts ou documentos.'),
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

  /* ── 4. Ferramentas executadas ── */
  out.push('## 4. Ferramentas executadas (tool calls)');
  out.push('');
  const chamadas: { quando: string; sessao: string; call: NonNullable<ChatMessage['tool_calls']>[number] }[] = [];
  for (const { session: sess, messages } of sessions) {
    for (const m of messages) {
      for (const call of m.tool_calls ?? []) {
        chamadas.push({ quando: call.started_at ?? m.created_at, sessao: sess.title || sess.session_id, call });
      }
    }
  }
  if (chamadas.length === 0) {
    out.push('Nenhuma chamada de ferramenta registrada nas conversas deste projeto.');
  } else {
    out.push('| Quando | Sessão | Ferramenta | Parâmetros | Status | Duração |');
    out.push('|---|---|---|---|---|---|');
    for (const { quando, sessao, call } of [...chamadas].sort((a, b) => Date.parse(a.quando) - Date.parse(b.quando))) {
      // Parâmetros só aparecem quando a política de armazenamento do payload é 'clear' —
      // o anexo nunca deve vazar o que a política da sessão mandou redigir/cifrar.
      const params =
        call.payload_storage_policy === 'clear' ? compactJson(call.arguments_payload, 200) : `_ocultos (política ${call.payload_storage_policy})_`;
      const duracao =
        call.started_at && call.finished_at
          ? `${((Date.parse(call.finished_at) - Date.parse(call.started_at)) / 1000).toFixed(1)}s`
          : '—';
      out.push(...linhas([[fmtData(quando), sessao, `\`${call.tool_name}\``, params, call.status, duracao]]));
    }
  }
  out.push('');

  /* ── 5. Consultas SQL executadas ── */
  out.push('## 5. Consultas SQL executadas');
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
  out.push('## 6. Fontes de conhecimento (wikis OKF) lidas');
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
  out.push('## 7. Versionamento do workspace (Git)');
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
  out.push('## 8. Eventos de auditoria relacionados ao projeto');
  out.push('');
  // Evento com escopo (F17 Fase 0) entra por `project_id` — critério exato. O casamento por
  // nome no texto continua, mas só para os eventos sem escopo: são os gravados antes do campo
  // existir, e para eles a heurística ainda é o melhor disponível. Um evento com escopo de
  // OUTRO projeto nunca entra, mesmo que cite este pelo nome.
  const nome = project.name.toLowerCase();
  const relevantes = audit.filter((e) =>
    e.project_id === null || e.project_id === undefined
      ? e.summary.toLowerCase().includes(nome)
      : e.project_id === project.project_id,
  );
  if (relevantes.length === 0) {
    out.push('Nenhum evento da trilha de auditoria pertence a este projeto.');
  } else {
    out.push('| Quando | Tipo | Evento |');
    out.push('|---|---|---|');
    for (const e of [...relevantes].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))) {
      out.push(...linhas([[fmtData(e.timestamp), `\`${e.kind}\``, e.summary]]));
    }
  }
  out.push('');

  /* ── 9. Transcrição (opcional, detail = 'transcript') ── */
  if (detail === 'transcript') {
    out.push('## 9. Transcrição das conversas');
    out.push('');
    const transcritas = sessions.filter(({ session: s }) => (s.storage_policy ?? 'clear') === 'clear');
    const omitidas = sessions.length - transcritas.length;
    if (omitidas > 0) {
      out.push(
        `> ${omitidas} sessão(ões) omitida(s): a política de armazenamento da sessão não é 'clear' — a transcrição respeita o sigilo configurado no momento da conversa.`,
      );
      out.push('');
    }
    if (transcritas.length === 0) {
      out.push('Nenhuma sessão disponível para transcrição.');
      out.push('');
    }
    for (const { session: sess, messages } of transcritas) {
      out.push(`### Sessão "${sess.title || sess.session_id}"`);
      out.push('');
      if (messages.length === 0) {
        out.push('_Sem mensagens._');
        out.push('');
        continue;
      }
      for (const m of messages) {
        const autor = m.role === 'user' ? 'Usuário' : m.role === 'assistant' ? `Assistente (${m.model ?? sess.model})` : 'Sistema';
        out.push(`**${autor} — ${fmtData(m.created_at)}:**`);
        out.push('');
        // Conteúdo como citação: preserva o teor sem deixar o Markdown da mensagem
        // (títulos, tabelas) se misturar à estrutura do próprio anexo.
        out.push(...m.content.split('\n').map((l) => `> ${l}`));
        if ((m.mentions ?? []).length > 0) {
          out.push(`> _Arquivos referenciados: ${m.mentions.map((men) => men.relative_path).join(', ')}_`);
        }
        out.push('');
      }
    }
  }

  /* ── Limitações ── */
  out.push('## Limitações desta versão');
  out.push('');
  out.push('- Chamadas de ferramenta passaram a ser persistidas com as mensagens a partir desta versão; turnos anteriores à atualização aparecem sem a seção 4 preenchida.');
  out.push('- Os parâmetros na seção 4 são truncados para leitura; o registro completo permanece na mensagem persistida da sessão.');
  out.push(
    '- A seção 8 usa o escopo de projeto gravado no evento. Eventos anteriores à versão que introduziu esse escopo não o têm, e para eles vale o critério antigo — menção ao nome do projeto no texto —, que pode omitir eventos redigidos sem esse nome.',
  );
  out.push(
    detail === 'transcript'
      ? '- A transcrição (seção 9) reproduz o teor das conversas — avalie se o anexo pode expor estratégia de investigação antes de juntá-lo a autos acessíveis à parte contrária.'
      : '- Conteúdo de prompts e respostas não é reproduzido neste anexo (nível "resumido"); gere no nível "com transcrição" quando o diálogo completo for exigido.',
  );
  out.push('');

  return out.join('\n');
}
