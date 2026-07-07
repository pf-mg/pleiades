# Integração Git no pleiades-harness — Análise e Plano

**Status:** proposta para discussão · **Data:** 2026-07-07

## 1. Objetivo

Garantir que projetos de programação e análise de dados tenham histórico recuperável: cada par
pergunta/resposta que altera arquivos deve poder ser commitado automaticamente. Escopo desta fase:

- Inicializar repositório de verdade (botão hoje é decorativo).
- Commit automático ao final de cada turno do agente (ou após aprovação de diff), conforme política do projeto.
- Autenticação com remotes (GitHub/GitLab) via token, para fetch/push.
- Detecção de "repo à frente do projeto" (remote ahead → sugerir pull).
- **Fora de escopo:** cliente git completo (staging seletivo, branches, merge, histórico navegável, resolução de conflitos).

## 2. Estado atual (diagnóstico)

| Peça | Onde | Situação |
|---|---|---|
| Leitura de estado git | `packages/project-store/src/git.ts` → `getGitState()` | **Funciona.** Lê branch, remotes, status, último commit via CLI `git`. |
| Função `commit()` | `packages/project-store/src/git.ts:68` | Implementada (`git add -A` + `git commit`), **mas nunca chamada por ninguém**. |
| IPC exposto | `apps/desktop/src/main/index.ts` / `contracts` | Só `getGitState`. Não existe `initRepo`, `commit`, `fetch`, `pull` ou `push` na ponte. |
| Aba Git (painel direito) | `ContextPanel.tsx` → `GitTab` | Somente leitura. Botões **"Inicializar repositório"** e **"Revisar e commitar"** não têm `onClick` — confirmado: não funcionam. |
| Checkbox "Commit automático após aprovação" | `NewProjectModal.tsx` → `git_policy` | O valor (`auto_on_approval`/`manual`) é salvo no projeto (`json-store.ts`), **mas nenhum código lê `git_policy` depois disso**. Hoje não faz nada. Além disso, `getGitState()` devolve `commit_policy: 'manual'` fixo, então a aba Git mostra a política errada. |
| Autenticação | — | Inexistente. Operações de rede falhariam salvo credencial já configurada no sistema do usuário. |
| Contratos | `packages/contracts/src/index.ts` | Já preveem `git_policy: 'manual' \| 'auto_on_approval' \| 'off'`, permission kind `git_push`, e o comentário de projeto (§15.4A) exige confirmação explícita para push/rebase/reset. |

**Resumo:** existe uma fundação read-only correta e contratos bem desenhados; falta toda a camada de escrita (init/commit), o fio da política de auto-commit, rede (fetch/pull/push) e credenciais.

## 3. Decisões de design propostas

1. **Continuar usando o CLI `git`** (como `git.ts` já faz), em vez de `isomorphic-git`/`nodegit`. Zero dependência nova, comportamento idêntico ao git do usuário, respeita `.gitignore`, hooks e config global. Requisito: git instalado (já é pré-requisito implícito; detectar e avisar na aba Git se ausente).
2. **Auto-commit por turno, não por escrita** *(decidido em 2026-07-07)*. Um commit ao final de cada turno (par pergunta/resposta) que deixou a árvore suja. Gatilho no fim do turno (`agent_end` em `piHarness.ts`), condicionado a árvore suja + política do projeto.
   - **Exceção — rotinas** *(implementado)*: a rotina tem o campo `git_granularity` (`end_of_run` padrão | `per_file`), escolhido no editor da rotina (o seletor só aparece quando o projeto tem `git_policy = auto_on_approval`). Durante a execução do lote, o auto-commit por turno é suprimido nas sessões dos itens; o commit acontece por arquivo processado ou uma única vez ao final, com trailer `Pleiades-Run` para mapear commit ↔ execução.
3. **Semântica da política** (`git_policy`):
   - `manual` — nada automático (padrão atual).
   - `auto_on_approval` — auto-commit ao final de cada turno que alterou arquivos. (Se/quando o fluxo de aprovação de diffs §13A estiver ativo, o commit acontece só após a aprovação; enquanto o fluxo é auto-write, "fim do turno" é a aprovação implícita.)
   - `off` — aba Git esconde ações de escrita.
   - Discutir: renomear o rótulo do checkbox para "Commit automático a cada resposta" para refletir o comportamento real.
4. **Mensagem de commit padronizada** *(revisado em 2026-07-07: usar a pergunta como assunto se mostrou ruim na prática)*: assunto = `pleiades: <resumo determinístico dos arquivos alterados>` (1 arquivo → nome; até 3 → lista; mais → "a, b e mais N arquivo(s)"; sem chamada extra ao modelo); corpo = `Tarefa: <pergunta/rotina truncada>` + trailers `Pleiades-Session`/`Pleiades-Message` (turnos) ou `Pleiades-Run` (rotinas), permitindo mapear commit ↔ conversa/execução.
5. **Autenticação por token (PAT), não OAuth, nesta fase** *(decidido em 2026-07-07: com suporte a self-hosted)*. Em vez de campos fixos para github.com/gitlab.com, um **mapa host → token** em Configurações (ex.: `github.com`, `gitlab.com`, `git.orgao.gov.br`), cada entrada com host, tipo (github/gitlab — define o username do credential helper) e token. O host do remote do projeto é casado contra esse mapa. Tokens armazenados junto aos demais segredos (mesmo mecanismo de `setProviderKey`/settings, com alvo futuro no keychain do SO, como já documentado em `settings.ts`). Injeção no git **sem gravar token em disco nem em remote URL**, via variável de ambiente + credential helper efêmero: `git -c credential.helper='!f() { echo username=x-access-token; echo password=$PLEIADES_GIT_TOKEN; }; f' fetch ...`. Fallback natural: se o usuário já tem SSH/credential manager configurado, funciona sem token.
6. **Nunca push/rebase/reset automáticos** (mantém §15.4A). Push só por botão com confirmação; fica para fase 3 e usa o permission kind `git_push` já existente.
7. **Detecção de pull necessário** *(intervalo decidido em 2026-07-07)*: `git fetch` ao abrir o projeto e a cada **5 minutos** enquanto o app estiver em foco e o projeto tiver remote configurado (independente da aba Git estar aberta, para o aviso aparecer proativamente); pausar quando a janela perde o foco + `git rev-list --left-right --count HEAD...@{upstream}` para ahead/behind. Exibir aviso "remoto à frente (N commits) — pull recomendado" na aba Git. Pull real: botão com confirmação, só fast-forward (`git pull --ff-only`); se não for possível, instruir o usuário (sem tentar merge automático nesta fase).

