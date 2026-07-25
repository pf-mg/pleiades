# Especificação de Requisitos: PLEIADES Desktop Harness (v3)

Data: 2026-06-24
Status: **histórico — superado pela v3b.** Mantido para registro da decisão de runtime.
A especificação canônica é `desktop-harness-requirements-v3b.md`.
Produto: substituto evolutivo do PLEIADES Node
Antecessores: `desktop-harness-requirements.md` (v1), `desktop-harness-requirements-v2.md` (v2)
Decisão de base: `desktop-harness-runtime-decision.md` (Opção B — Node/TS)

## 0. O que mudou da v2 para a v3

A v3 mantém **todas as decisões de produto e usabilidade da v2** e altera a base técnica conforme o memorando de decisão de runtime:

1. **Runtime único Node/TypeScript.** O app desktop passa a ser **Node/TS** (Electron como recomendação primária), em vez de Python + Pi-subprocesso. Embarca **um runtime** (Node) no lugar de dois.
2. **Pi nativo.** O Pi (Node/TS) integra-se no mesmo runtime do app — como subprocesso Node isolado (recomendado, por robustez) atrás do `PleiadesHarnessAdapter`, ou via SDK in-process. Acabou a ponte entre linguagens.
3. **Core PLEIADES reescrito em TS.** Registro, heartbeat, inventário de modelos, adaptador Ollama e cliente de inferência do servidor (~poucas centenas de linhas) passam a TS. O reuso de Python do v0 era pequeno.
4. **Python sai do app, fica nas bordas.** O **PLEIADES Server permanece Python** (processo separado, via HTTP) e o **código de domínio Python** (forense, parsing, hashing) roda como **ferramenta sob demanda por subprocesso** dentro da sandbox — não embarcado por padrão.
5. **Skills/extensões em TS** — nativo ao Pi (já era a realidade nos dois cenários; agora sem ponte).
6. **Empacotamento simplificado** (RF-020): um runtime embarcado; Python opcional só quando uma ferramenta/skill Python é invocada.

Tudo o mais da v2 (superfície única, três caminhos de inferência, streaming faseado, persona técnica, onboarding, UX de diff, perfis de permissão) é preservado.

## 1. Resumo executivo

O PLEIADES Desktop Harness será um aplicativo desktop **Node/TypeScript** para substituir e ampliar o papel atual do PLEIADES Node. Além de registrar a workstation como nodo de inferência, expor modelos locais e enviar resultados ao PLEIADES Server, o aplicativo oferece uma experiência interativa inspirada em Codex, Claude Code e Claude Cowork: conversas persistentes, trabalho sobre arquivos locais, execução controlada de ferramentas, agentes assistidos, políticas de permissão e roteamento entre inferência local e distribuída.

A aplicação preserva a premissa central do PLEIADES: inferência institucional governada, sigilo por padrão e uso de recursos locais ou distribuídos sem envio indevido de dados sensíveis para nuvens públicas.

## 2. Objetivos

- Substituir o PLEIADES Node headless por uma aplicação desktop operável por usuários finais e administradores locais, mantendo um **modo headless** para servidores sem display.
- Manter compatibilidade com o servidor PLEIADES atual: registro de nodo, heartbeat, whitelist local, whitelist central, execução de jobs e segregação entre Node Token e Application API Key.
- Oferecer um chatbot local avançado para modelos locais e modelos remotos disponibilizados pelo PLEIADES Server.
- Adicionar um harness agentico para trabalhar com arquivos, projetos e tarefas locais em sandbox com permissões explícitas.
- Permitir que workflows, skills e ferramentas sejam governados localmente e centralmente.
- Preservar privacidade: dados locais não saem da máquina salvo por ação, política e destino explicitamente autorizados.
- Base técnica extensível: **app e harness em Node/TS (runtime único)**; PLEIADES Server em Python via HTTP; código de domínio Python como ferramenta por subprocesso.

## 3. Não objetivos da primeira versão

- Recriar integralmente Codex, Claude Code ou Claude Cowork.
- Implementar um IDE completo.
- Exigir nuvem pública para funcionamento básico.
- Substituir o PLEIADES Server.
- Permitir execução irrestrita de comandos no sistema operacional.
- Expor arquivos locais a outros nodos por padrão.
- Implementar faturamento, RBAC corporativo completo ou auditoria imutável na primeira entrega (a arquitetura deve permitir depois).
- Entregar streaming de tokens no **caminho governado-via-servidor** no MVP (ver §10A; é fast-follow).
- Reimplementar o PLEIADES Server em Node — ele permanece Python.

## 4. Personas

Persona líder do MVP: usuário técnico/perito (4.1). As demais são atendidas, mas as decisões de densidade visual e arquitetura de informação priorizam 4.1.

### 4.1 Usuário técnico ou perito — persona líder

Conversa com modelos, analisa arquivos, gera scripts, revisa documentos e executa tarefas assistidas sem enviar dados sensíveis para serviços externos. Tolera densidade e controle fino, mas **não deve precisar de terminal nem de edição manual de configuração** para começar.

### 4.2 Operador de nodo

Verifica se a workstation está registrada, segura, ativa, quais modelos estão compartilhados e se o servidor consegue despachar inferências.

### 4.3 Administrador institucional

Governa modelos, políticas, chaves, logs, permissão de ferramentas, retenção e integração com o PLEIADES Server.

### 4.4 Desenvolvedor de workflows

Cria skills, ferramentas, prompts e automações reutilizáveis — em **TypeScript** (modelo de extensões do Pi), podendo invocar ferramentas em outras linguagens por subprocesso.

## 5. Princípios de produto

