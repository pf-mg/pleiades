/**
 * Subgrafo do projeto — o inventário do §3 da F17 num só lugar.
 *
 * "O que, exatamente, é o projeto" estava espalhado por dezenas de call sites: cada feature
 * que acrescentou uma entidade com `project_id` (F3, F4, F6) precisou lembrar-se de filtrar
 * por ela em cada lugar, e `deleteProject` provou que dá para esquecer — até 2026-08 deixava
 * quatro coleções órfãs. Este módulo é a resposta: uma função que reúne o subgrafo inteiro,
 * e uma lista de campos que quebra o build quando uma entidade nova entrar no contrato.
 *
 * Serve a dois consumidores:
 * - **F17** — exportação de projeto, que serializa exatamente isto;
 * - **`.pleiades/meta/`** — a migração para metadados na pasta do projeto, que precisa do
 *   mesmo recorte para mover o estado do `store.json` para dentro do caso.
 *
 * Duas regras de fronteira, herdadas do §3.3/§3.4 da spec:
 * 1. **Nada de caminho absoluto.** `Project.root_path` e `KnowledgeBundle.root_path` são da
 *    máquina; saem do subgrafo. O que os substitui é escolhido na importação/adoção.
 * 2. **Nada de segredo.** Nenhuma entidade daqui carrega token, chave ou config sensível de
 *    ferramenta — essas vivem em `settings.json` e nos overrides globais, fora do projeto.
 *
 * Puro e sem I/O: recebe a leitura do estado por uma interface estreita, para ser testável
 * sem Electron e sem tocar o disco (mesmo padrão do `BundleResourceStore` da F9).
 */
import type {
  AuditEvent,
  BatchRun,
  BatchRunItem,
  ChatMessage,
  DataSource,
  KnowledgeBundle,
  Project,
  Routine,
  Session,
} from '@pleiades/contracts';

/** Leitura mínima do estado de que o subgrafo precisa. `JsonStore` e `ProjectStore` a satisfazem. */
export interface ProjectSubgraphSource {
  getProject(id: string): Project | undefined;
  listSessions(): Session[];
  getMessages(sessionId: string): ChatMessage[];
  listAuditEvents(scope?: { project_id?: string }): AuditEvent[];
  listDataSources(projectId: string): DataSource[];
  listKnowledgeBundles(projectId: string): KnowledgeBundle[];
  listRoutines(): Routine[];
  listBatchRuns(): BatchRun[];
  listBatchRunItems(runId: string): BatchRunItem[];
}

/** `Project` sem o caminho local — a identidade viaja, o caminho não (§3.4). */
export type PortableProject = Omit<Project, 'root_path'>;
/** `KnowledgeBundle` sem o absoluto; `root_relative_path` basta para religar no destino. */
export type PortableKnowledgeBundle = Omit<KnowledgeBundle, 'root_path'>;

export interface SubgraphSession {
  session: Session;
  messages: ChatMessage[];
}

export interface SubgraphBatchRun {
  run: BatchRun;
  items: BatchRunItem[];
}

/**
 * Ids de recursos **globais** que o projeto referencia. Não fazem parte do subgrafo — vivem no
 * store da máquina —, mas sem eles o caso chega quebrado do outro lado: é a partir desta lista
 * que a F17 monta o bundle F9 embutido (§6 da spec).
 */
export interface ProjectGlobalReferences {
  persona_ids: string[];
  template_ids: string[];
  skill_package_ids: string[];
  tool_package_ids: string[];
  workflow_ids: string[];
}

export interface ProjectSubgraph {
  project: PortableProject;
  /** Caminho absoluto na máquina de origem. Fora do pacote; existe para quem exporta ler arquivos. */
  root_path: string;
  sessions: SubgraphSession[];
  audit: AuditEvent[];
  dataSources: DataSource[];
  knowledgeBundles: PortableKnowledgeBundle[];
  routines: Routine[];
  batchRuns: SubgraphBatchRun[];
  references: ProjectGlobalReferences;
  /**
   * Caminhos relativos das imagens coladas (F11) citadas pelas mensagens. Ficam em
   * `<projeto>/.pleiades/pasted-images/` e são **conteúdo de conversa**, não arquivo de
   * trabalho: viajam junto dos metadados, senão o histórico chega com miniatura quebrada.
   */
  pastedImagePaths: string[];
}

