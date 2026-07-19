# Estudo — Skills e ferramentas em conversas avulsas

Data: 2026-07-19. Objetivo: mapear por que conversas avulsas (sem projeto) não têm skills
nem ferramentas hoje, e levantar as decisões necessárias para habilitá-las.

## 1. Como está hoje

### 1.1 Roteamento por tipo de sessão (`realBackend.ts:runInference`, ~linha 738)

| Sessão | Rota | Ferramentas | Skills |
| --- | --- | --- | --- |
| Com projeto | Sempre Pi (`pi.run` com `project`) | Sim — registro F7 + F4 + gates | Sim — `--skill` da persona |
| Avulsa, `pi_provider` | Pi, mas com `--no-tools --no-context-files` | Não | Flags `--skill` até são passadas, mas inócuas com `--no-tools` |
| Avulsa, `local_only` (Ollama/LM Studio) | Chamada direta de chat streaming | Não (não há loop agêntico) | Não |
| Avulsa, `pleiades_server` | Chat direto no server | Não | Não |

Pontos exatos no código:

- `piHarness.ts:piArgs` (linha ~511): `if (!projectScoped) args.push('--no-tools', '--no-context-files')` — é o corte principal.
- `piHarness.ts:run` (linha ~218): todo o aparato de ferramentas está dentro de `if (project)`:
  - `PLEIADES_TOOLS_REGISTRY` (registro por sessão, regravado a cada turno);
  - gates de aprovação write/network (`PLEIADES_TOOL_APPROVALS_DIR` + `ToolApprovalWatcher`);
  - envs de análise F4 (`PLEIADES_ANALYSIS_DB`, DuckDB, limites);
  - segredos de ferramenta (`PLEIADES_TOOL_<NOME>_<CAMPO>`) e `PLEIADES_OPENROUTER_API_KEY`.
- `realBackend.ts` (linha ~767): `resolveToolsForSession(session, project.project_id)` só é
  chamado no ramo com projeto — e a assinatura exige `projectId` (fontes de dados F4 são por projeto).
- Avulsa `pi_provider` (linha ~799): `pi.run(..., null, messageId, ..., piPersona)` — sem o 7º
  argumento `tools`.
- Cwd avulso: `~/.pleiades/pi-standalone` compartilhado entre todas as conversas avulsas
  (`piHarness.ts:standaloneCwd`, também usado para imagens coladas em `realBackend.ts:155`).

### 1.2 Estado e UI

- `session.enabled_tool_ids`/`enabled_skill_ids` existem em TODA sessão (semeados de
  `project?.default_*` + `persona?.enabled_*` em `json-store.ts:323` — em avulsa, só da persona).
  Ou seja, o modelo de dados já suporta; é o runtime e a UI que ignoram.
- O painel Recursos (toggles de ferramentas/skills por sessão) vive no `ContextPanel`, que só é
  renderizado com projeto (`Conversation.tsx:470`). Conversa avulsa não tem NENHUMA UI para
  habilitar recursos.
- Skills de persona (`personaSkillDirs`) são globais (install_path em pacotes), não dependem de
  projeto — já são computadas e enviadas mesmo em avulsa, mas anuladas pelo `--no-tools`.
- Pré-flight de prompt injection de anexos (F8) também é `if (project)` — hoje irrelevante em
  avulsa porque não há workspace para mencionar `@arquivo`, mas vira ponto de atenção se
  ferramentas passarem a ler/escrever no cwd avulso.

## 2. O que precisa mudar (por camada)

1. **piArgs**: deixar de forçar `--no-tools` quando a sessão avulsa tiver ferramentas/skills
   habilitadas. Provavelmente manter `--no-context-files` (não há AGENTS.md relevante no cwd
   avulso) e manter `--no-skills` + `--skill <dir>` explícitos (mesmo padrão da persona) para não
   descobrir skills do disco por acidente.
