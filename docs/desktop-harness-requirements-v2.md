# Especificação de Requisitos: PLEIADES Desktop Harness (v2)

Data: 2026-06-24
Status: **histórico — superado pela v3b.** Mantido para registro da revisão de
viabilidade. A especificação canônica é `desktop-harness-requirements-v3b.md`.
Produto: substituto evolutivo do PLEIADES Node
Antecessor: `docs/desktop-harness-requirements.md` (v1)

## 0. O que mudou da v1 para a v2

A v2 incorpora uma análise de viabilidade do código-fonte v0 e decisões de produto tomadas após essa análise. As mudanças estruturais são:

1. **UI de superfície única.** Chat e Agente deixam de ser modos/abas separados; passam a ser uma só conversa onde anexar um workspace e ferramentas liga as capacidades agenticas (alinhado a Codex/Claude Code). Ver §12.
2. **Caminhos de inferência explícitos e streaming faseado.** Inferência deixa de ser tratada como uniforme. Há três caminhos com características distintas de streaming, latência, offline e auditabilidade. Ver nova §10A.
3. **Correção sobre o Pi.** O Pi é **Node.js/TypeScript**, não Python. Não pode ser biblioteca Python: é subprocesso Node gerenciado via RPC JSONL. O instalador precisa embarcar dois runtimes (Python + Node). Ver §9 e §10A.
4. **Persona líder do MVP definida.** O usuário técnico/perito lidera o desenho visual (UI densa estilo Codex), sem abrir mão de um onboarding decente. Ver §4 e §12A.
5. **Lacunas de usabilidade fechadas com recomendações.** Onboarding de primeiro uso, UX de diff multi-arquivo, árvore vs. lista de sessões, pacotes de política de permissão e ações de recuperação por estado. Ver §12A, §13A e §15.
6. **Restrições do v0 documentadas.** Itens que hoje quebram expectativas de app desktop (sem streaming no servidor, inventário de modelos estático, histórico multi-turn descartado) viram requisitos explícitos de correção. Ver §6.1.

## 1. Resumo executivo

O PLEIADES Desktop Harness será um aplicativo desktop para substituir e ampliar o papel atual do PLEIADES Node. Além de registrar a workstation como nodo de inferência, expor modelos locais e enviar resultados ao PLEIADES Server, o aplicativo deve oferecer uma experiência interativa inspirada em ferramentas como Codex, Claude Code e Claude Cowork: conversas persistentes, trabalho sobre arquivos locais, execução controlada de ferramentas, agentes assistidos, políticas de permissão e roteamento entre inferência local e inferência distribuída.

A aplicação deve preservar a premissa central do PLEIADES: inferência institucional governada, sigilo por padrão e uso de recursos locais ou distribuídos sem envio indevido de dados sensíveis para nuvens públicas.

## 2. Objetivos

- Substituir o PLEIADES Node headless por uma aplicação desktop operável por usuários finais e administradores locais, mantendo a opção de execução headless para servidores sem display.
- Manter compatibilidade com o servidor PLEIADES atual: registro de nodo, heartbeat, whitelist local, whitelist central, execução de jobs e segregação entre Node Token e Application API Key.
- Oferecer um chatbot local avançado para uso direto de modelos locais e modelos remotos disponibilizados pelo PLEIADES Server.
- Adicionar um harness agentico para trabalhar com arquivos, projetos e tarefas locais em uma sandbox com permissões explícitas.
- Permitir que workflows, skills e ferramentas sejam governados localmente e centralmente.
- Preservar privacidade: dados locais não devem sair da máquina salvo por ação, política e destino explicitamente autorizados.
- Criar uma base técnica extensível. O **core PLEIADES é em Python**; o **motor de harness (Pi) é um subprocesso Node gerenciado via RPC** — não há integração in-process entre as duas linguagens (ver §9.3).

## 3. Não objetivos da primeira versão

- Recriar integralmente todas as funcionalidades de Codex, Claude Code ou Claude Cowork.
- Implementar um IDE completo.
- Exigir nuvem pública para funcionamento básico.
- Substituir o PLEIADES Server.
- Permitir execução irrestrita de comandos no sistema operacional.
- Expor arquivos locais a outros nodos por padrão.
- Implementar faturamento, RBAC corporativo completo ou auditoria imutável na primeira entrega, embora a arquitetura deva permitir esses recursos.
- Entregar streaming de tokens no **caminho governado-via-servidor** no MVP (ver §10A; é fast-follow, não MVP).

## 4. Personas

A persona que **lidera o desenho do MVP** é o usuário técnico/perito (4.1). As demais são atendidas, mas as decisões de densidade visual e arquitetura de informação priorizam 4.1.

### 4.1 Usuário técnico ou perito — persona líder do MVP

Precisa conversar com modelos, analisar arquivos, gerar scripts, revisar documentos e executar tarefas assistidas sem enviar dados sensíveis para serviços externos. Tolera densidade de informação e controle fino, mas **não deve precisar de terminal nem de edição manual de arquivos de configuração** para começar a usar.

### 4.2 Operador de nodo

Precisa verificar se a workstation está registrada, segura, ativa, quais modelos estão compartilhados e se o servidor consegue despachar inferências.

### 4.3 Administrador institucional

Precisa governar modelos, políticas, chaves, logs, permissão de ferramentas, retenção e integração com o PLEIADES Server.

### 4.4 Desenvolvedor de workflows

Precisa criar skills, ferramentas, prompts e automações reutilizáveis para rotinas institucionais.

## 5. Princípios de produto