- Sigilo por padrão: conteúdo real de prompts, respostas e arquivos redigido ou não armazenado salvo configuração explícita.
- Controle local primeiro: o usuário entende, a cada mensagem, se o dado é usado localmente, enviado ao servidor PLEIADES ou passado a um provedor externo.
- Permissões visíveis, sem fadiga: fronteiras claras agrupadas em **perfis de política** (§15.5).
- Governança institucional: escolhas locais não burlam políticas centrais.
- Experiência direta e unificada: a tela inicial é uma conversa, não landing page nem seletor de modo.
- Extensibilidade pragmática: skills, ferramentas e provedores adicionáveis sem redesenhar o produto.
- Observabilidade sem vazamento.
- Honestidade de capacidade: degradação (sem Pi, sem servidor, sem streaming) é sinalizada, nunca silenciosa.

## 6. Contexto técnico atual

O PLEIADES v0 já possui:

- PLEIADES Server em FastAPI com registry, scheduler e dispatcher.
- PLEIADES Node headless em Python.
- Runtime local via Ollama.
- Registro de nodo, heartbeat e execução local via `POST /local/execute`.
- Governança por dual whitelist (aprovação central + compartilhamento local).
- Separação de credenciais: Admin API Key, Node Token e Application API Key (`pleiades-server/app/auth.py`; Node Token rejeitado para inferência).
- Padrão "Prompt Console" que cria automaticamente uma Application `node_console` com API Key própria (`pleiades-node/app/prompt_console.py`) — **a lógica de obtenção dessa chave será reimplementada em TS no desktop**.
- Política `REDACTED` por padrão.
- Verificações de segurança para Ollama local (`pleiades-node/app/ollama_security.py`) — **a reescrever em TS**.
- Ponto de integração para UI desktop em `pleiades-node/app/desktop_ui.py` (placeholder vazio — descartado; o desktop v3 é projeto Node novo).

### 6.1 Restrições do v0 que impactam a usabilidade (a corrigir)

- **Servidor não suporta streaming.** `/chat` e `/v1/chat/completions` rejeitam `stream:true` (`pleiades-server/app/main.py`); runtime Ollama usa `stream:False`. Ver §10A.
- **Inventário de modelos estático no boot.** `pleiades-node/app/headless.py` lê modelos uma vez. Ver RF-002.
- **Histórico multi-turn descartado no caminho do servidor.** `/chat` envia só a última mensagem (`pleiades-server/app/orchestrator/jobs.py`). Ver RF-004 e §10A.
- **Sem caminho de chat puramente local.** Mesmo o Prompt Console roteia pelo servidor. `local_only` (RF-017) e offline (RF-021) exigem caminho novo Pi→Ollama direto.
- **Node singleton com config no import.** O modelo multi-workspace/multi-thread exige controlador local com estado dinâmico (greenfield em TS).

### 6.2 Paridade de segurança ao reescrever em TS

O código Python v0 usa `httpx(trust_env=False)` para não vazar credenciais/proxy do ambiente em chamadas sensíveis. A reescrita em TS **deve manter paridade**: cliente HTTP (ex.: `undici`/`fetch`) configurado para **ignorar variáveis de proxy do ambiente** em chamadas a Ollama e ao servidor PLEIADES, e validações de segurança do Ollama equivalentes às de `ollama_security.py`.

## 7. Referência de harness: Pi

O Pi (`pi.dev`, `github.com/earendil-works/pi`) é um harness agentico Node/TS. Pontos confirmados relevantes:

- Pacotes `@earendil-works/pi-ai` (API multi-provedor: OpenAI, Anthropic, Google etc.), `pi-agent-core` (runtime de agente com tool calling e estado), `pi-coding-agent` (CLI), `pi-tui` (UI de terminal).
- Interfaces: **SDK Node**, **RPC mode (stdin/stdout JSONL)**, **JSON event stream / print mode com eventos estruturados**.
- Emite *agent events* em tempo real (streaming de saída e de tool calls).
- Provedores autenticados via `/login`; arquivos de instrução `AGENTS.md`/`SYSTEM.md`; extensões/skills/temas em TS; histórico em árvore.

Recomendação v3: integrar o Pi **no mesmo runtime Node**, preferencialmente como **subprocesso Node isolado via RPC JSONL** (robustez — RF-008) atrás do `PleiadesHarnessAdapter`. A integração in-process (SDK) é permitida, mas o adapter deve isolar a UI/políticas de detalhes internos instáveis do Pi.

Fontes: https://pi.dev/ , https://pi.dev/docs/latest , https://github.com/earendil-works/pi

## 8. Visão da solução

Cinco camadas, todas em Node/TS exceto onde indicado:

1. UI Desktop (Electron/web + TS): conversa unificada, sessões, arquivos, ferramentas, status, configurações.
2. Core local PLEIADES (TS): registro, heartbeat, inventário dinâmico de modelos, adaptador Ollama, cliente de inferência do servidor (Application API Key).
3. Harness agentico: Pi (subprocesso Node) atrás do `PleiadesHarnessAdapter` (TS).
4. Sandbox e permissionamento (TS, com mecanismos do SO): filesystem, comandos, rede, segredos, aprovação humana.
5. Adaptadores de inferência: Ollama/local, PLEIADES Server, provedores autenticados no Pi; futuramente llama.cpp, vLLM, LM Studio Server.

Fora do app: **PLEIADES Server (Python, via HTTP)** e **ferramentas de domínio Python (subprocesso sob demanda)**.

## 9. Stack recomendada

### 9.1 Linguagem e runtime

