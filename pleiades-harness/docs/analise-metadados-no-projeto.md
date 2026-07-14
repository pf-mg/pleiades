# Análise — metadados de projeto dentro da pasta do projeto (`.pleiades/`)

**Status:** análise registrada em 2026-07-14 — aguardando decisão de produto; sem
implementação iniciada
**Motivação:** trabalhar no mesmo projeto em máquinas diferentes via serviços de
sincronização (Dropbox, OneDrive, Google Drive etc.), levando junto configurações,
system prompt, conversas e auditoria
**Requisitos relacionados:** §9.4 (armazenamento local), §15.2 (dados), §15.6 (perfis
de sigilo), RF-010 (projetos como pastas), RF-020 (persistência durável)
**Documentos relacionados:** `feature-f11-colar-imagem-clipboard.md` (precedente do
`.pleiades/` no projeto), `feature-f9-exportacao-importacao-de-recursos.md`,
`feature-f8-prompt-injection.md`, `../../docs/desktop-harness-requirements-v3b.md`

---

## 1. A pergunta

Hoje **todos** os metadados vivem num único arquivo global por usuário
(`~/.pleiades/store.json`, classe `JsonStore` em
`packages/project-store/src/json-store.ts`). A proposta é mover os metadados **de
projeto** — configurações/políticas, system prompt (instruções), conversas e
auditoria — para dentro da pasta do projeto (ex.: um diretório oculto
`.pleiades/`), de modo que sincronizar a pasta sincronize também o "estado PLEIADES"
do caso.

**Veredicto antecipado:** viável e alinhado à filosofia "projetos como pastas"
(RF-010), com ganhos reais de portabilidade e autocontenção do caso. Mas exige
(a) particionar o store entre global e por-projeto, (b) trocar o formato
"um JSON monolítico reescrito a cada mensagem" por arquivos pequenos com escrita
atômica, e (c) tratar três riscos de preceito: sigilo (nuvem de terceiros), fronteira
do workspace (o agente poderia ler/editar a própria governança) e integridade da
auditoria. Recomenda-se **opt-in por projeto**, nunca padrão silencioso.

## 2. Estado atual (inventário: o que vive onde)

| Dado | Onde vive hoje | Escopo real |
|---|---|---|
| Projetos (políticas, sigilo, perfis) | `~/.pleiades/store.json` | por projeto |
| Sessões + mensagens (com `project_id`) | `store.json` | por projeto |
| Sessões avulsas (`project_id: null`) | `store.json` | global |
| Auditoria (lista única, teto 500) | `store.json` | misto (eventos de projeto e de máquina) |
| Personas, templates de prompt | `store.json` | global |
| Rotinas F6 + batch runs | `store.json` | por projeto (têm `project_id`) |
| Fontes de dados F4, bundles F3 | `store.json` | por projeto (metadados; views no DuckDB) |
| Overrides de skills/ferramentas | `store.json` | global (máquina) |
| Settings + segredos (MVP) | `~/.pleiades/settings.json` | máquina |
| Skills/ferramentas do Pi embutido | `~/.pleiades/pi-home/agent/{skills,tools}` | máquina |
| Estado interno de sessão do Pi | `~/.pleiades/pi-sessions/<session_id>/` | máquina |
| DuckDB por projeto | `~/.pleiades/analysis/<projeto>.duckdb` | por projeto, **derivável** |
| Imagens coladas (F11) | **`<projeto>/.pleiades/pasted-images/`** | por projeto — precedente já existente |

Dois fatos estruturais importam para a análise:

1. **Já existe `.pleiades/` dentro do projeto** (F11). O conceito de "área do harness
   na pasta do caso" não é novo — a mudança o estende de imagens coladas para
   metadados.
2. **Cada `appendMessage` reescreve o `store.json` inteiro** (`persist()` faz
   `writeFileSync` do estado completo). Isso já é um problema latente de performance
   e seria fatal sob sync: qualquer alteração em qualquer conversa de qualquer
   projeto tocaria o mesmo arquivo, maximizando conflitos.

## 3. Partição proposta: o que vai, o que fica

**Vai para `<projeto>/.pleiades/meta/`** (novo subdiretório, irmão de `pasted-images/`):

- `project.json` — o registro `Project` (políticas, sigilo, perfis, instruções/system
  prompt do projeto), incluindo o `project_id` (a identidade passa a viajar com a pasta).
