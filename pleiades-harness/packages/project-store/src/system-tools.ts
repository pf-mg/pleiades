/**
 * Ferramentas do sistema para análise de dados (F4), expostas ao modelo pelo mesmo motor do
 * F7. Não são pacotes em disco: os manifestos vivem aqui e o `command` aponta para os scripts
 * `.mjs` embarcados (resources/data-tools), executados via Node embutido do Electron.
 *
 * `nodeExecPath` = process.execPath (Electron rodando como Node); `dataToolsDir` = pasta dos
 * scripts (resolvida em dev vs. produção pelo chamador). Ambos injetados pelo main process.
 */
import {
  SYSTEM_TOOL_AMOSTRAR_LINHAS,
  SYSTEM_TOOL_DESCREVER_ESQUEMA,
  SYSTEM_TOOL_EXECUTAR_SQL,
  SYSTEM_TOOL_GERAR_GRAFICO,
  type ToolRegistryEntry,
} from '@pleiades/contracts';

interface ToolDef {
  id: string;
  script: string;
  name: string;
  title: string;
  description: string;
  parameters: Record<string, unknown>;
}

const OBJECT_NO_ARGS = { type: 'object', properties: {}, additionalProperties: false };

const DEFS: ToolDef[] = [
  {
    id: SYSTEM_TOOL_DESCREVER_ESQUEMA,
    script: 'descrever_esquema.mjs',
    name: 'descrever_esquema',
    title: 'Descrever esquema',
    description:
      'Lista as tabelas/views de dados do projeto com colunas, tipos e nº de linhas. Chame ANTES do primeiro SQL para conhecer os nomes reais.',
    parameters: OBJECT_NO_ARGS,
  },
  {
    id: SYSTEM_TOOL_AMOSTRAR_LINHAS,
    script: 'amostrar_linhas.mjs',
    name: 'amostrar_linhas',
    title: 'Amostrar linhas',
    description: 'Retorna as primeiras N linhas (N ≤ 50) de uma tabela/view para inspeção rápida.',
    parameters: {
      type: 'object',
      properties: {
        tabela: { type: 'string', description: 'Nome da tabela/view (ver descrever_esquema)' },
        n: { type: 'integer', description: 'Quantidade de linhas (1–50)', default: 10 },
      },
      required: ['tabela'],
    },
  },
  {
    id: SYSTEM_TOOL_EXECUTAR_SQL,
    script: 'executar_sql.mjs',
    name: 'executar_sql',
    title: 'Executar SQL',
    description:
      'Executa uma consulta SQL somente-leitura (DuckDB) sobre os dados do projeto. Retorna uma amostra; a tabela completa aparece na conversa. Só SELECT/WITH/DESCRIBE/SHOW/EXPLAIN.',
    parameters: {
      type: 'object',
      properties: {
        sql: { type: 'string', description: 'Consulta SQL somente-leitura' },
        finalidade: { type: 'string', description: 'Explique em uma frase o que a consulta responde' },
      },
      required: ['sql', 'finalidade'],
    },
  },
  {
    id: SYSTEM_TOOL_GERAR_GRAFICO,
    script: 'gerar_grafico.mjs',
    name: 'gerar_grafico',
    title: 'Gerar gráfico',
    description:
      'Executa um SQL e desenha um gráfico Vega-Lite com o resultado. Forneça a spec Vega-Lite SEM o campo "data" — o harness injeta as linhas da consulta.',
    parameters: {
      type: 'object',
      properties: {
        sql: { type: 'string', description: 'Consulta SQL somente-leitura que produz os dados do gráfico' },
        vega_lite_spec: {
          type: 'object',
          description: 'Spec Vega-Lite sem o campo "data" (ex.: mark, encoding). O harness injeta os dados.',
        },
        finalidade: { type: 'string', description: 'O que o gráfico mostra, em uma frase' },
      },
      required: ['sql', 'vega_lite_spec'],
    },
  },
];

/**
 * Entradas de registro das ferramentas do sistema. `command = [node, script]`.
 *
 * `queryTimeoutSeconds` é o timeout de consulta configurável (F4 Fase 3, `AppSettings.
 * analysisTimeoutSeconds`); o timeout do subprocesso fica 5s acima para dar margem ao
 * script encerrar a conexão DuckDB e serializar a resposta antes do harness matá-lo.
 */
export function systemToolRegistryEntries(
  nodeExecPath: string,
  dataToolsDir: string,
  queryTimeoutSeconds = 30,
): ToolRegistryEntry[] {
  const join = (dir: string, file: string): string => `${dir.replace(/\/+$/, '')}/${file}`;
  return DEFS.map((def) => ({
    tool_package_id: def.id,
    name: def.name,
    title: def.title,
    description: def.description,
    parameters: def.parameters,
    execution: {
      kind: 'subprocess',
      command: [nodeExecPath, join(dataToolsDir, def.script)],
      timeout_seconds: queryTimeoutSeconds + 5,
      output: 'json',
      path_arguments: [],
    },
    permissions: { filesystem: 'workspace_read', network: false, runs_external_binary: false },
    tool_dir: dataToolsDir,
  }));
}
