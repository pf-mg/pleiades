# F7 — Ferramentas (function calling gerenciado pelo harness)

**Status:** Fases 0–2 implementadas (2026-07-04); fases 3–4 (gates, Git/npm, biblioteca) pendentes
**Data:** 2026-07-03
**Ordem de implementação:** 4 de 7
**Requisitos relacionados:** RF-012 (ferramentas locais), RF-013 (permission gates), RF-014 (sandbox), RF-015 (pacotes globais), RF-020 (Python não embarcado)
**Documentos relacionados:** `features-overview.md`, `feature-f4-analise-de-dados.md`, `feature-f3-conhecimento-local-okf.md`, `embedded-pi-spec.md` (§2.5 — isolamento do agent dir)

---

## 1. Motivação

- **Aula 13, slide de function calling:** "o modelo não executa diretamente. Ele solicita
  uma chamada estruturada. **Quem executa é o harness**, respeitando permissões, logs e
  validações." Esta feature materializa exatamente essa frase.
- **Complemento aos skills:** skills (modelo Pi/Claude) são *conhecimento procedural* —
  instruções que o agente lê. Ferramentas são *capacidades executáveis* — funções com
  schema tipado que o modelo invoca. O trabalho pericial precisa das duas: um skill
  "como redigir laudo" e uma ferramenta "extrair_texto_ocr(arquivo)".
- **RF-012** já prevê: "Ferramentas podem invocar código em qualquer linguagem por
  subprocesso (incl. scripts Python de domínio)". O contrato `SkillPackage` já tem
  `kind: 'tool_bundle'` e `Session/Project` já têm `enabled_tool_ids` — a modelagem
  antecipou esta feature; falta o motor.

### Exemplos de ferramentas corporativas/periciais

| Ferramenta | Parâmetros | Runtime típico |
|---|---|---|
| `ocr_documento` | arquivo, idioma | Python (tesseract/PyMuPDF) |
| `hash_arquivo` | arquivo, algoritmo | Node/CLI |
| `extrair_entidades` | texto, tipos (CPF, CNPJ, IP...) | Python/regex |
| `converter_docx_pdf` | arquivo | CLI (libreoffice) |
| `consultar_api_interna` | endpoint permitido, parâmetros | HTTP (allowlist) |
| `executar_sql` / `descrever_esquema` | consulta | interna (ver F4) |

## 2. Conceito e formato do pacote

Uma **ferramenta** é uma pasta instalável (mesmo fluxo de `SkillInstallSource`: pasta,
Git ou npm) contendo um manifesto e o executável/script:

```
minha-ferramenta/
├── tool.json          # manifesto (obrigatório)
├── run.py             # ou run.mjs, run.sh, binário... (referenciado no manifesto)
└── README.md          # documentação para humanos (opcional)
```

### `tool.json` (manifesto)

```jsonc
{
  "name": "ocr_documento",                  // [a-z0-9_]+ — nome visto pelo modelo
  "title": "OCR de documento",
  "description": "Extrai texto de PDF/imagem via OCR local. Use quando o arquivo não tiver camada de texto.",
  "version": "1.0.0",
  "parameters": {                            // JSON Schema (subset draft-07)
    "type": "object",
    "properties": {
      "arquivo": { "type": "string", "description": "Caminho relativo ao workspace" },
      "idioma": { "type": "string", "enum": ["por", "eng"], "default": "por" }
    },
    "required": ["arquivo"]
  },
  "execution": {
    "kind": "subprocess",                    // MVP: apenas subprocess
    "command": ["python3", "run.py"],        // argv; recebe os argumentos via stdin JSON
    "timeout_seconds": 120,
    "output": "json"                         // "json" (stdout = JSON) ou "text"
  },
  "permissions": {                           // declaradas — validadas nos gates
    "filesystem": "workspace_read",          // none | workspace_read | workspace_write
    "network": false,
    "runs_external_binary": true             // exige binário do SO (ex.: tesseract)
  },
  "requirements": {                          // diagnóstico de pré-requisitos
    "binaries": ["python3", "tesseract"],    // checados com mensagem acionável (RF-020)
    "python_packages": ["pytesseract"]
  }
}
```

### Protocolo de execução (subprocess)

- Harness invoca `command` com `cwd` = raiz do workspace (ou dir da ferramenta para
  ferramentas sem projeto), passando `{ "arguments": {...}, "workspace_root": "..." }`
  via **stdin** em JSON.
- Saída: stdout = resultado (`json` ou `text`); stderr = log (vai para `log_lines` do
  `ToolCall`); exit code ≠ 0 = falha.
- Ambiente **mínimo e explícito**: a ferramenta não herda o env completo do app
  (segredos não vazam — RF-014); apenas PATH aumentado + variáveis declaradas.

## 3. Integração com o Pi (núcleo técnico)