- **Node.js (LTS) + TypeScript** como runtime único do app e do harness.
- Cliente HTTP `undici`/`fetch` com **proxy de ambiente desabilitado** em chamadas sensíveis (§6.2).
- Validação de esquema/contratos com `zod` (ou equivalente) — paralelo ao papel do `pydantic` no servidor.
- IPC interno entre processo principal e renderer conforme o framework de UI escolhido.

### 9.2 UI desktop

- **Electron (recomendado):** Node + Chromium no mesmo pacote; terreno natural do "feel" Codex/Claude Code (que são Electron); um único runtime (Node) a gerenciar; ecossistema maduro de chat/markdown/diff/streaming.
- **Tauri (alternativa mais leve):** usa webview do SO (binário menor), mas reintroduz **toolchain Rust** no build — vai contra o objetivo de runtime único de build; considerar só se o peso do Electron for um problema concreto.
- Frontend: framework web a critério do time (React/Svelte/etc.), priorizando densidade e legibilidade (§12.3).

Recomendação v3: **Electron + TS** para o MVP.

### 9.3 Harness

- **Pi no runtime Node**, preferencialmente **subprocesso Node isolado via RPC JSONL**.
- `PleiadesHarnessAdapter` (TS): inicia/monitora/encerra o Pi; traduz mensagens, ferramentas, permissões e eventos; converte o event stream do Pi (tokens, tool calls, erros) no modelo interno PLEIADES consumido pela UI.
- Adaptador de modelo PLEIADES expõe modelos locais e distribuídos como provedores selecionáveis pelo harness.
- O app opera em **modo chat básico sem Pi** (RF-008, §10A), com capacidade reduzida sinalizada.

### 9.4 Armazenamento local

- SQLite (ex.: `better-sqlite3`) para sessões, configurações, índices locais, auditoria local e cache.
- Diretório de dados por usuário:
  - macOS/Linux: `~/.pleiades/`
  - Windows: `%APPDATA%/Pleiades/`
- Segredos no cofre do SO (keychain/Credential Manager/Secret Service) via biblioteca Node apropriada.

## 10. Requisitos funcionais

### RF-001: Registro e identidade do nodo

Prioridade: obrigatório

Registrar a workstation no PLEIADES Server usando Node Token, obter/reutilizar `node_id`, armazenar identidade local, manter compatibilidade com o fluxo atual.

Critérios de aceite:

- Configurar `PLEIADES_API_URL` e Node Token **pela UI** (não apenas arquivo/env), inclusive no primeiro uso (§12A.1).
- Estados: não configurado, registrando, ativo, degradado, desconectado, bloqueado.
- `node_id` persiste entre reinícios.
- Funciona **sem registro** em modo somente-local quando não há servidor (§12A.1, RF-021).

### RF-002: Heartbeat e inventário de modelos

Prioridade: obrigatório

Heartbeats periódicos com modelos locais detectados, modelos compartilhados e estado de segurança do runtime local.

Critérios de aceite:

- Servidor recebe heartbeats compatíveis com o contrato existente.
- UI mostra modelos locais, compartilhados e bloqueados por política.
- Usuário entende por que um modelo não está disponível.
- **Inventário dinâmico**: detecta modelos recém-instalados no Ollama sem reiniciar (refresh periódico + botão manual).

### RF-003: Governança de modelos

Prioridade: obrigatório

Aplicar dual whitelist: modelo só usado/compartilhado quando permitido localmente e aprovado centralmente, respeitando o estado seguro do nodo.

Critérios de aceite:

- Modelo local não aprovado centralmente não aparece para inferência governada.
- Modelo aprovado centralmente mas não compartilhado localmente aparece como não compartilhado.
- Mudanças de política central refletidas sem reinstalar.
- Modelos em `local_only` (Pi→Ollama) não dependem da whitelist central, mas a UI sinaliza uso local não governado (§10A, RF-017).

### RF-004: Chat (conversa unificada)

Prioridade: obrigatório

Conversa persistente com modelos locais e remotos. Sem separação "chat" vs "agente": anexar workspace + habilitar ferramentas transforma a mesma conversa em sessão agentica (§12, RF-007).

Critérios de aceite:

- Usuário escolhe modelo/provedor por thread/sessão.
- Envia mensagens e recebe respostas, com **streaming de tokens** quando o caminho suporta (§10A).
- Histórico **multi-turn real** enviado ao modelo; dono da memória por caminho em §10A.
- Sessões nomeáveis, retomáveis e excluíveis.
- Conteúdo sensível segue armazenamento e redação.

### RF-005: Chat via PLEIADES Server

Prioridade: obrigatório

Usar modelos remotos/distribuídos via PLEIADES Server com Application API Key, sem reutilizar Node Token.

Critérios de aceite:

- Inferência usa Application API Key (padrão `node_console` reutilizável; obtenção reimplementada em TS).
- Node Token nunca autoriza chat.
- UI diferencia claramente local direto, local governado e remoto/distribuído (§10A).
- No MVP, este caminho **pode não ter streaming** (§10A); UI mostra progresso adequado.

### RF-006: Seletor de provedor/modelo

Prioridade: obrigatório

Escolher por thread/sessão entre inferência local direta, via servidor PLEIADES e provedores autenticados no Pi permitidos pela política.

Critérios de aceite:

- Seletor mostra nome, origem, disponibilidade, restrições e **caminho de inferência** (local-direto / governado-servidor / provedor-Pi), incl. se transmite, se funciona offline e se a governança enxerga.
- App impede seleção de modelos bloqueados.
- Troca de modelo na thread preserva o histórico.
- Modelo selecionado fica na thread e pode sobrescrever o padrão do projeto.

### RF-007: Harness agentico (capacidades sobre a conversa)

