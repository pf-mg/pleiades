import { describe, expect, it } from 'vitest';
import type { ChatMessage, Project, Session } from '@pleiades/contracts';
import { buildMethodAnnex, methodAnnexFilename } from './method-annex';

const project = {
  project_id: 'proj_1',
  name: 'Caso Alfa',
  root_path: '~/casos/alfa',
} as Project;

const session = {
  session_id: 'sess_1',
  title: 'Análise inicial',
  project_id: 'proj_1',
  model: 'qwen2.5:14b',
  inference_path: 'local_only',
  created_at: '2026-07-01T10:00:00Z',
  last_activity_at: '2026-07-02T18:00:00Z',
} as unknown as Session;

const msg = (over: Partial<ChatMessage>): ChatMessage =>
  ({
    message_id: 'msg_x',
    session_id: 'sess_1',
    role: 'assistant',
    content: '',
    mentions: [],
    created_at: '2026-07-01T10:05:00Z',
    tool_call_ids: [],
    diff_proposal_id: null,
    streaming: false,
    ...over,
  }) as ChatMessage;

describe('methodAnnexFilename', () => {
  it('nomeia com data/hora local', () => {
    expect(methodAnnexFilename('2026-07-20T15:04:00')).toBe('anexo-de-metodo-20260720-1504.md');
  });
});