2. **pi.run**: extrair do `if (project)` a parte independente de projeto — registro de ferramentas
   F7, gates de aprovação write/network, segredos e chave OpenRouter. Deixar dentro do `if` apenas
   o que é intrinsecamente de projeto (F4/DuckDB/fontes de dados).
3. **resolveToolsForSession**: criar variante sem `projectId` (sem system tools F4, só pacotes do
   usuário via `store.resolveSessionTools`), ou tornar o parâmetro opcional.
4. **runInference**: no ramo avulso `pi_provider`, passar as ferramentas resolvidas. Decidir o que
   fazer com `local_only` e `pleiades_server` (ver decisões abaixo).
5. **UI**: dar à conversa avulsa um lugar para ligar/desligar recursos — versão enxuta do
   `RecursosTab` (sem abas Arquivos/Git/Dados) ou um popover no composer.
6. **Sandbox/cwd**: hoje o guard de caminhos (`realBackend.ts:225`) valida tool calls contra
   raízes de projetos. Em avulsa, ferramentas com `workspace_write` escreveriam no cwd
   compartilhado `~/.pleiades/pi-standalone` — decidir o boundary.

## 3. Decisões (fechadas em 2026-07-19, implementadas na fase 1)

- **D1**: rotear TODA conversa avulsa pelo Pi quando a rota tem provedor lá (`pi_provider`,
  `local_only` via `ollama/<model>`, `pleiades_server`). Degradação honesta: LM Studio (sem
  provedor no Pi) e Pi indisponível caem no chat direto, sem ferramentas.
- **D2**: cwd por sessão em `~/.pleiades/pi-standalone/<session_id>`; imagens coladas migram
  junto, com fallback de leitura na raiz antiga compartilhada.
- **D3**: ferramentas de análise (F4) ficam fora das avulsas.
- **D4/D5**: tudo desligado por padrão; opt-in por sessão no painel Recursos (agora visível em
  avulsas). Skills da sessão (`enabled_skill_ids`) passaram a valer no turno (união com as da
  persona) — antes o toggle da UI era ignorado pelo backend.
- **D6**: `PI_UNTRUSTED_CONTENT_INSTRUCTION` entra também quando a avulsa tem ferramentas no turno.
- Extra de segurança: em avulsa o Pi roda com allowlist `--tools` (só as ferramentas F7
  habilitadas + `read` quando há skills) — as tools nativas bash/write/edit NÃO entram; e
  `--no-skills` sem skills explícitas (nada de descoberta do disco).

## 3-bis. Decisões em aberto (histórico do estudo)

**D1 — Escopo de rotas.** Habilitar ferramentas só na rota `pi_provider` (mínimo esforço), ou
rotear TODA conversa avulsa pelo Pi (Pi já fala `ollama/<model>`), unificando o caminho e dando
ferramentas também a modelos locais? A segunda opção elimina o caminho de chat direto (menos
código), mas muda latência/streaming do caso local e cria dependência dura do runtime Pi.
Sugestão: fase 1 só `pi_provider`; fase 2 avaliar migrar `local_only`.

**D2 — Workspace da conversa avulsa.** Manter cwd compartilhado (`pi-standalone`) ou criar um
diretório por sessão (`~/.pleiades/pi-standalone/<session_id>`)? Por sessão é mais seguro
(isolamento entre conversas, limpeza junto com a sessão) e alinha com o guard de escrita.
Sugestão: por sessão, com o gate `workspace_write` pedindo aprovação como hoje.

**D3 — Ferramentas de análise (F4).** Ficam fora da avulsa (fontes de dados são por projeto)?
Sugestão: fora nesta etapa; quem quer análise cria projeto. Evita inventar um "projeto fantasma".