O Pi 0.80.x suporta **extensões TypeScript** carregadas do agent dir isolado
(`PI_CODING_AGENT_DIR` = `~/.pleiades/pi-home/agent` — ver `embedded-pi-spec.md` §2.5),
que é o mecanismo esperado para registrar ferramentas customizadas.

**Abordagem proposta — um shim genérico, não um shim por ferramenta:**

1. O harness mantém um **registro** `~/.pleiades/pi-home/agent/pleiades-tools.json` com
   as ferramentas instaladas + habilitadas para a sessão corrente (manifesto resolvido).
2. Uma única extensão Pi (`pleiades-tools`), escrita por nós e instalada no agent dir,
   lê o registro no startup e **declara dinamicamente** cada ferramenta ao agente
   (nome, descrição, JSON Schema).
3. Quando o modelo chama a ferramenta, a extensão executa o subprocess conforme o
   protocolo do §2 e devolve o resultado ao Pi. Os eventos
   `tool_execution_start/update/end` do Pi já são traduzidos pelo harness
   (`handlePiJsonLine` em `piHarness.ts`) — a UI de tool calls existente funciona sem
   mudanças.

**⚠️ Spike obrigatório (Fase 0):** validar na API de extensões do Pi 0.80.x:
(a) como declarar tools com schema; (b) se a extensão pode executar subprocessos;
(c) se há hook de aprovação/permissão interceptável; (d) recarga do registro por sessão
(vs. restart do processo Pi — aceitável, pois o harness spawna o Pi por turno).
O resultado do spike define se o desenho acima se mantém ou se ajustamos.

### Habilitação por projeto/thread

- `Project.default_tool_ids` e `Session.enabled_tool_ids` (já existem nos contratos)
  passam a ser respeitados: antes de cada turno agêntico, o harness regrava o registro
  com **apenas** as ferramentas habilitadas para aquela sessão.
- UI de herança/sobrescrita igual à de skills (§12A.5 dos requisitos).

## 4. Permission gates e segurança

- **No momento da instalação:** exibir manifesto completo (permissões declaradas em
  destaque), origem e hash. Ferramenta com `network: true` ou `workspace_write` ganha
  selo de atenção.
- **No momento da execução (MVP):**
  - `filesystem: workspace_read` → executa sem gate (equivale à leitura que o Pi já faz);
  - `workspace_write` → gate de escrita (reusa `PermissionRequest.kind='write'`);
  - `network: true` → gate de rede por sessão (`kind='network'`), com destino exibido;
  - caminho fora do workspace em qualquer argumento do tipo arquivo → **bloqueio** (mesma
    regra das menções `@`).
- **Validação de argumentos:** o harness valida os argumentos contra o JSON Schema antes
  de executar (o modelo pode alucinar parâmetros); erro de validação volta ao modelo como
  falha da ferramenta, não executa nada.
- **Auditoria:** cada execução → `ToolCall` persistido + `AuditEvent` (ferramenta, hash
  do pacote, duração, sucesso/falha). O payload segue `payload_storage_policy`.
- **Sandbox (RF-014):** fora do escopo desta feature; quando a sandbox chegar, o
  subprocess da ferramenta herda o mesmo confinamento do Pi. Registrar como dependência.

## 5. Contratos e API

- Reutilizar `SkillPackage` com `kind='tool_bundle'`? **Não.** Proposta: novo contrato
  `ToolPackage` espelhando os campos de gestão (`origin`, `hash`, `enabled`,
  `signature_status`, datas) + `manifest: ToolManifest` tipado. Skills e ferramentas
  compartilham o fluxo de instalação (`SkillInstallSource`), mas têm ciclo de vida e
  riscos distintos — vale contrato próprio. (Discutir no detalhamento.)

```ts
listToolPackages(): Promise<ToolPackage[]>;
installToolPackage(source: SkillInstallSource): Promise<ToolInstallResult>;
setToolPackageEnabled(toolId: string, enabled: boolean): Promise<ToolPackage[]>;
removeToolPackage(toolId: string): Promise<ToolPackage[]>;
/** Diagnóstico: verifica requirements (binários, pacotes python) com resultado acionável. */
checkToolRequirements(toolId: string): Promise<{ ok: boolean; issues: string[] }>;
```

## 6. UI

- View "Skills" vira **"Skills & Ferramentas"** com duas abas (mesmo layout de cards).
- Card de ferramenta: nome, descrição, versão, permissões como selos, status de
  requisitos (✓ tesseract encontrado / ✗ python3 ausente — com dica de instalação),
  toggle habilitar, remover.
- No painel de contexto da conversa: seção "Ferramentas ativas" (herança do projeto +
  sobrescrita da thread, como skills).
- Tool calls na conversa: já renderizados hoje (componentes existentes); adicionar o
  ícone/nome da ferramenta do manifesto.

## 7. Plano de implementação (fases)

