// Ferramenta do sistema (F4): executar_sql — consulta somente-leitura; amostra ao modelo,
// artefato tabela completo (≤10k linhas) à UI.
import { runTool, runQuery } from './_lib.mjs';

runTool(async (args) => runQuery(args.sql, args.finalidade));
