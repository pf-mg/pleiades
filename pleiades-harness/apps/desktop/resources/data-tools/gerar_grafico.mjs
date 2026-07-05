// Ferramenta do sistema (F4, fase 2): gerar_grafico — roda o SQL e injeta as linhas na spec
// Vega-Lite (fora do contexto do modelo). A spec deve vir SEM o campo "data".
import { runTool, buildChart } from './_lib.mjs';

runTool(async (args) => buildChart(args.sql, args.vega_lite_spec, args.finalidade));