0. **Spike Pi (obrigatório):** API de extensões — declarar tool dinâmica com schema e
   executar subprocess. Protótipo com uma ferramenta `hash_arquivo`. *(1–2 dias.)*
1. **Fase 1 — motor:** contrato `ToolPackage` + manifesto + instalação por pasta +
   extensão-shim + registro por sessão + validação de argumentos. Sem UI de gates novos
   (apenas ferramentas `workspace_read`).
2. **Fase 2 — gestão:** aba Ferramentas na UI + habilitação por projeto/thread +
   diagnóstico de requisitos.
3. **Fase 3 — gates e origens:** gates de escrita/rede + instalação via Git/npm + hash e
   selo de origem.
4. **Fase 4 — biblioteca inicial:** empacotar 3–4 ferramentas periciais de referência
   (`ocr_documento`, `hash_arquivo`, `extrair_entidades`, `converter_docx_pdf`) como
   exemplos vivos e material de demonstração.

## 8. Critérios de aceite

- Instalar ferramenta por pasta → aparece na aba, requisitos checados, modelo consegue
  invocá-la em turno agêntico e o resultado volta à conversa como tool call.
- Ferramenta desabilitada na thread → modelo não a vê (não aparece no registro da sessão).
- Argumento inválido (schema) → ferramenta não executa; modelo recebe erro estruturado.
- Ferramenta com `network: true` → gate aparece antes da primeira execução na sessão.
- Caminho fora do workspace → execução bloqueada e auditada.
- Python ausente para ferramenta Python → mensagem acionável, sem crash (RF-020).

## 9. Questões em aberto — decisões do detalhamento (2026-07-04)

1. ~~Resultado do spike~~ → **GO**; ver `spike-f7-pi-extensions.md`. Extensões carregam de
   `$PI_CODING_AGENT_DIR/extensions`, `registerTool` aceita JSON Schema cru com validação
   pré-`execute`, subprocess + stdin JSON funciona, `--no-tools` suprime tools de extensão.
   ⚠️ Factory que lança **trava** o Pi em `--print` — o shim embrulha tudo em try/catch.
2. ~~ToolPackage vs SkillPackage~~ → **contrato próprio `ToolPackage`** (decidido com o usuário).
3. Ferramentas embutidas do harness (F4): **em aberto** — decidir no detalhamento do F4.
4. ~~`http` no enum~~ → **sim, reservado**: aceito pelo manifesto, filtrado do registro em runtime.
5. ~~Assinatura~~ → **`unsigned` no piloto**, como skills; hash/selo de origem ficam na Fase 3.
6. ~~Limites de recursos~~ → **adiado para a sandbox (RF-014)**; hoje há apenas
   `timeout_seconds` (máx. 600) com SIGKILL.

## 10. Notas de implementação (Fases 0–2)

- **Contratos** (`packages/contracts`): `ToolManifest*`, `ToolPackage`, `ToolInstallResult`,
  `ToolRequirementsResult`, `ToolRegistryEntry`/`ToolRegistryFile` (protocolo harness↔shim),
  `parseToolManifest`. O manifesto ganhou `execution.path_arguments` — declara quais
  parâmetros são caminhos do workspace, base do bloqueio fora-do-workspace.
- **Motor** (`packages/project-store`): `json-store.ts` (instalação por pasta com validação
  prévia do manifesto, `toolOverrides`, `resolveSessionTools`) e `tool-requirements.ts`
  (diagnóstico RF-020, nunca lança). Ferramentas vivem em `~/.pleiades/pi-home/agent/tools/`.
- **Shim** (`apps/desktop/src/main/pleiadesToolsExtension.ts`, gravado por
  `piToolsShim.ts#ensureToolsExtension`): registro por sessão em
  `tool-registries/<session_id>.json`, caminho via env `PLEIADES_TOOLS_REGISTRY` no spawn —
  sempre regravado por turno (mesmo vazio), evitando corrida entre sessões concorrentes e
  ressurreição de ferramentas desabilitadas. Subprocess com env mínimo (PATH/HOME/LANG/TMPDIR),
  stderr→`onUpdate` (vira `tool_execution_update` na UI), timeout com SIGKILL, saída `json`
  validada. Tools são **escopadas a projeto** nesta rodada (turnos standalone não as veem).
- **UI**: view "Skills & Ferramentas" com abas; `ToolCard` com selos de permissão e
  diagnóstico de requisitos; `ToolsTab` do painel de contexto com herança projeto/thread
  (tools nativas do Pi viram seção colapsada).
- **Testes**: `npm test` (vitest) cobre `parseToolManifest` e `checkToolRequirements`;
  E2E manual validado com `docs/examples/tools/hash_arquivo/` (fixture viva) nos caminhos
  OpenRouter e Ollama, incluindo o bloqueio de `../fora.txt`.