- Sigilo por padrão: conteúdo real de prompts, respostas e arquivos deve ser redigido ou não armazenado salvo configuração explícita.
- Controle local primeiro: o usuário deve entender, **a cada mensagem**, se o dado será usado localmente, enviado ao servidor PLEIADES ou passado a um provedor externo.
- Permissões visíveis, mas sem fadiga: leitura, escrita, execução de comandos e acesso a rede têm fronteiras claras, agrupadas em **perfis de política** para evitar excesso de diálogos (ver §15.5).
- Governança institucional: escolhas locais não podem burlar políticas centrais de modelos e segurança.
- Experiência direta e unificada: a tela inicial é o ambiente de trabalho (uma conversa), não uma landing page nem um seletor de modo.
- Extensibilidade pragmática: skills, ferramentas e provedores devem ser adicionáveis sem redesenhar o produto.
- Observabilidade sem vazamento: diagnósticos devem ajudar suporte e auditoria sem capturar dados sensíveis indevidos.
- Honestidade de capacidade: quando uma funcionalidade está degradada (sem Pi, sem servidor, sem streaming), a UI sinaliza claramente o que mudou, em vez de falhar em silêncio.

## 6. Contexto técnico atual

O PLEIADES v0 já possui:

- PLEIADES Server em FastAPI com registry, scheduler e dispatcher.
- PLEIADES Node headless em Python.
- Runtime local via Ollama.
- Registro de nodo, heartbeat e execução local via `POST /local/execute`.
- Governança por dual whitelist: modelo aprovado centralmente e compartilhado localmente.
- Separação de credenciais: Admin API Key, Node Token e Application API Key (verificado em `pleiades-server/app/auth.py`; Node Token é rejeitado para inferência).
- Padrão de "Prompt Console" que cria automaticamente uma Application tipo `node_console` com API Key própria (`pleiades-node/app/prompt_console.py`) — reutilizável pelo desktop.
- Política `REDACTED` por padrão para prompts, respostas e payloads.
- Verificações de segurança para Ollama local.
- Ponto de integração para futura UI desktop em `pleiades-node/app/desktop_ui.py` (hoje um placeholder vazio).

### 6.1 Restrições do v0 que impactam a usabilidade (a corrigir)

Estas limitações foram verificadas no código e quebram expectativas de um app desktop moderno. A v2 as trata como requisitos explícitos:

- **Servidor não suporta streaming.** `/chat` e `/v1/chat/completions` rejeitam `stream:true` (`pleiades-server/app/main.py`), e o runtime Ollama usa `stream:False` (`pleiades-node/app/runtime/ollama.py`). O transporte é dispatch push de job único. Ver §10A para a estratégia faseada.
- **Inventário de modelos é estático no boot.** Modelos locais são lidos uma vez na importação do módulo (`pleiades-node/app/headless.py`); um `ollama pull` novo só aparece após reiniciar. Ver RF-002.
- **Histórico multi-turn é descartado no caminho do servidor.** O `/chat` envia apenas a última mensagem do usuário (`pleiades-server/app/orchestrator/jobs.py`); `session_id` é só rótulo de auditoria. Ver RF-004 e §10A.
- **Não há caminho de chat puramente local.** Mesmo o Prompt Console roteia pelo servidor. O modo `local_only` (RF-017) e o modo offline (RF-021) exigem um caminho novo Pi→Ollama direto.
- **Node é processo singleton com config lida no import.** O modelo mental multi-workspace/multi-thread exige um controlador local com estado dinâmico, não um acréscimo ao ciclo de vida atual.

## 7. Referência de harness: Pi

O Pi, disponível em `pi.dev` e `github.com/earendil-works/pi`, é um harness agentico extensível. Pontos confirmados relevantes para a integração:

- **Implementado em Node.js/TypeScript** (pacotes `@earendil-works/pi-ai`, `pi-agent-core`, `pi-coding-agent`). **Não é Python.**
- Expõe **RPC mode (stdin/stdout JSONL)**, **JSON event stream / print mode com eventos estruturados** e **SDK Node**.
- Emite *agent events* em tempo real (streaming de saída e de tool calls).
- API multi-provedor unificada (OpenAI, Anthropic, Google e outros); suporte a provedores autenticados via `/login`.
- Arquivos de instrução como `AGENTS.md` e `SYSTEM.md`; extensões, skills, prompt templates e temas; histórico em árvore.

Recomendação: tratar o Pi como **motor de harness acoplável via subprocesso Node + RPC JSONL**, encapsulado atrás de uma camada PLEIADES (`PleiadesHarnessAdapter`). A interface desktop e as políticas de segurança não devem depender de detalhes internos instáveis do Pi.

Fontes:

- https://pi.dev/ e https://pi.dev/docs/latest
- https://github.com/earendil-works/pi

## 8. Visão da solução

O aplicativo desktop será composto por cinco camadas:

1. UI Desktop: interface gráfica para a conversa unificada, sessões, arquivos, ferramentas, status do nodo e configurações.
2. Core local PLEIADES (Python): registro, heartbeat, runtime de inferência local, políticas de modelos, armazenamento local e integração com servidor.
3. Harness agentico: orquestração de conversas, contexto, ferramentas, skills, histórico, compactação e execução de planos — provido pelo **Pi (subprocesso Node)** atrás do `PleiadesHarnessAdapter`.
4. Sandbox e permissionamento: controle de filesystem, comandos, rede, segredos e aprovação humana.
5. Adaptadores de inferência: Ollama/local, PLEIADES Server, provedores autenticados no Pi, e futuramente llama.cpp, vLLM, LM Studio Server e outros.

## 9. Stack recomendada

### 9.1 Linguagem e runtime

- Python 3.11+ como runtime do **core PLEIADES** (Node, políticas, integração com servidor, UI se PySide/NiceGUI).
- Node.js (LTS) como runtime do **motor de harness Pi**, embarcado no pacote de distribuição.
- FastAPI ou API local equivalente para comunicação interna entre UI e core.
- `httpx` com `trust_env=False` para chamadas sensíveis, seguindo o padrão atual.
- `pydantic` para configuração e contratos de dados.

### 9.2 UI desktop

Opções para avaliação:

