# Spike F7 — API de extensões do Pi (Fase 0)

**Data:** 2026-07-04
**Pi:** `@earendil-works/pi-coding-agent` 0.80.2 (embarcado)
**Veredito: GO** — o desenho do shim genérico do `feature-f7-ferramentas.md` §3 se sustenta sem ajustes.

## Perguntas do spike e respostas

| # | Pergunta | Resultado |
|---|---|---|
| a | Extensão carrega de `$PI_CODING_AGENT_DIR/extensions/*.ts` em `--print --mode json`? | ✅ Sim. Auto-descoberta funciona com o agent dir isolado (`~/.pleiades/pi-home/agent`), sem flag extra. |
| b | `pi.registerTool()` dinâmico a partir de registro JSON (env `PLEIADES_TOOLS_REGISTRY`) com `parameters` em JSON Schema **cru** (sem typebox)? | ✅ Sim. O modelo vê e chama a ferramenta; `tool_execution_start/update/end` saem no stdout no formato que `handlePiJsonLine` já traduz. |
| c | Validação de argumentos pré-`execute` com schema cru? | ✅ Sim. `validateToolArguments` (pi-ai `dist/utils/validation.js:253`, chamado no `agent-loop.js:371` do pi-agent-core) valida contra `tool.parameters` antes do execute, com caminho explícito para JSON Schema puro (`!hasTypeBoxMetadata && isJsonSchemaObject`), incluindo coerção. |
| d | Extensão pode executar subprocess com protocolo stdin JSON? | ✅ Sim. `node:child_process` disponível; stdin `{arguments, workspace_root}`, stdout JSON de volta ao modelo, stderr→`onUpdate` vira `tool_execution_update` (streaming de log na UI existente). |
| e | Recarga do registro por sessão? | ✅ Não é necessária: o harness spawna o Pi por turno e a extensão relê o registro a cada startup. Registro por sessão (env var) evita corrida entre sessões concorrentes. |

## Verificações adicionais

- **`--no-tools` suprime tools de extensão** — sessões standalone (sem projeto) não veem as ferramentas mesmo com a extensão instalada. Sem vazamento.
- **⚠️ Factory que lança TRAVA o Pi em `--print`** (processo fica pendurado sem output nem exit). Consequência de desenho: o shim embrulha **tudo** (factory e cada `execute`) em try/catch; registro malformado degrada para "nenhuma ferramenta" com log no stderr, nunca exceção. O watchdog de inatividade do `piHarness` é a segunda linha de defesa.
- **Latência**: carga da extensão por turno é desprezível (~3s por turno trivial com ou sem extensão, diferença dentro do ruído).
- **Caminho Ollama local** (`ollama/qwen3-coder:30b`): tool call + validação + resultado funcionam igual ao caminho OpenRouter (`~anthropic/claude-haiku-latest`).

## Consequências para a Fase 1

1. Shim genérico único em `piConfigDir()/extensions/pleiades-tools.ts`, gravado pelo harness (padrão `ensureOllamaProvider`).
2. Registro por sessão em `tool-registries/<session_id>.json`, caminho via `PLEIADES_TOOLS_REGISTRY` no env do `spawnPi`.
3. `manifest.parameters` (JSON Schema draft-07 subset) passa direto ao `registerTool` — sem conversão typebox.
4. Try/catch total no shim (aprendizado do travamento acima).
5. Fixture de verificação manual: `docs/examples/tools/hash_arquivo/`.