/**
 * Toda coleção de `Persisted` que é **do projeto**. Existe para o build reclamar quando uma
 * entidade nova com `project_id` entrar no store: acrescente aqui e o compilador aponta os
 * dois lugares que precisam saber disso (este módulo e `deleteProject`).
 */
export const PROJECT_SCOPED_COLLECTIONS = [
  'sessions',
  'messages',
  'audit',
  'dataSources',
  'knowledgeBundles',
  'routines',
  'batchRuns',
  'batchRunItems',
] as const;
export type ProjectScopedCollection = (typeof PROJECT_SCOPED_COLLECTIONS)[number];

const dedupe = (xs: string[]): string[] => [...new Set(xs)].filter((x) => x.length > 0);

/**
 * Reúne tudo o que pertence a um projeto. Lança se o projeto não existe — quem chama sempre
 * tem um id vindo de uma listagem, então "não existe" é erro de programação, não caso de uso.
 */
export function projectSubgraph(source: ProjectSubgraphSource, projectId: string): ProjectSubgraph {
  const project = source.getProject(projectId);
  if (!project) throw new Error(`Projeto ${projectId} não encontrado.`);

  const { root_path, ...portableProject } = project;

  const sessions: SubgraphSession[] = source
    .listSessions()
    .filter((s) => s.project_id === projectId)
    .map((session) => ({ session, messages: source.getMessages(session.session_id) }));

  const routines = source.listRoutines().filter((r) => r.project_id === projectId);
  const batchRuns: SubgraphBatchRun[] = source
    .listBatchRuns()
    .filter((r) => r.project_id === projectId)
    .map((run) => ({ run, items: source.listBatchRunItems(run.run_id) }));

  const knowledgeBundles: PortableKnowledgeBundle[] = source
    .listKnowledgeBundles(projectId)
    .map(({ root_path: _absolute, ...rest }) => rest);

  const pastedImagePaths = dedupe(
    sessions.flatMap((s) => s.messages.flatMap((m) => (m.images ?? []).map((img) => img.relative_path))),
  );

  return {
    project: portableProject,
    root_path,
    sessions,
    audit: source.listAuditEvents({ project_id: projectId }),
    dataSources: source.listDataSources(projectId),
    knowledgeBundles,
    routines,
    batchRuns,
    references: globalReferences(portableProject, sessions, routines),
    pastedImagePaths,
  };
}

/**
 * Fecho das referências a recursos globais. Colhe do projeto (defaults), de cada sessão
 * (persona travada e skills/ferramentas habilitadas) e de cada rotina (a ação aponta persona
 * ou template). É de propósito **abrangente**: incluir um recurso a mais no pacote custa
 * bytes; deixar um de fora custa um caso que não funciona do outro lado.
 */
export function globalReferences(
  project: PortableProject,
  sessions: SubgraphSession[],
  routines: Routine[],
): ProjectGlobalReferences {
  const personas: string[] = [];
  const templates: string[] = [];
  const skills = [...project.default_skill_ids];
  const tools = [...project.default_tool_ids];
  const workflows = [...project.default_workflow_ids];

  for (const { session } of sessions) {
    if (session.persona_id) personas.push(session.persona_id);
    skills.push(...session.enabled_skill_ids);
    tools.push(...session.enabled_tool_ids);
    workflows.push(...session.enabled_workflow_ids);
  }

  for (const routine of routines) {
    if (routine.action.kind === 'persona_task') personas.push(routine.action.persona_id);
    else templates.push(routine.action.template_id);
  }

  return {
    persona_ids: dedupe(personas),
    template_ids: dedupe(templates),
    skill_package_ids: dedupe(skills),
    tool_package_ids: dedupe(tools),
    workflow_ids: dedupe(workflows),
  };
}