- **PySide6/PyQt6**: melhor para aplicação desktop nativa, distribuição corporativa, controle de componentes e densidade visual estilo Codex (favorece a persona líder 4.1).
- NiceGUI com empacotamento desktop: bom para protótipo rápido; menor distância do ponto de integração atual.
- Tauri + frontend web + backend Python: interface mais polida, mas aumenta complexidade (Rust/JS/Python) — e o app já carregará Node por causa do Pi.

Recomendação v2: como a persona líder é técnica e a direção visual é densa/controlada, **prototipar em PySide6**, com NiceGUI como caminho de validação rápida se o cronograma exigir. Decisão final deve considerar que o pacote já incluirá um runtime Node (Pi), então a presença de JS no stack não é, por si só, um bloqueio.

### 9.3 Harness

- **Pi como subprocesso Node gerenciado via RPC JSONL** (stdin/stdout). **Não há modo "biblioteca Python"** — essa opção da v1 foi removida por incompatibilidade de linguagem.
- Camada `PleiadesHarnessAdapter` (Python) para:
  - iniciar, monitorar e encerrar o processo Pi;
  - traduzir mensagens, ferramentas, permissões e eventos entre Pi e PLEIADES;
  - converter o event stream do Pi (saída de tokens, tool calls, erros) no modelo interno PLEIADES consumido pela UI.
- Adaptador de modelo PLEIADES expondo modelos locais e distribuídos como provedores selecionáveis pelo harness.
- O app deve operar em **modo chat básico sem Pi** (ver RF-008 e §10A), com capacidade reduzida sinalizada na UI.

### 9.4 Armazenamento local

- SQLite para sessões, configurações, índices locais, auditoria local e cache.
- Diretório de dados por usuário:
  - macOS/Linux: `~/.pleiades/`
  - Windows: `%APPDATA%/Pleiades/`
- Segredos em keychain/Credential Manager/Secret Service quando disponível.

## 10. Requisitos funcionais

### RF-001: Registro e identidade do nodo

Prioridade: obrigatório

O aplicativo deve registrar a workstation no PLEIADES Server usando Node Token, obter ou reutilizar `node_id`, armazenar a identidade local e manter compatibilidade com o fluxo atual.

Critérios de aceite:

- O usuário consegue configurar `PLEIADES_API_URL` e Node Token **pela UI** (não apenas por arquivo/env), incluindo no primeiro uso (ver §12A.1).
- O app mostra estado: não configurado, registrando, ativo, degradado, desconectado ou bloqueado.
- O `node_id` persiste entre reinícios.
- O app funciona **sem registro** em modo somente-local quando o usuário não tem servidor (ver §12A.1 e RF-021).

### RF-002: Heartbeat e inventário de modelos

Prioridade: obrigatório

O aplicativo deve enviar heartbeats periódicos com modelos locais detectados, modelos compartilhados e estado de segurança do runtime local.

Critérios de aceite:

- O servidor recebe heartbeats compatíveis com o contrato existente.
- A UI mostra modelos locais, modelos compartilhados e modelos bloqueados por política.
- O usuário entende por que um modelo não está disponível.
- **O inventário de modelos locais é dinâmico**: o app detecta modelos recém-instalados no Ollama sem reiniciar, via atualização periódica e botão de refresh manual.

### RF-003: Governança de modelos

Prioridade: obrigatório

O app deve aplicar dual whitelist: um modelo só pode ser usado ou compartilhado quando permitido localmente e aprovado centralmente, respeitando o estado seguro do nodo.

Critérios de aceite:

- Modelo local não aprovado centralmente não aparece como disponível para inferência governada.
- Modelo aprovado centralmente mas não compartilhado localmente aparece como não compartilhado.
- Mudanças de política central são refletidas sem reinstalar o app.
- Modelos usados em `local_only` (Pi→Ollama direto) **não** dependem da whitelist central, mas a UI sinaliza que são uso local não governado (ver §10A e RF-017).

### RF-004: Chat (conversa unificada)

Prioridade: obrigatório

O aplicativo deve oferecer uma conversa persistente com modelos locais e remotos. Não há separação de "modo chat" e "modo agente": anexar um workspace e habilitar ferramentas transforma a mesma conversa em sessão agentica (ver §12 e RF-007).

Critérios de aceite:

- Usuário escolhe modelo/provedor disponível por thread/sessão.
- Usuário envia mensagens e recebe respostas, com **streaming de tokens** quando o caminho de inferência suporta (ver §10A).
- A conversa mantém **histórico multi-turn real** enviado ao modelo. O dono da memória de conversa por caminho está definido em §10A.
- Sessões podem ser nomeadas, retomadas e excluídas.
- Conteúdo sensível segue configuração de armazenamento e redação.

### RF-005: Chat via PLEIADES Server

Prioridade: obrigatório

O aplicativo deve permitir usar modelos remotos/distribuídos via PLEIADES Server com Application API Key, sem reutilizar Node Token para inferência.

Critérios de aceite:

- Chamadas de inferência usam Application API Key (padrão `node_console` já existente é reutilizável).
- Node Token nunca autoriza chat.
- A UI diferencia claramente modelo local direto, modelo local governado e modelo remoto/distribuído (ver §10A).
- No MVP, este caminho **pode não ter streaming** (ver §10A); a UI mostra indicador de progresso adequado.

### RF-006: Seletor de provedor/modelo

Prioridade: obrigatório

O usuário deve poder escolher, por thread/sessão, entre inferência local direta, inferência via servidor PLEIADES e provedores autenticados no Pi permitidos pela política do projeto.

Critérios de aceite:

- O seletor mostra nome do modelo, origem, disponibilidade, restrições e **o caminho de inferência** (local-direto / governado-servidor / provedor-Pi), incluindo se transmite (streaming), se funciona offline e se a governança central enxerga o tráfego.
- O app impede seleção de modelos bloqueados.
- A troca de modelo durante uma thread/sessão preserva o histórico.
- O modelo selecionado fica registrado na thread/sessão e pode sobrescrever o modelo padrão do projeto.