Prioridade: obrigatório para MVP agentico

Na mesma conversa, o assistente observa arquivos permitidos, propõe edições, executa ferramentas autorizadas e mantém histórico — ativado ao anexar um workspace, não ao trocar de modo.

Critérios de aceite:

- Usuário anexa pasta de trabalho a uma conversa.
- Harness recebe só caminhos/conteúdos permitidos.
- Escritas exigem aprovação ou política explícita (RF-013, §13A).
- Comandos e rede seguem permissões da sandbox.

### RF-008: Integração com Pi

Prioridade: recomendado (motor agentico do MVP)

Integrar o Pi como subprocesso Node + RPC JSONL, com fronteira clara entre UI, políticas e runtime Pi.

Critérios de aceite:

- App inicia/monitora/encerra o processo Pi.
- Eventos de streaming, tool calls, mensagens e erros do Pi convertidos para o modelo interno PLEIADES.
- App opera **sem Pi** em chat básico (sem ferramentas/agente), sinalizando capacidade reduzida.
- Falha do Pi não derruba o Node/heartbeat nem a UI.

### RF-009: Histórico em árvore

Prioridade: desejável (pós-MVP); MVP usa lista linear

No MVP, sessões **lineares**. Árvore (voltar, ramificar, continuar) é pós-MVP, aproveitando o suporte nativo do Pi.

Critérios de aceite (quando implementado):

- UI permite visualizar e alternar ramos.
- Cada ramo preserva modelo, contexto, permissões e artefatos.
- Exportação respeita redação.

### RF-010: Workspaces locais

Prioridade: obrigatório para harness

Cadastrar pastas locais como projetos/workspaces, com permissões por pasta.

Critérios de aceite:

- Adiciona/remove workspace selecionando pasta raiz, ao estilo Codex.
- Cada workspace tem política de leitura, escrita, execução, rede, skills e inferência.
- Cada thread pertence a zero ou um workspace.
- App nunca lê arquivos fora do workspace sem permissão explícita.

### RF-011: Explorador de arquivos contextual

Prioridade: desejável

Área lateral para navegar arquivos do workspace, selecionar para contexto e revisar alterações propostas.

Critérios de aceite:

- Usuário anexa arquivos ao contexto.
- Arquivos grandes resumidos/indexados de forma controlada.
- Alterações propostas em diff antes de aplicar (§13A).

### RF-012: Ferramentas locais

Prioridade: obrigatório para harness

Ferramentas padrão com permissões configuráveis: listar, ler, buscar, aplicar patches, executar comandos permitidos, rodar testes, gerar artefatos em diretórios permitidos. **Ferramentas podem invocar código em qualquer linguagem por subprocesso** (incl. scripts Python de domínio).

Critérios de aceite:

- Cada ferramenta tem descrição, escopo, entradas, saídas e política de permissão.
- Ferramentas perigosas bloqueadas por padrão.
- UI mostra ferramenta em execução, com **log ao vivo/progresso** mesmo sem streaming de tokens (§10A, §12A.4).

### RF-013: Permission gates

Prioridade: obrigatório

Operações sensíveis passam por aprovação humana ou política preconfigurada, agrupada em **perfis** (§15.5). Sensíveis: escrita/remoção de arquivos; execução de comandos; rede; segredos; envio ao servidor; exportação de sessões.

Critérios de aceite:

- Usuário vê comando, destino, arquivos afetados e motivo antes de aprovar.
- Aprovações: uma vez, por sessão, por regra ou por **perfil de workspace confiável** (§15.5).
- App registra decisões sem armazenar conteúdo sensível indevido.

### RF-014: Sandbox local

Prioridade: obrigatório

Isolar operações agenticas conforme o SO. macOS: sandbox por processo, perfis restritos, permissão explícita de pastas, opcionalmente containers. Linux: bubblewrap, namespaces, containers. Windows: job objects, ACLs, AppContainer.

Critérios de aceite:

- Por padrão, o agente só acessa o workspace selecionado.
- Comandos não herdam segredos do ambiente salvo allowlist.
- Rede e filesystem externo bloqueáveis.
- O subprocesso Pi e os comandos por ele disparados (inclusive ferramentas Python) ficam sob a mesma sandbox.

### RF-015: Skills locais e centralizadas

Prioridade: desejável para MVP, obrigatório pós-MVP

Instalar, carregar e gerenciar skills locais e, quando autorizado, skills distribuídas pelo PLEIADES Server. Skills seguem o modelo de extensões do Pi (**TypeScript**), podendo invocar ferramentas em outras linguagens.

Critérios de aceite:

- Skills têm metadados: nome, versão, origem, permissões, hash e assinatura quando aplicável.
- Usuário instala/atualiza/desabilita/remove pacotes globais em diretório local gerenciado.
- Skills centralizadas habilitáveis/desabilitáveis por política.
- Workspaces definem conjunto padrão de skills.
- Cada thread seleciona skills, herdando ou sobrescrevendo o padrão; UI mostra herança e sobrescrita (§12A.5).
- Skills não executam código arbitrário sem permissão.

### RF-016: Templates de prompt e instruções de projeto

Prioridade: desejável

Instruções globais, por workspace e templates reutilizáveis, aproveitando `AGENTS.md`/`SYSTEM.md` do Pi.

Critérios de aceite:

- Arquivos de instrução mostrados ao usuário.
- Ativar/desativar instruções por sessão.
- App informa quais instruções influenciaram uma resposta.

### RF-017: Política de inferência por projeto e thread

Prioridade: obrigatório para harness

Definir, por projeto e por thread, quais destinos de inferência são permitidos. Os modos mapeiam para os **caminhos** da §10A.