- `sessions/<session_id>.json` — uma conversa por arquivo (sessão + mensagens).
- `audit.jsonl` — eventos de auditoria **do projeto**, append-only.
- `knowledge.json`, `data-sources.json`, `routines.json` — metadados F3/F4/F6.

**Fica global (`~/.pleiades/`)**:

- Sessões avulsas, personas, templates, skills/ferramentas e seus overrides,
  settings, segredos (cofre — **jamais** na pasta do projeto), eventos de auditoria
  de máquina (registro de nodo, inventário de modelos).
- `root_path` deixa de morar só no `Project` e vira um **mapeamento local**
  `project_id → caminho nesta máquina` (o caminho difere entre máquinas:
  `~/Casos/...` vs `D:\Dropbox\Casos\...`). O `project.json` não deve conter
  caminhos absolutos.
- Caches deriváveis continuam locais: DuckDB (reconstrói-se das fontes),
  `pi-sessions/` (ver §5.4).

**Nunca sai da máquina:** Node Token, Application API Key, segredos de ferramentas,
`settings.json`. Um projeto sincronizado não pode carregar credenciais.

## 4. Complexidade técnica

### 4.1 Refactor do store — moderada, bem contida

O `JsonStore` é usado apenas pelo main process e tem superfície estável (a mesma do
mock `ProjectStore` para `preview:web`). A mudança é interna: dividir `Persisted` em
`GlobalState` + `ProjectState` e fazer o `JsonStore` compor os dois na leitura. A
superfície pública (e portanto IPC, preload, renderer) **não muda** — este é o maior
redutor de risco. Os contratos zod de `@pleiades/contracts` já validam as entidades;
falta só um schema para o arquivo `project.json` versionado (`version: 1`).

Pontos de atenção:

- **Escrita atômica obrigatória**: `writeFileSync(tmp)` + `renameSync` (mesmo padrão
  já usado no staging de ferramentas F7). Clientes de sync fazem upload de arquivos
  no meio da escrita; rename atômico evita que a outra máquina leia JSON truncado.
- **Granularidade**: um arquivo por sessão reduz o raio de conflito (duas máquinas
  editando conversas diferentes não colidem) e elimina a reescrita monolítica.
  Efeito colateral positivo: `appendMessage` passa a reescrever ~KBs, não o store
  inteiro.
- **Auditoria em JSONL append-only**: appends são o caso mais benigno para sync e
  permitem, no futuro, encadeamento de hash (§6.3).

### 4.2 Adoção e identidade — pequena, mas nova

Abrir uma pasta que contém `.pleiades/meta/project.json` passa a significar "adotar
projeto existente" (a identidade vem do arquivo), em vez de "criar projeto novo".
Fluxo novo na UI de criação/abertura + validação zod + mensagem clara quando o
arquivo está corrompido ou de versão futura. É exatamente o que habilita o caso de
uso multi-máquina — e de quebra resolve backup/restauração e "mover projeto de
pasta".

### 4.3 Concorrência e conflitos de sync — o custo real da feature

Serviços de sync não fazem merge: fazem *last-writer-wins* com "conflicted copy".
Cenários a tratar:

- **Mesmo projeto aberto nas duas máquinas ao mesmo tempo.** Mitigação MVP:
  lockfile advisory (`.pleiades/meta/.lock` com hostname + PID + heartbeat mtime) e
  aviso não-bloqueante na UI ("este projeto parece aberto em `notebook-arnaldo`").
  Não é infalível (locks não sincronizam instantaneamente), mas cobre o caso honesto.