### RF-007: Harness agentico (capacidades sobre a conversa)

Prioridade: obrigatório para MVP agentico

O app deve permitir que, **na mesma conversa**, o assistente observe arquivos permitidos, proponha edições, execute ferramentas autorizadas e mantenha histórico de trabalho — ativado ao anexar um workspace, não ao trocar de modo.

Critérios de aceite:

- Usuário anexa uma pasta de trabalho a uma conversa.
- O harness recebe apenas os caminhos e conteúdos permitidos.
- Escritas em arquivos exigem aprovação ou política explícita (ver RF-013 e §13A).
- Execução de comandos e rede seguem permissões da sandbox.

### RF-008: Integração com Pi

Prioridade: recomendado (motor agentico do MVP)

O app deve integrar o Pi como backend de harness via subprocesso Node + RPC JSONL, mantendo fronteira clara entre UI PLEIADES, políticas PLEIADES e runtime Pi.

Critérios de aceite:

- O app inicia, monitora e encerra o processo Pi quando necessário, gerenciando também o runtime Node embarcado.
- Eventos de streaming, tool calls, mensagens e erros do Pi são convertidos para o modelo interno PLEIADES.
- O app pode operar **sem Pi** em modo chat básico (sem ferramentas/agente), sinalizando a capacidade reduzida na UI.
- Falha do Pi não derruba o Node/heartbeat nem a UI.

### RF-009: Histórico em árvore

Prioridade: desejável (pós-MVP); MVP usa lista linear

No MVP, as sessões são **lineares** (lista nomeável, retomável e excluível). O histórico em árvore (voltar a uma mensagem, ramificar e continuar) é pós-MVP, aproveitando o suporte nativo do Pi a histórico em árvore.

Critérios de aceite (quando implementado):

- A UI permite visualizar e alternar ramos.
- Cada ramo preserva modelo, contexto, permissões e artefatos gerados.
- Exportação respeita política de redação.

### RF-010: Workspaces locais

Prioridade: obrigatório para harness

O app deve permitir cadastrar pastas de trabalho locais como projetos/workspaces, com permissões por pasta.

Critérios de aceite:

- Usuário adiciona/remove projetos/workspaces selecionando uma pasta raiz no computador, ao estilo OpenAI Codex.
- Cada projeto/workspace tem política de leitura, escrita, execução, rede, skills e inferência.
- Cada thread/sessão pertence a zero ou um projeto/workspace.
- O app nunca lê arquivos fora do projeto/workspace sem permissão explícita.

### RF-011: Explorador de arquivos contextual

Prioridade: desejável

O app deve oferecer uma área lateral para navegar arquivos do workspace, selecionar arquivos para contexto e revisar alterações propostas.

Critérios de aceite:

- Usuário pode anexar arquivos ao contexto.
- Arquivos grandes são resumidos ou indexados de forma controlada.
- Alterações propostas aparecem em diff antes de serem aplicadas (ver §13A para a UX de diff multi-arquivo).

### RF-012: Ferramentas locais

Prioridade: obrigatório para harness

O harness deve ter acesso a ferramentas padrão com permissões configuráveis:

- listar arquivos;
- ler arquivos;
- buscar texto;
- aplicar patches;
- executar comandos permitidos;
- rodar testes;
- gerar artefatos em diretórios permitidos.

Critérios de aceite:

- Cada ferramenta possui descrição, escopo, entradas, saídas e política de permissão.
- Ferramentas perigosas são bloqueadas por padrão.
- A UI mostra quando uma ferramenta está em execução, com **log ao vivo / progresso** mesmo quando a resposta do modelo não transmite (ver §10A e §12A.4).

### RF-013: Permission gates

Prioridade: obrigatório

Operações sensíveis devem passar por aprovação humana ou política preconfigurada. Para evitar fadiga, as permissões são agrupadas em **perfis de política** (§15.5).

Operações sensíveis incluem: escrita ou remoção de arquivos; execução de comandos; acesso a rede; uso de segredos; envio de conteúdo ao servidor; exportação de sessões.

Critérios de aceite:

- O usuário vê comando, destino, arquivos afetados e motivo antes de aprovar.
- Aprovações podem ser apenas uma vez, por sessão, por regra ou por **perfil de workspace confiável** (§15.5).
- O app registra decisões de permissão sem armazenar conteúdo sensível indevido.

### RF-014: Sandbox local

Prioridade: obrigatório

O app deve isolar operações agenticas de acordo com as capacidades do sistema operacional.

Recomendação por plataforma:

- macOS: sandbox por processo, perfis restritos, permissão explícita de pastas e opcionalmente containers.
- Linux: bubblewrap, namespaces, containers ou política equivalente.
- Windows: job objects, ACLs, AppContainer ou estratégia equivalente.

Critérios de aceite:

- Por padrão, o agente só acessa o workspace selecionado.
- Comandos não herdam segredos do ambiente salvo allowlist.
- Rede e filesystem externo podem ser bloqueados.
- O subprocesso Pi e os comandos por ele disparados ficam sujeitos à mesma sandbox.

### RF-015: Skills locais e centralizadas

Prioridade: desejável para MVP, obrigatório pós-MVP

O app deve instalar, carregar e gerenciar skills locais e, quando autorizado, skills distribuídas pelo PLEIADES Server.

Critérios de aceite:

- Skills possuem metadados: nome, versão, origem, permissões, hash e assinatura quando aplicável.
- O usuário pode instalar, atualizar, desabilitar e remover pacotes globais de skills em diretório local gerenciado pelo app.
- Skills centralizadas podem ser habilitadas/desabilitadas por política.
- Projetos/workspaces podem definir um conjunto padrão de skills habilitadas.
- Cada thread/sessão pode selecionar quais skills serão aplicadas, herdando ou sobrescrevendo o conjunto padrão do projeto/workspace. A UI mostra explicitamente o que é herdado e o que foi sobrescrito (ver §12A.5).
- Skills não executam código arbitrário sem permissão.