Modos mínimos:

- `local_only`: modelos locais via runtime local (Pi→Ollama direto). Offline-capaz; fora da governança central.
- `pleiades_server_allowed`: modelos locais e remotos/distribuídos via PLEIADES Server.
- `pi_authenticated_providers_allowed`: provedores autenticados no Pi via `/login`.

Critérios de aceite:

- Cada projeto tem política de inferência padrão.
- Cada thread herda do projeto, podendo reduzir permissões sem aprovação.
- Ampliar permissão exige aprovação explícita e respeita política central.
- UI diferencia os três caminhos e implicações (streaming/offline/governança — §10A, RF-006).
- Antes de enviar conteúdo de arquivos a destino não local, mostrar destino, modelo/provedor e escopo.
- Provedores Pi via `/login` são destino externo salvo política institucional em contrário.

### RF-018: Automações locais

Prioridade: futuro

Automações (verificações periódicas, relatórios, ingestão, agendamento) com permissões explícitas.

Critérios de aceite:

- Automações têm dono, agenda, escopo, logs e pausa.
- Tarefas agendadas não ampliam permissão sem nova aprovação.

### RF-019: Observabilidade local

Prioridade: obrigatório

Status operacional: servidor, nodo, Ollama/runtime local, **processo Pi/runtime Node**, modelos, jobs, recursos, erros recentes e políticas ativas.

Critérios de aceite:

- Diagnósticos sem terminal.
- Logs técnicos exportáveis com redação.
- Erros de conectividade/política com mensagens acionáveis e **ação de recuperação** por estado (§12A.6).

### RF-020: Atualização e empacotamento

Prioridade: obrigatório para distribuição

Empacotável para macOS, Windows e Linux, com instalador, assinatura quando aplicável e estratégia de atualização.

Critérios de aceite:

- Instalação **não exige Node manual**: o runtime Node é embarcado (Electron já o inclui). **Python não é embarcado por padrão**; é exigido apenas se uma ferramenta/skill Python for usada, com detecção e mensagem acionável.
- Configurações e sessões sobrevivem a atualizações.
- Atualizações desabilitáveis/controláveis por TI.

### RF-021: Modo offline

Prioridade: obrigatório

Funcionar parcialmente sem conexão ao PLEIADES Server.

Critérios de aceite:

- Chat local (`local_only`, Pi→Ollama) continua, com streaming, sem servidor.
- App sinaliza governança central indisponível.
- Compartilhamento e inferência remota indisponíveis ou por política em cache com TTL.

## 10A. Caminhos de inferência e estratégia de streaming

Inferência não é uniforme. Três caminhos com características distintas — referência para RF-004, RF-005, RF-006 e RF-017.

| Caminho | Rota técnica | Dono da memória de conversa | Streaming no MVP | Offline | Governança central enxerga |
|---|---|---|---|---|---|
| `local_only` | Pi → Ollama direto | Pi (sessão) | **Sim** (eventos do Pi) | Sim | Não |
| `pi_authenticated_providers` | Pi → provedor externo (`/login`) | Pi (sessão) | **Sim** (eventos do Pi) | Não | Não (externo) |
| `pleiades_server_allowed` | App → PLEIADES Server → nodo | Servidor/App | **Não no MVP** (fast-follow) | Não | Sim |

Decorrências:

1. **Streaming vem de graça nos caminhos do Pi.** O Pi emite event stream; a UI só renderiza. Nenhuma mudança no servidor é necessária para streaming local/provedor. Em v3, sendo tudo Node, a tradução de eventos é in-runtime (sem ponte de linguagem).
2. **Caminho governado-via-servidor sem streaming no MVP.** O servidor rejeita `stream:true` e usa dispatch push de job único. SSE/chunked no servidor é **fast-follow (Fase 3)**. No MVP, usar indicador de progresso (e, opcional, o modo `x-pleiades-async` + polling).
3. **Sensação desigual é esperada e comunicada.** O modo local parecerá mais fluido que o governado até o SSE existir; o seletor (RF-006) sinaliza.
4. **Memória de conversa.** Nos caminhos do Pi, o Pi mantém o contexto; no caminho do servidor, o app monta e envia o histórico (corrige o descarte atual, §6.1).
5. **Sem Pi (chat básico).** O app fala com o Ollama diretamente (sem ferramentas) e segue o caminho do servidor; capacidade agentica indisponível, sinalizada.

## 11. Requisitos não funcionais

### RNF-001: Privacidade
Arquivos, prompts e respostas não vão ao servidor nem são persistidos em claro sem política explícita.

### RNF-002: Segurança
Separação entre credenciais de nodo, aplicação e administração. Segredos migram de arquivo local para cofre do SO. O subprocesso Pi recebe apenas as credenciais do caminho de inferência ativo. Paridade de segurança na reescrita TS (§6.2).

### RNF-003: Auditoria
Registrar eventos de segurança e permissões sem capturar conteúdo sensível por padrão. Eventos mínimos: registro de nodo; alteração de whitelist local; uso de Application API Key; concessão/negação de permissão; execução de ferramenta; acesso a rede; aplicação de patch; exportação de sessão; **uso de provedor externo via Pi**.

### RNF-004: Performance
UI responsiva durante inferência e tool calls; streaming inicia assim que disponível nos caminhos que suportam (§10A); indexação de workspace em background com limite de CPU/IO; iniciar/manter o subprocesso Pi não trava a UI.

### RNF-005: Robustez
Falhas em Pi, Ollama, servidor ou rede não derrubam o app. Perda do Pi degrada para chat básico, não falha total.

