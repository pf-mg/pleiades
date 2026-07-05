// Ferramenta do sistema (F4): descrever_esquema — lista tabelas/views, colunas, tipos e nº de linhas.
import { runTool, describeSchema } from './_lib.mjs';

runTool(async () => describeSchema());