### RF-016: Templates de prompt e instruções de projeto

Prioridade: desejável

O app deve suportar instruções globais, instruções por workspace e templates reutilizáveis, aproveitando o suporte do Pi a `AGENTS.md`/`SYSTEM.md`.

Critérios de aceite:

- Arquivos de instrução são mostrados ao usuário.
- Usuário pode ativar/desativar instruções por sessão.
- O app informa quais instruções influenciaram uma resposta.

### RF-017: Política de inferência por projeto e thread

Prioridade: obrigatório para harness

O app deve permitir definir, por projeto/workspace e por thread/sessão, quais destinos de inferência são permitidos. Os modos mapeiam diretamente para os **caminhos de inferência** da §10A.

Modos mínimos:

- `local_only`: apenas modelos locais executados pelo runtime local (Pi→Ollama direto). Offline-capaz; não passa pela governança central.
- `pleiades_server_allowed`: modelos locais e modelos remotos/distribuídos via PLEIADES Server.
- `pi_authenticated_providers_allowed`: provedores autenticados no Pi via `/login` (Codex/OpenAI ou outros permitidos pela política institucional).

Critérios de aceite:

- Cada projeto/workspace possui uma política de inferência padrão.
- Cada thread/sessão herda a política do projeto/workspace, podendo reduzir permissões sem aprovação adicional.
- A ampliação de permissão de inferência exige aprovação explícita e deve respeitar política central.
- A UI diferencia claramente os três caminhos e suas implicações (streaming, offline, governança — ver §10A e RF-006).
- Antes de enviar conteúdo de arquivos a um destino não local, o app mostra o destino, o modelo/provedor e o escopo de dados.
- Provedores autenticados no Pi via `/login` são tratados como destino externo salvo se uma política institucional disser o contrário.

### RF-018: Automações locais

Prioridade: futuro

O app deve permitir automações (verificações periódicas, relatórios, ingestão, tarefas agendadas), sempre com permissões explícitas.

Critérios de aceite:

- Automações possuem dono, agenda, escopo, logs e botão de pausa.
- Tarefas agendadas não podem ampliar permissão sem nova aprovação.

### RF-019: Observabilidade local

Prioridade: obrigatório

O aplicativo deve mostrar status operacional: servidor, nodo, Ollama/runtime local, **processo Pi/runtime Node**, modelos, jobs, uso de recursos, erros recentes e políticas ativas.

Critérios de aceite:

- Usuário vê diagnósticos sem abrir terminal.
- Logs técnicos podem ser exportados com redação.
- Erros de conectividade e política têm mensagens acionáveis, com **ação de recuperação** por estado (ver §12A.6).

### RF-020: Atualização e empacotamento

Prioridade: obrigatório para distribuição

O app deve ser empacotável para macOS, Windows e Linux, com instalador, assinatura quando aplicável e estratégia de atualização.

Critérios de aceite:

- Instalação **não exige ambiente Python nem Node manual**: ambos os runtimes são embarcados no pacote.
- Configurações e sessões sobrevivem a atualizações.
- Atualizações podem ser desabilitadas ou controladas por TI.
- O pacote documenta o tamanho/peso adicional decorrente de embarcar dois runtimes.

### RF-021: Modo offline

Prioridade: obrigatório

O aplicativo deve funcionar parcialmente sem conexão ao PLEIADES Server.

Critérios de aceite:

- Chat local (`local_only`, Pi→Ollama direto) continua funcionando, com streaming, sem servidor.
- O app sinaliza que a governança central está indisponível.
- Compartilhamento de modelos e inferência remota ficam indisponíveis ou seguem política em cache com TTL.

## 10A. Caminhos de inferência e estratégia de streaming

Inferência **não é uniforme**. Há três caminhos com características distintas. Esta seção é a referência para RF-004, RF-005, RF-006 e RF-017.

| Caminho | Rota técnica | Dono da memória de conversa | Streaming no MVP | Offline | Governança central enxerga |
|---|---|---|---|---|---|
| `local_only` | Pi → Ollama direto | Pi (sessão) | **Sim** (eventos do Pi) | Sim | Não |
| `pi_authenticated_providers` | Pi → provedor externo (`/login`) | Pi (sessão) | **Sim** (eventos do Pi) | Não | Não (tratado como externo) |
| `pleiades_server_allowed` | UI → PLEIADES Server → nodo | Servidor/UI | **Não no MVP** (fast-follow) | Não | Sim |

Decorrências para a v2:

1. **Streaming vem de graça nos caminhos conduzidos pelo Pi.** Como o Pi emite event stream (RPC JSONL), a UI só precisa renderizar esses eventos. Nenhuma mudança no servidor PLEIADES é necessária para streaming local/provedor.
2. **O caminho governado-via-servidor fica sem streaming no MVP.** O servidor v0 rejeita `stream:true` e usa dispatch push de job único. Habilitar SSE/chunked no servidor é **fast-follow (Fase 3)**, não MVP. No MVP, a UI usa indicador de progresso (e, opcionalmente, o modo assíncrono `x-pleiades-async` já existente + polling) para esse caminho.
3. **Sensação desigual é esperada e deve ser comunicada.** O modo local parecerá mais fluido que o modo governado até o SSE do servidor existir. A UI deve sinalizar isso no seletor de provedor (RF-006), sem esconder a diferença.
4. **Memória de conversa.** Nos caminhos do Pi, o Pi mantém o contexto multi-turn da sessão. No caminho do servidor, a UI/core PLEIADES deve montar o histórico e enviá-lo — corrigindo o descarte atual (§6.1).
5. **Sem Pi (modo chat básico).** Sem o Pi, o app só oferece chat simples: `local_only` pode falar com o Ollama diretamente (sem ferramentas, possivelmente sem streaming dependendo da implementação do core), e `pleiades_server_allowed` segue o caminho do servidor. Capacidade agentica fica indisponível e a UI sinaliza.

