/**
 * @pleiades/harness-adapter — the PleiadesHarnessAdapter boundary (spec §7, §14.8).
 *
 * Production target: spawn Pi as an isolated Node subprocess over RPC JSONL and translate
 * its real agent events (tokens, tool calls, errors) into the PLEIADES HarnessEvent model.
 * MVP scaffold: a scripted engine produces the same event stream so the desktop UI can
 * demonstrate streaming, live tool-call logs, permission gates (RF-013) and diff proposals
 * (§13A) without a running Pi. The contract on the wire is identical, so the renderer never
 * learns whether events came from Pi or from this simulator — exactly the isolation §18 wants.
 */
import type {
  DiffProposal,
  FileMention,
  HarnessEvent,
  HarnessEventType,
  PermissionRequest,
  Session,
} from '@pleiades/contracts';

let n = 0;
const id = (p: string) => `${p}_${(++n).toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

type Listener = (e: HarnessEvent) => void;

export interface MessageStartPayload {
  message_id: string;
  role: 'assistant';
  streaming: boolean;
  model: string;
  inference_path: Session['inference_path'];
}
export interface TokenPayload {
  message_id: string;
  text: string;
}
export interface MessageContentPayload {
  message_id: string;
  content: string;
}
export interface DonePayload {
  message_id: string;
}

export class HarnessAdapter {
  private listeners = new Set<Listener>();
  private pendingPermissions = new Map<string, (decision: 'approved' | 'denied') => void>();

  on(cb: Listener): () => void {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  }

  resolvePermission(requestId: string, decision: 'approved' | 'denied'): void {
    this.pendingPermissions.get(requestId)?.(decision);
    this.pendingPermissions.delete(requestId);
  }

  private emit(session_id: string, type: HarnessEventType, payload: unknown): void {
    const event: HarnessEvent = {
      event_id: id('evt'),
      session_id,
      type,
      payload,
      payload_storage_policy: 'clear',
      timestamp: new Date().toISOString(),
    };
    for (const l of this.listeners) l(event);
  }

  private waitPermission(session_id: string, req: PermissionRequest): Promise<'approved' | 'denied'> {
    this.emit(session_id, 'permission_request', req);
    return new Promise((resolve) => this.pendingPermissions.set(req.request_id, resolve));
  }

  /** Run a turn. Returns the final assistant message text (for persistence). */
  async run(session: Session, content: string, mentions: FileMention[]): Promise<void> {
    const path = session.inference_path;
    const streams = path === 'local_only' || path === 'pi_provider';
    const messageId = id('msg');

    this.emit(session.session_id, 'message', {
      message_id: messageId,
      role: 'assistant',
      streaming: streams,
      model: session.model,
      inference_path: path,
    } satisfies MessageStartPayload);

    const agentic = this.isAgentic(session, content, mentions);

    try {
      if (agentic) {
        await this.runAgentic(session, messageId, content, mentions, streams);
      } else if (streams) {
        await this.stream(session.session_id, messageId, this.chatReply(content, session));
      } else {
        // Governed path (§10A): no token streaming in the MVP — show progress, then deliver.
        await sleep(1500 + Math.random() * 900);
        this.emit(session.session_id, 'message', {
          message_id: messageId,
          content: this.chatReply(content, session),
        } satisfies MessageContentPayload);
      }
      this.emit(session.session_id, 'done', { message_id: messageId } satisfies DonePayload);
    } catch (err) {
      this.emit(session.session_id, 'error', { message: String(err) });
      this.emit(session.session_id, 'done', { message_id: messageId } satisfies DonePayload);
    }
  }

  private isAgentic(session: Session, content: string, mentions: FileMention[]): boolean {
    if (!session.project_id) return false;
    if (mentions.length > 0) return true;
    return /\b(csv|extrai|gerar|gere|process|tabela|patch|edita|relat[oó]rio|planilha|empresas)\b/i.test(
      content,
    );
  }

  private async runAgentic(
    session: Session,
    messageId: string,
    _content: string,
    mentions: FileMention[],
    streams: boolean,
  ): Promise<void> {
    const sid = session.session_id;
    const target = mentions[0]?.relative_path ?? 'documentos/exemplo.docx';

    const preamble = `Vou abrir **${target}**, identificar as entidades e preparar uma planilha. Ações sensíveis passarão por aprovação.`;
    if (streams) await this.stream(sid, messageId, preamble);
    else this.emit(sid, 'message', { message_id: messageId, content: preamble });

    // 1) Read — safe, runs under the workspace sandbox.
    await this.toolCall(sid, 'ler_arquivo', { path: target }, [
      `abrindo ${target}`,
      'extraindo texto (12 páginas)',
      'tokenizando parágrafos',
    ], 'succeeded');

    // 2) Permission gate (RF-013) — running a Python subprocess tool.
    const req: PermissionRequest = {
      request_id: id('perm'),
      session_id: sid,
      kind: 'command',
      summary: 'Executar conversão de PDF/DOCX via subprocesso Python (PyMuPDF)',
      destination: 'subprocesso local · sandbox do workspace',
      affected_paths: [target],
      reason: 'A skill "ferramentas-escritorio" invoca um script Python para OCR/extração estruturada.',
      command: 'python -m ferramentas_escritorio.extract --in documentos/exemplo.docx',
    };
    const decision = await this.waitPermission(sid, req);
    if (decision === 'denied') {
      const txt = '\n\nOperação cancelada — a execução do subprocesso foi negada. Posso tentar uma extração apenas textual, sem Python.';
      if (streams) await this.stream(sid, messageId, txt);
      else this.emit(sid, 'message', { message_id: messageId, content: preamble + txt });
      return;
    }

    // 3) Run the skill.
    await this.toolCall(sid, 'extrair-entidades', { campos: ['nome', 'cnpj', 'endereco'] }, [
      'carregando modelo de NER local',
      'classificando organizações',
      'normalizando CNPJ (14 dígitos)',
      '7 empresas consolidadas',
    ], 'succeeded');

    const closing = `\n\nConsolidei **7 empresas** com nome, CNPJ e endereço. Preparei um CSV novo e uma seção no relatório. **Nada foi gravado ainda** — revise o diff abaixo e aprove por arquivo.`;
    if (streams) await this.stream(sid, messageId, closing);
    else this.emit(sid, 'message', { message_id: messageId, content: preamble + closing });

    // 4) Diff proposal (§13A) — the write approval surface.
    this.emit(sid, 'diff_proposal', this.buildDiff(sid));
  }

  private async toolCall(
    sid: string,
    tool_name: string,
    args: Record<string, unknown>,
    logs: string[],
    status: 'succeeded' | 'failed',
  ): Promise<void> {
    const tool_call_id = id('tc');
    this.emit(sid, 'tool_call_start', {
      tool_call_id,
      session_id: sid,
      tool_name,
      arguments_payload: args,
      payload_storage_policy: 'clear',
      status: 'running',
      requires_approval: false,
      approval_decision: null,
      started_at: new Date().toISOString(),
      finished_at: null,
      error_payload: null,
      log_lines: [],
    });
    const acc: string[] = [];
    for (const line of logs) {
      await sleep(380 + Math.random() * 320);
      acc.push(line);
      this.emit(sid, 'tool_call_end', { tool_call_id, status: 'running', log_lines: [...acc] });
    }
    await sleep(260);
    this.emit(sid, 'tool_call_end', {
      tool_call_id,
      status,
      log_lines: acc,
      finished_at: new Date().toISOString(),
      error_payload: null,
    });
  }

  private async stream(sid: string, messageId: string, text: string): Promise<void> {
    const tokens = text.match(/\S+\s*|\s+/g) ?? [text];
    for (const t of tokens) {
      await sleep(18 + Math.random() * 34);
      this.emit(sid, 'token', { message_id: messageId, text: t } satisfies TokenPayload);
    }
  }

  private buildDiff(sid: string): DiffProposal {
    const csv: string[] = [
      'nome,cnpj,endereco',
      'Marola Participações S.A.,12.345.678/0001-90,"Av. Atlântica, 1700, Rio de Janeiro/RJ"',
      'Litoral Engenharia Ltda.,98.765.432/0001-12,"Rua das Pedras, 45, Búzios/RJ"',
      'Costa Verde Holding,11.222.333/0001-44,"Alameda do Porto, 9, Santos/SP"',
      'Maré Alta Comércio,55.666.777/0001-08,"Rod. BR-101, km 23, Vitória/ES"',
      'Brisa Marítima ME,33.444.555/0001-77,"Praça do Cais, s/n, Paranaguá/PR"',
    ];
    return {
      proposal_id: id('diff'),
      session_id: sid,
      summary: 'Cria a planilha de empresas e registra a extração no relatório',
      files: [
        {
          file_id: id('fd'),
          path: 'dados/empresas-extraidas.csv',
          change: 'create',
          additions: csv.length,
          deletions: 0,
          decision: 'pending',
          lines: csv.map((text, i) => ({ type: 'add' as const, text, oldLine: null, newLine: i + 1 })),
        },
        {
          file_id: id('fd'),
          path: 'relatorio.md',
          change: 'modify',
          additions: 4,
          deletions: 1,
          decision: 'pending',
          lines: [
            { type: 'context', text: '## 3. Partes identificadas', oldLine: 41, newLine: 41 },
            { type: 'context', text: '', oldLine: 42, newLine: 42 },
            { type: 'remove', text: 'A identificação das empresas está pendente.', oldLine: 43, newLine: null },
            { type: 'add', text: 'Foram identificadas 7 empresas (ver `dados/empresas-extraidas.csv`).', oldLine: null, newLine: 43 },
            { type: 'add', text: '', oldLine: null, newLine: 44 },
            { type: 'add', text: '- Marola Participações S.A. — 12.345.678/0001-90', oldLine: null, newLine: 45 },
            { type: 'add', text: '- Litoral Engenharia Ltda. — 98.765.432/0001-12', oldLine: null, newLine: 46 },
          ],
        },
      ],
    };
  }

  private chatReply(content: string, session: Session): string {
    const low = content.toLowerCase();
    if (/\b(ol[aá]|bom dia|boa tarde|oi)\b/.test(low)) {
      return 'Olá! Posso conversar, analisar documentos e operar sobre projetos locais. Para ativar o modo agentico, anexe uma pasta de trabalho à conversa.';
    }
    if (/\bresum/.test(low)) {
      return `Aqui vai um resumo conciso.\n\n1. **Contexto** — pontos centrais do material.\n2. **Achados** — itens que merecem atenção.\n3. **Próximos passos** — o que recomendo verificar.\n\nQuer que eu detalhe algum tópico ou gere um arquivo a partir disto?`;
    }
    const traitNote =
      session.inference_path === 'pleiades_server' || session.inference_path === 'openshift_ai'
        ? '\n\n_Resposta pelo caminho governado — sem streaming de tokens no MVP, por isso ela chega de uma vez._'
        : '';
    return `Entendi: "${content.trim().slice(0, 140)}". Posso aprofundar, comparar fontes ou, se você anexar um projeto, agir sobre os arquivos com aprovação a cada passo.${traitNote}`;
  }
}