### RNF-006: Portabilidade
macOS, Windows e Linux; MVP pode priorizar uma plataforma piloto.

### RNF-007: Acessibilidade
Teclado, contraste adequado, temas claro/escuro, textos legíveis.

### RNF-008: Internacionalização
Inicia em português; arquitetura permite inglês e outros idiomas.

### RNF-009: Manutenibilidade
Separar UI, core PLEIADES (TS), harness (adapter do Pi), sandbox e adaptadores de runtime. O contrato do `PleiadesHarnessAdapter` (eventos Pi↔PLEIADES) é versionado e testável.

### RNF-010: Testabilidade
Contratos de modelo, permissões, sandbox, redação, integração servidor-node e tradução de eventos Pi↔PLEIADES com testes automatizados.

## 12. Requisitos de interface

### 12.1 Estrutura principal (superfície única)

Tela principal é uma **conversa**, com: barra lateral de threads/sessões e projetos/workspaces; área central de conversa (com streaming quando aplicável); painel de contexto/ferramentas/arquivos (quando há workspace); seletor de modelo/provedor com indicação de caminho; seletor de skills da thread; status discreto de nodo, servidor e processo Pi; acesso rápido a configurações. Não há "modo Chat" vs "modo Agente".

### 12.2 Áreas secundárias (não são modos da conversa)

Painel/janela secundária: Node (status do nodo); Modelos (locais, compartilhamento, política); Skills (instalação global, atualização, seleção); Atividade (jobs, logs, auditoria local); Configurações (servidor, credenciais, privacidade, sandbox, atualizações, runtime Pi/Node).

### 12.3 Estilo visual

Inspirado em Codex: calmo, focado, técnico, alta legibilidade; layout denso mas organizado; pouca ornamentação; estados por cor e ícones; tema claro/escuro nativo.

### 12.4 Estados essenciais

Nodo ativo; servidor desconectado; runtime local inseguro; **processo Pi indisponível (chat básico)**; modelo bloqueado; permissão pendente; comando em execução; diff aguardando aprovação; erro recuperável; modo offline. Ações de recuperação em §12A.6.

## 12A. Detalhamento de usabilidade e interação

### 12A.1 Primeiro uso (onboarding)

1. **Detecção de ambiente:** verifica Ollama local, runtime Pi/Node e conectividade com servidor PLEIADES.
2. **Três caminhos de entrada:** "Usar só localmente" (sem servidor; vai direto à conversa em `local_only`); "Conectar a um PLEIADES Server" (pede URL + Node Token pela UI, registra o nodo, obtém Application API Key automaticamente); "Configurar depois" (modo local + banner).
3. **Diagnóstico acionável:** sem Ollama → instrução para instalar; servidor sem resposta → mensagem clara + opção de seguir local.
4. Nenhum passo exige terminal nem edição manual de configuração.

### 12A.2 Indicação de caminho de inferência a cada mensagem

A conversa deixa visível, antes do envio e na mensagem, qual caminho será usado, com microcopy do que implica (offline? governança vê? transmite?). Antes do 1º envio de conteúdo de arquivos a destino não local, confirmação explícita (RF-017).

### 12A.3 Lista de sessões (MVP linear)

Sessões lineares: nomear, retomar, excluir, buscar. Cada sessão exibe modelo/provedor, workspace e política de inferência ativos. Árvore fica pós-MVP (RF-009).

### 12A.4 Progresso de tarefas longas e tool calls

Mesmo sem streaming de tokens (caminho do servidor), sempre mostrar progresso: estado da ferramenta, log ao vivo de tool calls (eventos do Pi), spinner/etapas para jobs do servidor. Nunca tela parada sem feedback.

### 12A.5 Seleção de skills com herança visível

Por skill: herdada do projeto (ativa por padrão), sobrescrita na thread (toggle explícito) e exigida por política (não desabilitável, com motivo em tooltip). O usuário vê o conjunto efetivo e a origem de cada item.

### 12A.6 Ações de recuperação por estado

Servidor desconectado → "Tentar reconectar"/"Continuar offline"; runtime local inseguro → "Ver diagnóstico do Ollama"; Pi indisponível → "Reiniciar harness"/"Continuar em chat básico"; modelo bloqueado → "Ver por que"/"Escolher outro"; permissão pendente → "Revisar e aprovar/negar"; diff aguardando → "Revisar alterações" (§13A); modo offline → "Reconectar quando possível".

## 13. Arquitetura proposta

```text
Desktop UI (Electron + TypeScript)
   |
   v
Local App Controller (TypeScript, Node)
   |
   +-- PLEIADES Node Core (TS)
   |      +-- registration
   |      +-- heartbeat
   |      +-- dynamic model inventory
   |      +-- local runtime adapter (Ollama, sem proxy de ambiente)
   |      +-- server inference client (Application API Key)
   |
   +-- Harness Service (TS)
   |      +-- PleiadesHarnessAdapter
   |      +-- Pi subprocess (Node) via RPC JSONL   <-- mesmo runtime, isolado
   |      +-- event translation (Pi events -> PLEIADES model)
   |      +-- session manager / context manager
   |      +-- skill/tool registry (skills TS; tools podem chamar subprocessos)
   |
   +-- Permission Service (TS)
   |      +-- policy engine (perfis de política)
   |      +-- approval UI
   |      +-- audit events
   |
   +-- Sandbox Service (TS + mecanismos do SO)
   |      +-- filesystem guard
   |      +-- command runner (inclui Pi e ferramentas Python por subprocesso)
   |      +-- network guard
   |      +-- secret guard
   |
   +-- Local Store
          +-- SQLite (better-sqlite3)
          +-- encrypted secrets/keychain
          +-- redacted logs

Fora do app (via HTTP / subprocesso):
   - PLEIADES Server (Python, FastAPI)
   - Ferramentas de domínio Python (subprocesso sob demanda, na sandbox)
```