## 11. Requisitos não funcionais

### RNF-001: Privacidade

Dados de arquivos, prompts e respostas não devem ser enviados ao servidor ou persistidos em claro sem política explícita.

### RNF-002: Segurança

O app deve manter a separação entre credenciais de nodo, aplicação e administração. Segredos devem migrar de arquivo local para cofre do sistema operacional. O subprocesso Pi recebe apenas as credenciais estritamente necessárias ao caminho de inferência ativo.

### RNF-003: Auditoria

O app deve registrar eventos de segurança e permissões sem capturar conteúdo sensível por padrão.

Eventos mínimos: registro de nodo; alteração de whitelist local; uso de Application API Key; concessão/negação de permissão; execução de ferramenta; acesso a rede; aplicação de patch; exportação de sessão; **uso de provedor externo via Pi**.

### RNF-004: Performance

- A UI deve permanecer responsiva durante inferência e tool calls.
- Streaming de tokens deve iniciar assim que disponível **nos caminhos que o suportam** (§10A).
- Operações de indexação de workspace devem rodar em background com limite de CPU/IO.
- O overhead de iniciar/manter o subprocesso Pi não deve travar a UI.

### RNF-005: Robustez

Falhas em Pi, Ollama, servidor ou rede não devem derrubar o aplicativo inteiro. A perda do subprocesso Pi degrada para chat básico, não para falha total.

### RNF-006: Portabilidade

O app deve suportar macOS, Windows e Linux, ainda que o MVP possa priorizar uma plataforma piloto.

### RNF-007: Acessibilidade

Interface deve suportar teclado, contraste adequado, temas claro/escuro e textos legíveis.

### RNF-008: Internacionalização

O app deve iniciar em português, mas a arquitetura de UI deve permitir inglês e outros idiomas.

### RNF-009: Manutenibilidade

O código deve separar UI, core PLEIADES, harness (adapter do Pi), sandbox e adaptadores de runtime. A fronteira Python↔Node (RPC JSONL) deve ter contrato versionado e testável.

### RNF-010: Testabilidade

Contratos de modelo, permissões, sandbox, redação, integração servidor-node e **tradução de eventos Pi↔PLEIADES** devem ter testes automatizados.

## 12. Requisitos de interface

### 12.1 Estrutura principal (superfície única)

A tela principal é uma **conversa**, com:

- barra lateral de threads/sessões e projetos/workspaces;
- área central de conversa (com streaming quando aplicável);
- painel de contexto/ferramentas/arquivos do workspace (quando há workspace anexado);
- seletor de modelo/provedor com indicação de caminho de inferência;
- seletor de skills ativas na thread/sessão;
- status discreto do nodo, do servidor e do processo Pi;
- acesso rápido a configurações.

Não há "modo Chat" vs "modo Agente": a conversa ganha capacidades agenticas ao anexar um workspace e habilitar ferramentas.

### 12.2 Áreas secundárias (não são modos da conversa)

Acessíveis sem trocar de paradigma de conversa (painel/janela secundária):

- Node: status operacional do nodo.
- Modelos: modelos locais, compartilhamento e política.
- Skills: instalação global, atualização e seleção de pacotes.
- Atividade: jobs, logs e auditoria local.
- Configurações: servidor, credenciais, privacidade, sandbox, atualizações, runtime Pi/Node.

### 12.3 Estilo visual

- inspirado em Codex: calmo, focado, técnico e de alta legibilidade;
- layout denso mas organizado (a persona líder 4.1 tolera densidade);
- pouca ornamentação;
- diferenciar estados com cor e ícones, não com texto excessivo;
- suporte nativo a tema claro/escuro.

### 12.4 Estados essenciais

O app deve representar claramente: nodo ativo; servidor desconectado; runtime local inseguro; **processo Pi indisponível (modo chat básico)**; modelo bloqueado; permissão pendente; comando em execução; diff aguardando aprovação; erro recuperável; modo offline. As ações de recuperação por estado estão em §12A.6.

## 12A. Detalhamento de usabilidade e interação

### 12A.1 Primeiro uso (onboarding)

O primeiro uso é o momento decisivo, inclusive para a persona técnica. Fluxo recomendado:

1. **Detecção de ambiente:** o app verifica Ollama local, presença do runtime Pi/Node embarcado e conectividade com um servidor PLEIADES.
2. **Três caminhos de entrada explícitos:**
   - "Usar só localmente" (sem servidor): vai direto para a conversa em `local_only`; nenhuma credencial exigida.
   - "Conectar a um PLEIADES Server": pede `PLEIADES_API_URL` e Node Token pela UI; registra o nodo; obtém Application API Key automaticamente (padrão `node_console`).
   - "Configurar depois": entra em modo local, com banner para conectar quando quiser.
3. **Diagnóstico acionável:** se faltar Ollama, link/instrução para instalar; se o servidor não responder, mensagem clara e opção de seguir local.
4. Nenhum passo exige terminal nem edição manual de arquivo de configuração.

### 12A.2 Indicação de caminho de inferência a cada mensagem

A conversa deve deixar visível, antes do envio e na própria mensagem, qual caminho será usado (local-direto / governado-servidor / provedor-Pi), com microcopy do que isso implica (offline? governança vê? transmite?). Antes do primeiro envio de conteúdo de arquivos a destino não local, confirmação explícita (RF-017).

### 12A.3 Lista de sessões (MVP linear)

Barra lateral com sessões lineares: nomear, retomar, excluir, buscar. Árvore de ramos fica para pós-MVP (RF-009). Cada sessão exibe modelo/provedor, workspace (se houver) e política de inferência ativos.