- **Arquivo mudou sob os pés do app.** Um watcher (fs.watch) no `meta/` recarrega
  sessões que o usuário não está editando e sinaliza as abertas ("esta conversa foi
  atualizada em outra máquina — recarregar?").
- **Cópias de conflito** (`project (conflicted copy).json`): detectar pelo padrão de
  nome no diretório e oferecer resolução simples (manter mais recente / manter ambas
  como sessões distintas). Sem merge automático de mensagens no MVP.

Nada disso é exótico — é o mesmo playbook de apps que guardam estado em pastas
sincronizadas (Obsidian, KeePass) — mas é a maior fatia do esforço.

### 4.4 O que NÃO viaja e precisa degradar bem

- **Estado interno do Pi** (`~/.pleiades/pi-sessions/<session_id>/`): não sincroniza.
  Na outra máquina, retomar uma conversa agêntica recomeça o contexto do Pi a partir
  do histórico de mensagens do harness (que viajou). Aceitável, mas deve ser
  documentado: a "memória de trabalho" do agente não atravessa máquinas.
- **Referências a recursos globais**: sessões apontam `persona_id`,
  `enabled_skill_ids`, `enabled_tool_ids`, templates. Na máquina B esses ids podem
  não existir. Regra: degradação silenciosa e visível (chip "persona não instalada
  nesta máquina"), nunca erro fatal. F9 (exportação/importação de recursos) é a
  resposta de longo prazo para levar personas/skills junto.
- **DuckDB**: reconstruível — a máquina B refaz as views a partir de
  `data-sources.json` + arquivos do projeto (que sincronizaram juntos).

### 4.5 Tensão com o §9.4 (SQLite como alvo)

O spec aponta SQLite como alvo de produção. **SQLite em pasta de Dropbox/Drive é
receita conhecida de corrupção** (WAL + sync parcial). Esta feature portanto muda o
alvo de arquitetura: o estado por-projeto deve permanecer em arquivos JSON/JSONL
pequenos (sync-friendly); SQLite fica válido apenas para o estado global/caches
locais (índices, busca). Não é um bloqueio — é uma decisão a registrar
conscientemente, pois redireciona o §9.4.

### 4.6 Migração

Na ativação por projeto: mover as sessões daquele `project_id` do `store.json` para
a pasta, gravar `project.json`, manter backup (`store.json.bak-<data>`) e registrar
evento de auditoria. Reversível (desativar = reabsorver). Complexidade baixa; risco
baixo com backup.

**Estimativa global: moderada-alta.** O refactor do store e a migração são diretos;
adoção, watcher, lock e UX de conflito são o grosso. Em fases (§7), nenhuma etapa é
grande.

## 5. Impacto nos preceitos fundamentais

### 5.1 A favor (e não é pouco)

- **"Projetos como pastas" levado à consequência**: o caso vira um artefato
  autocontido — documentos, análises, conversas, decisões e trilha de auditoria
  juntos. Backup do caso = backup completo; arquivamento/expurgo do caso remove
  também o rastro de IA (relevante para cadeia de custódia e LGPD/retenção).
- **Soberania local**: nada disso passa a depender de servidor; continua sendo
  arquivo local do usuário, legível sem o app (JSON).
- **Auditoria junto da evidência**: a trilha do que o agente fez no caso acompanha o
  caso — hoje ela se dilui numa lista global com teto de 500 eventos, o que é
  arguivelmente **pior** para o preceito de auditabilidade do que a proposta.

### 5.2 Risco 1 — sigilo: sync de terceiros vê conteúdo de conversa

O ponto mais delicado não é técnico. Conversas contêm prompts, respostas do modelo e
trechos de arquivos citados. Numa pasta Dropbox, tudo isso sobe para nuvem de
terceiro — **independentemente da rota de inferência**. Um projeto `local_strict`
("conteúdo de arquivos não sai da máquina", §15.6) numa pasta sincronizada já vaza
os *arquivos* hoje; com a mudança, passa a vazar também o *histórico de uso da IA*.

O harness não controla onde o usuário põe a pasta — mas controla o que **ele mesmo**
grava lá. Logo:

- **Opt-in por projeto** ("Guardar metadados na pasta do projeto"), nunca default.
- Em projetos `local_strict`, a ativação exibe aviso explícito de que sincronizar a
  pasta expõe o conteúdo das conversas a serviço externo — coerente com o preceito
  de "transparência de sigilo: o usuário escolhe" (spec §princípios). A escolha é
  legítima (quem sincroniza a pasta já aceitou isso para os autos do caso); o que o
  preceito exige é que seja **informada**.

### 5.3 Risco 2 — a fronteira do workspace: o agente não pode governar a si mesmo

Este é o risco mais sutil e **inegociável**. Movendo metadados para dentro da pasta,
eles entram no perímetro que o Pi lê e escreve. Sem exclusão explícita:

- O agente poderia **ler** `audit.jsonl` e conversas de outras sessões (vazamento de
  contexto entre sessões, insumo para prompt injection F8);
- Pior: poderia **editar `project.json`** — afrouxar `write_policy`, trocar o perfil
  de sigilo, reescrever as próprias instruções. Auto-modificação de governança
  quebra o preceito central do produto (autonomia *sob* governança).

Mitigação obrigatória (condição de aceite, não melhoria):

- `.pleiades/meta/**` fica **fora** do walk do workspace, do autocomplete de
  `@`-menção e da fronteira de leitura/escrita imposta às ferramentas e ao Pi
  (deny-list no nível do enforcement de fronteira, o mesmo que hoje bloqueia
  caminhos fora do workspace — inverte-se o sinal: dentro do workspace, mas
  proibido).
- Nota: `pasted-images/` continua legível (o Pi lê a imagem por `@caminho` — F11);
  a exclusão é do `meta/`, não do `.pleiades/` inteiro. Testes de fronteira
  (`fs-workspace.test.ts`) devem cobrir os dois lados.

### 5.4 Risco 3 — Git: histórico de conversa em repositório

Projetos com `git_policy` ativa (ou usuários que rodam `git add .`) commitariam
conversas para o repositório — e histórico Git não esquece. Mitigação: ao ativar a
feature num projeto que é repo Git, o harness **acrescenta `.pleiades/` ao
`.gitignore`** (com aprovação, como toda escrita) e o selo de projeto avisa se o
`meta/` estiver rastreado. (Vale conferir se o F11 já deveria fazer isso pelas
imagens coladas — hoje aparentemente não faz.)

### 5.5 Risco 4 — integridade da auditoria

Auditoria numa pasta sincronizada e editável é mais exposta a adulteração acidental
(conflitos, restauração de versão antiga pelo serviço de sync) e deliberada. Hoje o
`store.json` global também é editável — a mudança não degrada o status quo, mas o
contexto pericial pede mais: **JSONL com encadeamento de hash** (cada evento carrega
o hash do anterior) torna adulteração *detectável* a custo quase zero, e eventos de
máquina continuam também no log global (duplo registro dos eventos de projeto é
aceitável e barato).

### 5.6 Neutro

- **Rotas de inferência, whitelists, permission gates**: intocados — a mudança é só
  de *onde* o estado repousa.
- **`preview:web`**: o mock em memória não persiste; nenhum impacto.

## 6. Alternativas consideradas (e por que não bastam)

1. **Exportar/importar pacote de projeto (F9 estendida)** — simples, sem risco de
   concorrência, mas manual: não atende "sento na outra máquina e continuo". Útil
   como degrau (o formato do bundle pode ser exatamente o conteúdo de `meta/`).
2. **Sync via Git dos metadados** — resolve merge, mas exige disciplina de
   commit/push do usuário, conflita com o §5.4 (conversa em histórico Git) e não
   cobre projetos sem repo.
3. **Servidor PLEIADES como fonte de verdade** — é a resposta "institucional", mas
   contraria a soberania local do harness standalone e exige servidor sempre
   alcançável. Fora de escopo do problema apresentado.

A proposta analisada é a única que atende o caso de uso com o modelo de confiança
atual (arquivos locais do usuário).

## 7. Fases sugeridas (se aprovado)

- **Fase 0 — fundações sem mudança de comportamento:** escrita atômica no
  `persist()` atual; separar auditoria de projeto vs máquina no modelo; testes de
  fronteira para `.pleiades/meta/` (§5.3) *antes* de existir conteúdo lá.
- **Fase 1 — espelho somente-escrita (opt-in oculto):** com a flag ativa, o harness
  *também* grava `meta/` na pasta; fonte de verdade continua o `store.json`.
  Valida formato, atomicidade e exclusão de fronteira sem risco de perda.
- **Fase 2 — fonte de verdade por projeto (opt-in na UI):** toggle nas configurações
  do projeto com os avisos do §5.2/§5.4; migração com backup; adoção de pasta na
  abertura; degradação de referências globais (§4.4).
- **Fase 3 — convivência multi-máquina:** lockfile + watcher + UX de conflito
  (§4.3); hash-chain na auditoria (§5.5).

## 8. Decisões em aberto

1. **Nome**: manter `.pleiades/` (precedente F11, um único diretório oculto por
   projeto) em vez de criar segundo artefato `.projeto_pleiades` — recomendado
   `.pleiades/meta/`. Um arquivo único é descartado pelo raio de conflito (§4.1).
2. Sessões avulsas continuam globais — ou passa a existir "mover conversa para
   projeto"? (fora de escopo desta análise, mas o formato por-arquivo facilita).
3. Retenção do `audit.jsonl` por projeto: sem teto (caso pericial favorece trilha
   completa) ou rotação por tamanho?
4. O toggle deve ser permitido em projetos `institutional_internal`, ou a
   organização pode querer vetá-lo por política central (RF-017)?
