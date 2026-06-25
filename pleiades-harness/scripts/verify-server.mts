/**
 * Live verification of the PLEIADES Server path (Phase 4) against a running instance.
 *
 * Exercises the real contract end-to-end with the production credential separation (§15.1):
 *   /health → /register (Node Token) → /node/console-key (Application API Key)
 *           → /heartbeat (Node Token) → /chat (Application API Key, non-streaming).
 *
 * Run:
 *   PLEIADES_API_URL=http://192.0.2.10:8000 PLEIADES_NODE_TOKEN=<token> npm run verify:server
 *
 * Uses the same TS code paths the Electron app uses (packages/core/src/server.ts), so a green
 * run here means the in-app governed path will work with the same credentials.
 */
import { PleiadesServerClient } from '../packages/core/src/server.ts';
import { OllamaClient } from '../packages/core/src/ollama.ts';

const apiUrl = process.env.PLEIADES_API_URL;
const nodeToken = process.env.PLEIADES_NODE_TOKEN;

function die(msg: string): never {
  console.error(`\n✗ ${msg}\n`);
  console.error('Uso: PLEIADES_API_URL=http://192.0.2.10:8000 PLEIADES_NODE_TOKEN=<token> npm run verify:server');
  process.exit(1);
}

if (!apiUrl || !nodeToken) die('Defina PLEIADES_API_URL e PLEIADES_NODE_TOKEN no ambiente.');

const step = (n: number, label: string) => console.log(`\n[${n}] ${label}`);
const ok = (msg: string) => console.log(`    ✓ ${msg}`);

const client = new PleiadesServerClient({ apiUrl, nodeToken });
const nodeName = process.env.NODE_NAME || 'pleiades-harness';

step(1, `Health — ${apiUrl}`);
if (!(await client.health())) die('Servidor sem resposta em /health. Verifique a URL/rede.');
ok('health=true');

step(2, '/register (Node Token)');
const reg = await client.register(nodeName, true).catch((e) => die(`register falhou: ${(e as Error).message}`));
ok(`node_id=${reg.node_id}`);

step(3, '/node/console-key → Application API Key');
const ck = await client.consoleKey(reg.node_id, nodeName, true).catch((e) => die(`console-key falhou: ${(e as Error).message}`));
const appKey = ck.api_key;
if (!appKey) die('console-key não retornou api_key (chave em texto). Tente novamente com regenerate.');
ok(`application_id=${ck.application_id} · key_prefix=${ck.key_prefix} · api_key recebido (${appKey.length} chars)`);

step(4, '/heartbeat com inventário local');
let localModels: string[] = [];
try {
  localModels = (await new OllamaClient(process.env.OLLAMA_URL || 'http://127.0.0.1:11434').listModels()).map((m) => m.model_id);
} catch {
  ok('(Ollama local indisponível — heartbeat sem modelos locais)');
}
const hb = await client.heartbeat(reg.node_id, localModels, localModels, true).catch((e) => die(`heartbeat falhou: ${(e as Error).message}`));
ok(`server_allowed_models=[${hb.server_allowed_models.join(', ') || '(vazio)'}]`);

step(5, '/chat governado (Application API Key, sem streaming)');
const model = hb.server_allowed_models[0] || localModels[0];
if (!model) die('Nenhum modelo governado nem local disponível para testar /chat.');
console.log(`    modelo=${model}`);
const res = await client.chat(appKey, model, [{ role: 'user', content: 'Em uma frase, o que é o projeto PLEIADES?' }], 'verify-session').catch((e) => die(`chat falhou: ${(e as Error).message}`));
ok(`status=${res.status} · node_id=${res.node_id ?? '—'} · ${res.duration_ms ?? '?'}ms`);
console.log(`\n    Resposta: ${(res.response || '(vazia)').slice(0, 300)}`);

console.log('\n✓ Caminho PLEIADES Server verificado de ponta a ponta.\n');