### 12A.4 Progresso de tarefas longas e tool calls

Mesmo sem streaming de tokens (caminho do servidor), o app sempre mostra progresso: estado da ferramenta em execução, log ao vivo de tool calls (que o Pi emite por evento), e spinner/etapas para jobs do servidor. Nunca uma tela parada sem feedback.

### 12A.5 Seleção de skills com herança visível

A UI de skills por thread mostra três estados por skill: herdada do projeto (ativa por padrão), sobrescrita na thread (toggle explícito) e exigida por política (não desabilitável, com tooltip do motivo). O usuário vê o conjunto efetivo e a origem de cada item.

### 12A.6 Ações de recuperação por estado

Cada estado de §12.4 oferece uma ação concreta:

- servidor desconectado → "Tentar reconectar" / "Continuar offline";
- runtime local inseguro → "Ver diagnóstico de segurança do Ollama";
- processo Pi indisponível → "Reiniciar harness" / "Continuar em chat básico";
- modelo bloqueado → "Ver por que" / "Escolher outro modelo";
- permissão pendente → "Revisar e aprovar/negar";
- diff aguardando aprovação → "Revisar alterações" (ver §13A);
- modo offline → "Reconectar quando possível".

## 13. Arquitetura proposta

```text
Desktop UI (Python: PySide6/NiceGUI)
   |
   v
Local App Controller (Python)
   |
   +-- PLEIADES Node Core (Python)
   |      +-- registration
   |      +-- heartbeat
   |      +-- dynamic model inventory
   |      +-- local runtime adapter (Ollama)
   |      +-- server inference client (Application API Key)
   |
   +-- Harness Service
   |      +-- PleiadesHarnessAdapter (Python)
   |      +-- Pi subprocess (Node) via RPC JSONL  <-- fronteira de linguagem
   |      +-- event translation (Pi events -> PLEIADES model)
   |      +-- session manager / context manager
   |      +-- skill/tool registry
   |
   +-- Permission Service (Python)
   |      +-- policy engine (perfis de política)
   |      +-- approval UI
   |      +-- audit events
   |
   +-- Sandbox Service
   |      +-- filesystem guard
   |      +-- command runner (inclui comandos disparados pelo Pi)
   |      +-- network guard
   |      +-- secret guard
   |
   +-- Local Store
          +-- SQLite
          +-- encrypted secrets/keychain
          +-- redacted logs
```

## 13A. UX de diff e aprovação de edições

Para edições propostas pelo agente (RF-011/RF-013):

- **Visão por arquivo com diff inline**, agrupando todas as edições propostas de uma rodada.
- **Aprovação granular:** o usuário pode aprovar tudo, aprovar por arquivo ou rejeitar arquivos individuais antes de aplicar. (Aprovação por hunk é desejável, pós-MVP.)
- **Rejeição parcial** aplica só o aprovado e devolve ao agente o que foi recusado, sem refazer tudo.
- Nada é escrito em disco antes da aprovação (ou de uma política de "workspace confiável" — §15.5).
- O patch aplicado gera evento de auditoria (RNF-003) sem armazenar conteúdo sensível indevido.

## 14. Contratos principais

### 14.1 Session

`session_id`, `title`, `project_id`, `workspace_id` (opcional), `provider`, `model`, `inference_path` (`local_only` | `pleiades_server` | `pi_provider`), `inference_policy`, `enabled_skill_ids`, `created_at`, `updated_at`, `storage_policy`, `redaction_policy`.

Nota: removido o campo `mode` (`chat`/`agent`) da v1 — a conversa é única; a presença de `workspace_id` e ferramentas habilitadas define a capacidade agentica.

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

## 15. Políticas de segurança

### 15.1 Credenciais

- Node Token: apenas registro, heartbeat e operações de nodo.
- Application API Key: inferência via PLEIADES Server.
- Admin API Key: não deve ser exigida para uso comum do desktop.
- Credenciais de provedores externos (Pi `/login`): armazenadas no cofre e injetadas apenas no subprocesso Pi quando o caminho `pi_authenticated_providers` está ativo.
- Segredos de ferramentas: armazenados em cofre local e injetados apenas em processos autorizados.

### 15.2 Dados

Por padrão: não armazenar prompt/resposta em claro; não logar payload bruto; não exportar sessões sem confirmação; não indexar arquivos fora do workspace; não enviar conteúdo de arquivos ao servidor nem a provedores externos sem confirmação/política.

### 15.3 Execução de comandos

- seguros por padrão: leitura não destrutiva dentro do workspace;
- requerem aprovação: testes, formatadores, geradores, comandos com escrita;
- bloqueados por padrão: remoção destrutiva, escalação de privilégio, acesso irrestrito a rede, alteração de configuração global.

### 15.4 Rede

Rede deve ser bloqueável por sessão/workspace. Quando habilitada, destinos devem poder ser limitados por allowlist. O subprocesso Pi e comandos por ele disparados respeitam a mesma política de rede.

### 15.5 Perfis de política de permissão (anti-fadiga)

Para evitar excesso de diálogos, as permissões são agrupadas em perfis aplicáveis por workspace:

- **Conservador (padrão):** toda escrita, comando, rede, segredo e envio externo pede aprovação.
- **Workspace confiável:** leitura e escrita dentro do workspace e comandos seguros são automáticos; rede, segredos e envio externo seguem pedindo aprovação.
- **Leitura livre:** leitura e busca automáticas; qualquer escrita/comando/envio pede aprovação.

O usuário escolhe o perfil ao criar/abrir um workspace e pode ajustá-lo. Nenhum perfil libera operações bloqueadas por padrão (§15.3) nem amplia permissão de inferência sem aprovação (RF-017).

## 16. Fases sugeridas

### Fase 1: Desktop Node