## 13A. UX de diff e aprovação de edições

- **Visão por arquivo com diff inline**, agrupando todas as edições de uma rodada.
- **Aprovação granular:** aprovar tudo, aprovar por arquivo ou rejeitar arquivos antes de aplicar. (Por hunk é desejável, pós-MVP.)
- **Rejeição parcial** aplica só o aprovado e devolve ao agente o recusado, sem refazer tudo.
- Nada é escrito antes da aprovação (ou de política de "workspace confiável", §15.5).
- Patch aplicado gera evento de auditoria (RNF-003) sem conteúdo sensível indevido.

## 14. Contratos principais

Contratos são independentes de linguagem; em TS, modelar com `zod`/interfaces.

### 14.1 Session
`session_id`, `title`, `project_id`, `workspace_id?`, `provider`, `model`, `inference_path` (`local_only` | `pleiades_server` | `pi_provider`), `inference_policy`, `enabled_skill_ids`, `created_at`, `updated_at`, `storage_policy`, `redaction_policy`. (Removido `mode` da v1: a conversa é única.)

### 14.2 Project/Workspace
`project_id`, `workspace_id`, `name`, `root_path`, `default_provider`, `default_model`, `default_inference_policy`, `default_skill_ids`, `read_policy`, `write_policy`, `command_policy`, `network_policy`, `permission_profile` (§15.5), `allowed_tools`.

### 14.3 SkillPackage
`skill_package_id`, `name`, `version`, `origin` (`local` | `global` | `pleiades_server` | `repository`), `install_path`, `enabled`, `hash`, `signature_status`, `declared_permissions`, `installed_at`, `updated_at`.

### 14.4 ThreadSkillSelection
`session_id`, `skill_package_id`, `enabled`, `source` (`project_default` | `thread_override` | `policy_required`).

### 14.5 ToolCall
`tool_call_id`, `session_id`, `tool_name`, `arguments_redacted`, `status`, `requires_approval`, `approval_decision`, `started_at`, `finished_at`, `error_redacted`.

### 14.6 ModelEndpoint
`model_id`, `display_name`, `provider` (`local` | `pleiades_server` | `pi_authenticated_provider` | `future_provider`), `runtime` (`ollama` | `pleiades` | `llama_cpp` | `vllm` | ...), `inference_path`, `supports_streaming`, `available`, `blocked_reason`, `context_window`, `capabilities`.

### 14.7 InferencePolicy
`inference_policy_id`, `scope` (`project` | `session`), `mode` (`local_only` | `pleiades_server_allowed` | `pi_authenticated_providers_allowed`), `allowed_providers`, `allowed_model_patterns`, `requires_confirmation_for_non_local_content`, `source` (`local_user` | `project_default` | `central_policy`).

### 14.8 HarnessEvent (fronteira Pi↔PLEIADES)
Contrato versionado dos eventos traduzidos do Pi: `event_id`, `session_id`, `type` (`token` | `tool_call_start` | `tool_call_end` | `message` | `error` | `permission_request` | `done`), `payload_redacted`, `timestamp`. Este contrato é o ponto de testabilidade central do adapter (RNF-009/010).

## 15. Políticas de segurança

### 15.1 Credenciais
- Node Token: só registro, heartbeat e operações de nodo.
- Application API Key: inferência via PLEIADES Server.
- Admin API Key: não exigida para uso comum do desktop.
- Credenciais de provedores externos (Pi `/login`): no cofre, injetadas só no subprocesso Pi quando `pi_authenticated_providers` ativo.
- Segredos de ferramentas: no cofre, injetados só em processos autorizados.

### 15.2 Dados
Por padrão: não armazenar prompt/resposta em claro; não logar payload bruto; não exportar sessões sem confirmação; não indexar arquivos fora do workspace; não enviar conteúdo de arquivos ao servidor nem a provedores externos sem confirmação/política.

### 15.3 Execução de comandos
Seguros por padrão: leitura não destrutiva no workspace. Requerem aprovação: testes, formatadores, geradores, comandos com escrita. Bloqueados por padrão: remoção destrutiva, escalação de privilégio, rede irrestrita, alteração de configuração global.

### 15.4 Rede
Bloqueável por sessão/workspace; quando habilitada, destinos por allowlist. O subprocesso Pi e comandos por ele disparados respeitam a mesma política.

### 15.5 Perfis de política de permissão (anti-fadiga)
- **Conservador (padrão):** toda escrita, comando, rede, segredo e envio externo pede aprovação.
- **Workspace confiável:** leitura/escrita no workspace e comandos seguros automáticos; rede, segredos e envio externo seguem pedindo aprovação.
- **Leitura livre:** leitura/busca automáticas; qualquer escrita/comando/envio pede aprovação.

O usuário escolhe o perfil ao criar/abrir um workspace e pode ajustá-lo. Nenhum perfil libera operações bloqueadas (§15.3) nem amplia inferência sem aprovação (RF-017).

## 16. Fases sugeridas

### Fase 1: Desktop Node (TS)
- UI base (conversa unificada como esqueleto, Electron+TS).
- Core TS: registro, heartbeat, onboarding (§12A.1).
- Status de servidor, runtime local e processo Pi/Node.
- Lista de modelos com inventário dinâmico.
- Whitelist local.
- Chat local direto (Pi→Ollama, com streaming) e via servidor (sem streaming).