## 4. Plano de implementação

### Fase 1 — Fundação de escrita local (init + commit + política funcionando)

1. **`project-store/src/git.ts`**
   - `initRepo(root)` — `git init` + commit inicial opcional; criar `.gitignore` sensato se ausente (ex.: `node_modules/`, artefatos do harness).
   - `getGitState()` passa a receber/retornar a política real do projeto (`auto_commit_enabled`, `commit_policy` derivados de `project.git_policy`) e ahead/behind (0 quando sem upstream).
   - `hasChanges(root)` e ajuste de `commit()` para retornar hash + contagem de arquivos.
2. **Contratos + IPC** (`contracts`, `main/index.ts`, preload, `realBackend.ts`): `gitInit(projectId)`, `gitCommit(projectId, message?)`.
3. **Fio do auto-commit:** em `piHarness.ts`, no `agent_end` de cada turno, se `project.git_policy === 'auto_on_approval'` e árvore suja → `commit()` com mensagem padronizada; logar no process log ("commit automático abc1234, 3 arquivos"). Erros de commit não podem quebrar o turno (log + aviso na aba Git).
4. **Edição de `git_policy` em projetos existentes** *(decidido em 2026-07-07)*: expor o toggle da política nas configurações do projeto (hoje só existe no `NewProjectModal`), persistindo via `updateProject`; a aba Git reflete a mudança imediatamente.
5. **UI:** ligar os botões da aba Git (`Inicializar repositório` → `gitInit`; `Revisar e commitar` → por ora commit direto com mensagem gerada, sem tela de revisão); mostrar política real; refresh do estado após cada turno.

### Fase 2 — Remotes: autenticação, fetch e detecção de pull

5. **Settings:** mapa host → token (github.com, gitlab.com e hosts self-hosted; secrets, mesmos moldes de provider keys); status "configurado/não configurado" por host na UI, nunca ecoar o valor.
6. **`git.ts`:** `fetch(root)`, `getAheadBehind(root)` com o credential helper efêmero (item 3.5); casar host do remote contra o mapa de tokens.
7. **Aba Git:** indicador ahead/behind + aviso de pull recomendado; botão "Atualizar (pull --ff-only)" com confirmação; mensagens claras de erro de auth (token inválido/ausente).
8. **Fetch automático leve:** ao carregar o projeto e em intervalo com a aba visível; nunca bloquear a UI.

### Fase 3 — Push assistido (posterior, quando quisermos)

9. Botão "Enviar (push)" com gate de permissão `git_push` já previsto nos contratos; publicar branch atual, sem force.

## 5. Riscos e pontos de atenção

- **Repos grandes / arquivos binários:** `git add -A` a cada turno pode inchar o repo (dados de análise). Mitigação: `.gitignore` inicial + futuro limite de tamanho com aviso ("arquivo de 200 MB não commitado").
- **Concorrência:** duas sessões no mesmo projeto terminando turnos juntas → serializar commits por projeto (mutex simples no main process).
- **Identidade git ausente** (`user.name`/`user.email` não configurados): commit falha. Detectar e usar `-c user.name=... -c user.email=...` com identidade padrão "PLEIADES" configurável, ou pedir ao usuário na primeira vez.
- **Segurança do token:** nunca em argv visível (`ps`), nunca em URL de remote, nunca em logs; somente via env var no processo filho.
- **Pasta que é subdiretório de um repo maior:** `getGitState` já resolve o repo root real; auto-commit num repo "de fora" pode surpreender — exibir claramente o `repo_root` na aba Git e, se `repo_root ≠ root_path`, exigir opt-in explícito para auto-commit.

## 6. Questões em aberto (para discutirmos)

1. ~~Granularidade do commit~~ **Decidido:** commit ao final de cada turno (quando a árvore está suja); em rotinas, o usuário escolhe entre commit único ao final ou commit por arquivo alterado (§3.2).
2. ~~Mensagem de commit~~ **Decidido:** resumo da pergunta do usuário basta (sem chamada extra ao modelo).
3. O rótulo do checkbox muda para "Commit automático a cada resposta"? ~~Projetos existentes~~ **Decidido:** haverá toggle de `git_policy` nas configurações do projeto (Fase 1, item 4).
4. ~~Fetch automático~~ **Decidido:** 5 minutos com app em foco, independente da aba Git; pausa quando a janela perde o foco (§3.7).
5. ~~Tokens~~ **Decidido:** mapa host → token com suporte a self-hosted (GitLab interno do órgão) (§3.5).
6. ~~Rotinas~~ **Decidido:** a granularidade de commit é definida na criação da rotina (padrão editável depois).