- UI básica (conversa unificada já como esqueleto).
- Registro e heartbeat; onboarding de primeiro uso (§12A.1).
- Status do servidor, do runtime local e do processo Pi/Node.
- Lista de modelos com inventário dinâmico.
- Whitelist local.
- Chat local direto (Pi→Ollama, com streaming) e chat via PLEIADES Server (sem streaming).

### Fase 2: Harness MVP

- Projetos/workspaces locais por seleção de pasta raiz.
- Integração com Pi via subprocesso Node + RPC JSONL.
- Ferramentas: listar, ler, buscar e aplicar patch.
- Permission gates com perfis de política (§15.5).
- Diff antes de escrita com aprovação granular (§13A).
- Lista linear de threads/sessões.
- Seleção de modelo, política de inferência e skills por thread/sessão.

### Fase 3: Sandbox forte + streaming do servidor

- Isolamento por plataforma.
- Políticas persistentes de comando, rede e filesystem.
- Políticas persistentes de inferência por projeto/workspace.
- **SSE/chunked no PLEIADES Server** (streaming no caminho governado — fast-follow).
- Auditoria local.
- Segredos via keychain/Credential Manager/Secret Service.

### Fase 4: Skills e workflows

- Gerenciador global de pacotes de skills.
- Skills locais e centralizadas.
- Seleção de skills por projeto/workspace e por thread/sessão.
- Templates institucionais; workflows periciais; exportação governada.
- Histórico em árvore (RF-009).

### Fase 5: Produto corporativo

- Instaladores assinados; atualização controlada.
- RBAC institucional; mTLS ou canal seguro reforçado.
- PullQueueTransport para WAN/NAT.
- Observabilidade avançada.

## 17. MVP recomendado

- Aplicativo desktop empacotável (Python core + runtime Node/Pi embarcado).
- Registro/heartbeat compatível com o Node atual + onboarding de primeiro uso.
- Tela de status operacional do nodo (incl. processo Pi).
- Governança de modelos com dual whitelist e inventário dinâmico.
- Conversa unificada: chat local direto (com streaming) e via servidor (sem streaming, com progresso).
- Projetos/workspaces locais por seleção de pasta raiz.
- Capacidade agentica com Pi acoplado (ferramentas básicas: ler/buscar/aplicar patch).
- Seleção de modelo, caminho e política de inferência por thread/sessão, com indicação clara do caminho.
- Gerenciador inicial de skills, com instalação global e seleção por thread/sessão.
- Permission gates com perfis de política; diff com aprovação granular.
- Armazenamento local com redação por padrão.

## 18. Riscos e mitigações

### Risco: Pi muda API ou contrato

Mitigação: `PleiadesHarnessAdapter` isolado, RPC JSONL documentado e contrato versionado/testado; modo chat básico sem Pi.

### Risco: dois runtimes embarcados (Python + Node) aumentam peso e complexidade de empacotamento

Mitigação: pipeline de build que embarca Node mínimo; testes de instalação por plataforma; documentar tamanho; degradação para chat básico se o Pi falhar.

### Risco: sandbox incompleta entre plataformas

Mitigação: nível mínimo comum, endurecer por plataforma, bloquear operações sensíveis quando isolamento indisponível; aplicar sandbox também ao subprocesso Pi.

### Risco: vazamento acidental de arquivos

Mitigação: permission gates, allowlist de workspaces, redação por padrão, logs redigidos, confirmação antes de destino não local e UI clara de caminho de inferência.

### Risco: sensação desigual entre caminhos (local transmite, servidor não)

Mitigação: comunicar a diferença no seletor (RF-006/§10A); priorizar SSE no servidor como fast-follow (Fase 3); manter progresso visível no caminho sem streaming.

### Risco: fadiga de permissões mata a usabilidade

Mitigação: perfis de política (§15.5), aprovação granular e memória de decisões por regra/sessão/workspace.

### Risco: conflito entre autonomia agentica e governança institucional

Mitigação: políticas centrais sempre prevalecem, com fallback local conservador quando o servidor estiver indisponível.

## 19. Questões ainda em aberto

- Plataforma piloto do MVP: macOS, Windows ou Linux?
- UI final: PySide6 ou NiceGUI para o MVP?
- O servidor PLEIADES distribuirá skills e políticas já no MVP ou só pós-MVP?
- Quais origens de pacotes de skills serão permitidas no piloto?
- O conteúdo de sessões será armazenado localmente em claro, criptografado ou apenas redigido?
- O piloto aceitará Ollama como único runtime local?
- Quais operações agenticas exatamente serão permitidas no piloto (além de ler/buscar/aplicar patch)?
- Quando priorizar o SSE do servidor (Fase 3) versus mantê-lo sem streaming por mais tempo?
- O Node headless atual continua como modo sem-UI suportado em paralelo ao desktop?

## 20. Definição de pronto

Uma versão piloto estará pronta quando:

- instalar e iniciar sem terminal e sem ambiente Python/Node manual na plataforma alvo;
- concluir o onboarding de primeiro uso (local-only ou conectado ao servidor);
- registrar-se no PLEIADES Server quando configurado;
- listar modelos locais (inventário dinâmico) e modelos governados;
- executar chat local direto com streaming e chat via servidor com progresso;
- operar em modo offline limitado;
- abrir um projeto/workspace local por seleção de pasta raiz;
- selecionar modelo, caminho/política de inferência e skills por thread/sessão, com indicação clara do caminho;
- executar uma tarefa agentica simples (ler, buscar, diff e patch aprovado) via Pi;
- bloquear operações fora da política e aplicar perfis de permissão;
- degradar para chat básico se o Pi falhar, sem derrubar o app;
- registrar auditoria redigida;
- preservar segredos de forma adequada para piloto;
- possuir testes automatizados para contratos críticos, incluindo a tradução de eventos Pi↔PLEIADES;
- ter documentação de instalação, configuração e limites de segurança.