describe('buildMethodAnnex', () => {
  it('gera as sete seções com placeholders quando não há registros', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).toContain('# Anexo de Método — Caso Alfa');
    expect(md).toContain('Nenhuma sessão registrada');
    expect(md).toContain('Nenhum arquivo do workspace');
    expect(md).toContain('não** está sob controle de versão');
    expect(md).toContain('## Limitações desta versão');
  });

  it('consolida modelos, rotas e hashes de persona por sessão', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [
        {
          session,
          messages: [
            msg({ model: 'qwen2.5:14b', inference_path: 'local_only', persona_prompt_hash: 'abcdef0123456789' }),
            msg({ model: 'llama3:70b', inference_path: 'pleiades_server' }),
          ],
        },
      ],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).toContain('qwen2.5:14b, llama3:70b');
    expect(md).toContain('local (nó do usuário)');
    expect(md).toContain('servidor institucional');
    expect(md).toContain('abcdef012345');
  });

  it('inventaria arquivos mencionados com hash e marca anexos', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [
        {
          session,
          messages: [
            msg({
              role: 'user',
              mentions: [
                { file_id: 'f1', label: '@laudo.pdf', relative_path: 'docs/laudo.pdf', hash: 'deadbeef', size_bytes: 1234, attach: true },
                { file_id: 'f2', label: '@notas.csv', relative_path: 'dados/notas.csv', hash: null, size_bytes: null, attach: false },
              ],
            }),
          ],
        },
      ],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).toContain('docs/laudo.pdf');
    expect(md).toContain('`deadbeef`');
    expect(md).toContain('sim (anexo)');
    expect(md).toContain('não (referência)');
  });

  it('lista tool calls persistidos com parâmetros, status e duração', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [
        {
          session,
          messages: [
            msg({
              tool_calls: [
                {
                  tool_call_id: 'tc1',
                  session_id: 'sess_1',
                  tool_name: 'extrair_texto_documento',
                  arguments_payload: { arquivo: 'documentos/exemplo.docx' },
                  payload_storage_policy: 'clear',
                  status: 'succeeded',
                  requires_approval: false,
                  approval_decision: null,
                  started_at: '2026-07-01T10:05:00Z',
                  finished_at: '2026-07-01T10:05:12Z',
                  error_payload: null,
                  log_lines: [],
                },
                {
                  tool_call_id: 'tc2',
                  session_id: 'sess_1',
                  tool_name: 'executar_sql',
                  arguments_payload: { sql: 'SELECT 1' },
                  payload_storage_policy: 'redacted',
                  status: 'failed',
                  requires_approval: false,
                  approval_decision: null,
                  started_at: null,
                  finished_at: null,
                  error_payload: 'erro x',
                  log_lines: [],
                },
              ],
            }),
          ],
        },
      ],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).toContain('`extrair_texto_documento`');
    expect(md).toContain('documentos/exemplo.docx');
    expect(md).toContain('12.0s');
    // Política não-clear: parâmetros nunca vazam para o anexo.
    expect(md).not.toContain('SELECT 1');
    expect(md).toContain('ocultos (política redacted)');
    expect(md).toContain('failed');
  });

  it('lista consultas SQL dos artefatos e fontes de conhecimento lidas', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [
        {
          session,
          messages: [
            msg({
              artifacts: [
                { kind: 'data_table', artifact_id: 'a1', columns: [], rows: [], total_rows: 0, truncated: false, sql: 'SELECT cfop, sum(valor) FROM notas GROUP BY 1', source_ids: [] },
              ],
              bundle_sources: ['wiki-legislacao/icms.md'],
            }),
          ],
        },
      ],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).toContain('SELECT cfop, sum(valor) FROM notas GROUP BY 1');
    expect(md).toContain('wiki-legislacao/icms.md');
  });

  it('no nível padrão (summary) não transcreve conversas', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [{ session, messages: [msg({ role: 'user', content: 'Pergunta sigilosa sobre o caso' })] }],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).not.toContain('Transcrição das conversas');
    expect(md).not.toContain('Pergunta sigilosa');
  });

  it('no nível transcript reproduz o diálogo como citação, com autor e arquivos', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [
        {
          session,
          messages: [
            msg({
              role: 'user',
              content: 'Quais empresas aparecem?',
              mentions: [{ file_id: 'f1', label: '@exemplo.docx', relative_path: 'docs/exemplo.docx', hash: null, size_bytes: null, attach: true }],
            }),
            msg({ role: 'assistant', content: 'Localizei 7 empresas.\nSegue a lista.', model: 'qwen2.5:14b' }),
          ],
        },
      ],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
      detail: 'transcript',
    });
    expect(md).toContain('## 9. Transcrição das conversas');
    expect(md).toContain('### Sessão "Análise inicial"');
    expect(md).toContain('**Usuário —');
    expect(md).toContain('> Quais empresas aparecem?');
    expect(md).toContain('Assistente (qwen2.5:14b)');
    expect(md).toContain('> Localizei 7 empresas.');
    expect(md).toContain('> Segue a lista.');
    expect(md).toContain('Arquivos referenciados: docs/exemplo.docx');
    expect(md).toContain('avalie se o anexo pode expor estratégia');
  });

  it('em transcript, omite sessões cuja storage_policy não é clear', () => {
    const sigilosa = { ...session, session_id: 'sess_2', title: 'Sessão sigilosa', storage_policy: 'redacted' } as unknown as Session;
    const md = buildMethodAnnex({
      project,
      sessions: [{ session: sigilosa, messages: [msg({ role: 'user', content: 'Conteúdo protegido' })] }],
      dataSources: [],
      audit: [],
      git: null,
      generatedAt: '2026-07-20T15:00:00Z',
      detail: 'transcript',
    });
    expect(md).toContain('1 sessão(ões) omitida(s)');
    expect(md).not.toContain('Conteúdo protegido');
    expect(md).not.toContain('### Sessão "Sessão sigilosa"');
  });

  it('filtra a auditoria global por menção ao projeto e reporta o Git', () => {
    const md = buildMethodAnnex({
      project,
      sessions: [],
      dataSources: [],
      audit: [
        // Sem escopo: exercita o critério legado (menção ao nome no texto).
        { event_id: 'e1', kind: 'git.commit', summary: 'Commit abc123 em "Caso Alfa"', severity: 'notice', timestamp: '2026-07-01T11:00:00Z', project_id: null, session_id: null, workspace_id: null },
        { event_id: 'e2', kind: 'settings.update', summary: 'Timeout do Pi: 60s', severity: 'info', timestamp: '2026-07-01T12:00:00Z', project_id: null, session_id: null, workspace_id: null },
      ],
      git: {
        project_id: 'proj_1',
        is_git_repo: true,
        current_branch: 'main',
        commit_policy: 'manual',
        last_commit_hash: 'abc123',
        last_commit_at: '2026-07-01T11:00:00Z',
        working_tree_status: { staged: 0, unstaged: 2, untracked: 0 },
        remotes: [],
        repo_root: '~/casos/alfa',
        behind: null,
      } as never,
      generatedAt: '2026-07-20T15:00:00Z',
    });
    expect(md).toContain('Commit abc123 em "Caso Alfa"');
    expect(md).not.toContain('Timeout do Pi');
    expect(md).toContain('`abc123`');
    expect(md).toContain('2 alteração(ões) não commitada(s)');
  });
});