### Fase 2: Harness MVP
- Workspaces locais por seleção de pasta raiz.
- Integração com Pi via subprocesso Node + RPC JSONL.
- Ferramentas: listar, ler, buscar, aplicar patch (tools podem chamar subprocessos Python).
- Permission gates com perfis (§15.5).
- Diff antes de escrita com aprovação granular (§13A).
- Lista linear de threads/sessões.
- Seleção de modelo, política de inferência e skills por thread.

### Fase 3: Sandbox forte + streaming do servidor
- Isolamento por plataforma.
- Políticas persistentes de comando, rede, filesystem e inferência.
- **SSE/chunked no PLEIADES Server** (streaming no caminho governado — fast-follow).
- Auditoria local.
- Segredos via cofre do SO.

### Fase 4: Skills e workflows
- Gerenciador global de pacotes de skills (TS).
- Skills locais e centralizadas.
- Seleção por workspace e por thread.
- Templates institucionais; workflows periciais; exportação governada.
- Histórico em árvore (RF-009).

### Fase 5: Produto corporativo
- Instaladores assinados; atualização controlada.
- RBAC institucional; mTLS/canal reforçado.
- PullQueueTransport para WAN/NAT.
- Observabilidade avançada.

## 17. MVP recomendado

- App desktop Electron/TS empacotável (runtime Node embarcado; Python não embarcado por padrão).
- Registro/heartbeat compatível com o Node atual + onboarding.
- Status operacional do nodo (incl. processo Pi).
- Governança de modelos com dual whitelist e inventário dinâmico.
- Conversa unificada: chat local direto (streaming) e via servidor (sem streaming, com progresso).
- Workspaces locais por seleção de pasta raiz.
- Capacidade agentica com Pi (ferramentas básicas: ler/buscar/aplicar patch).
- Seleção de modelo, caminho e política de inferência por thread, com indicação clara do caminho.
- Gerenciador inicial de skills (instalação global + seleção por thread).
- Permission gates com perfis; diff com aprovação granular.
- Armazenamento local com redação por padrão.

## 18. Riscos e mitigações

### Risco: Pi muda API ou contrato
Mitigação: `PleiadesHarnessAdapter` isolado, RPC JSONL com contrato versionado/testado (§14.8), modo chat básico sem Pi.

### Risco: Electron pesado / consumo de recursos
Mitigação: medir cedo; considerar Tauri se o peso for problema concreto (ao custo de toolchain Rust); limitar processos e uso de memória.

### Risco: time TS mas pouco familiar com Electron desktop específico
Mitigação: prova de conceito cedo (Pi subprocesso + chat local com streaming + empacotamento por plataforma).

### Risco: sandbox incompleta entre plataformas
Mitigação: nível mínimo comum, endurecer por plataforma, bloquear sensíveis quando isolamento indisponível; aplicar sandbox ao Pi e às ferramentas Python.

### Risco: vazamento acidental de arquivos
Mitigação: permission gates, allowlist de workspaces, redação por padrão, logs redigidos, confirmação antes de destino não local, UI clara de caminho.

### Risco: paridade de segurança ao migrar de Python para TS
Mitigação: §6.2 (proxy de ambiente desabilitado, validações do Ollama equivalentes); testes que cobrem o comportamento de `trust_env=False`.

### Risco: sensação desigual entre caminhos (local transmite, servidor não)
Mitigação: comunicar no seletor (RF-006/§10A); priorizar SSE no servidor (Fase 3); manter progresso visível no caminho sem streaming.

### Risco: fadiga de permissões
Mitigação: perfis (§15.5), aprovação granular, memória de decisões por regra/sessão/workspace.

### Risco: conflito entre autonomia agentica e governança institucional
Mitigação: políticas centrais sempre prevalecem, com fallback local conservador quando o servidor estiver indisponível.

## 19. Questões ainda em aberto

- Plataforma piloto do MVP: macOS, Windows ou Linux?
- Electron (recomendado) ou Tauri para o MVP?
- O Node headless Python atual continua como modo sem-UI em paralelo, ou o app TS ganha um modo headless que o substitui?
- O servidor PLEIADES distribuirá skills e políticas já no MVP ou só pós-MVP?
- Quais origens de pacotes de skills serão permitidas no piloto?
- Conteúdo de sessões armazenado localmente em claro, criptografado ou apenas redigido?
- O piloto aceitará Ollama como único runtime local?
- Quais operações agenticas exatamente serão permitidas no piloto (além de ler/buscar/aplicar patch)?
- Quando priorizar o SSE do servidor (Fase 3)?
- Python embarcado mínimo para ferramentas de domínio, ou exigir Python já instalado na máquina?

## 20. Definição de pronto

Uma versão piloto estará pronta quando:

- instalar e iniciar sem terminal e sem instalação manual de Node na plataforma alvo;
- concluir o onboarding de primeiro uso (local-only ou conectado);
- registrar-se no PLEIADES Server quando configurado;
- listar modelos locais (inventário dinâmico) e modelos governados;
- executar chat local direto com streaming e chat via servidor com progresso;
- operar em modo offline limitado;
- abrir um workspace local por seleção de pasta raiz;
- selecionar modelo, caminho/política de inferência e skills por thread, com indicação clara do caminho;
- executar uma tarefa agentica simples (ler, buscar, diff e patch aprovado) via Pi;
- bloquear operações fora da política e aplicar perfis de permissão;
- degradar para chat básico se o Pi falhar, sem derrubar o app;
- registrar auditoria redigida;
- preservar segredos de forma adequada para piloto;
- possuir testes automatizados para contratos críticos, incl. a tradução de eventos Pi↔PLEIADES (§14.8);
- ter documentação de instalação, configuração e limites de segurança.