**D4 — Semente de `enabled_tool_ids`.** Avulsa sem persona nasce com tudo desligado. Ok como
default (opt-in via UI), ou ter um default global em Ajustes ("ferramentas padrão de conversas
avulsas")? Sugestão: opt-in por sessão primeiro; default global se houver demanda.

**D5 — Skills sem persona.** Hoje skills só entram via persona. Expor toggle de skills por sessão
avulsa (o campo `enabled_skill_ids` já existe) usando `--no-skills` + `--skill` com os
install_paths dos pacotes habilitados? Sugestão: sim, no mesmo painel de recursos da D5/UI.

**D6 — Prompt injection.** Se ferramentas de rede rodarem em avulsa (ex.: buscar notas do
Obsidian, baixar conteúdo), o retorno entra sem o wrap de conteúdo não confiável usado nos anexos
de projeto. Avaliar aplicar `PI_UNTRUSTED_CONTENT_INSTRUCTION` também em avulsa quando houver
ferramentas no turno.

## 4. Esboço de implementação (fase 1)

1. `piArgs(session, input, opts)` — trocar o boolean `projectScoped` por opções explícitas
   `{ tools: boolean, contextFiles: boolean, skillDirs: string[] }`.
2. `pi.run` — mover registro F7/gates/segredos para fora do `if (project)`; cwd por sessão em
   avulsa (D2).
3. `realBackend` — `resolveToolsForSession` com projeto opcional; ramo `pi_provider` avulso passa
   `tools` e skillDirs (persona ∪ sessão).
4. UI — painel de recursos enxuto na conversa avulsa (reuso do `RecursosTab`/toggles do
   `ContextPanel`).
5. Testes: typecheck de apps/desktop; smoke com ferramenta simples (ex.: `hash_arquivo`) numa
   avulsa `pi_provider`; verificar que ferramenta desabilitada não ressuscita (registro regravado
   vazio).

## 5. Análise — anexar arquivos (via navegador de arquivos) em conversas avulsas

Complexidade geral: **baixa–média**. O cwd por sessão (D2) já criou o sandbox necessário:
o mecanismo "arquivo no dir da sessão → `@caminho` → Pi lê do disco" é o mesmo das imagens
coladas (F11), que já funciona em avulsas.

Sem mudança: `FileMention` (relativo ao dir da sessão), rota Pi (`piArgs` + file-processor,
inclusive multimodal), e o padrão de diálogo nativo (`pleiades:select-directory`).

A construir:
1. IPC `select-file` + `importStandaloneFile(sessionId, absPath)` — **copia** para
   `<session_dir>/attachments/`, valida tamanho/colisão, audita (padrão `savePastedImage`).
2. Composer: em avulsa o "+" abre o diálogo do SO (não há workspace para autocomplete);
   opcional: "@" listar os arquivos já importados da sessão.
3. F8 pré-flight: generalizar `preflightAttachments` (root = dir da sessão, secrecy default).
4. Rotas diretas de fallback: `buildTurns` ler anexos do dir da sessão; BLOQUEAR binários
   (docx/pdf) nessas rotas com aviso — `readMention` é UTF-8 e viraria lixo no prompt.
5. Higiene (opcional): `deleteSession` apagar o dir por sessão (também vale para imagens).

Decisão de design: **copiar, não referenciar** o arquivo original — referência absoluta
quebraria o path-guard/workspace_root e criaria conversas apontando para arquivos móveis.
Custo: disco duplicado, mitigado por teto de tamanho (ex.: 10–20 MB).

### 5.1 Implementado (2026-07-19)

Anexos em avulsas: IPC `pleiades:select-files` (diálogo nativo, multi-seleção) + método
`importAttachedFiles(sessionId, absolutePaths)` no backend — copia para
`<session_dir>/attachments/` (teto 20 MB/arquivo, nome sanitizado, colisão com sufixo,
auditoria `attachment.import`) e devolve `FileMention` com `attach: true`. Composer: botão
"+" em avulsa abre o diálogo do SO (visível só com a bridge nativa; oculto no preview web).
Pré-flight F8 e `buildTurns` generalizados para root = dir da sessão; nas rotas diretas de
fallback, anexo binário (NUL byte) vira aviso em vez de lixo no prompt. `deleteSession`
agora apaga o dir por sessão da avulsa (anexos + imagens coladas).
