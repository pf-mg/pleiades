// Ferramenta do sistema (F4): amostrar_linhas — primeiras N linhas (N ≤ 50) de uma tabela/view.
import { runTool, sampleRows } from './_lib.mjs';

runTool(async (args) => sampleRows(args.tabela, args.n));
