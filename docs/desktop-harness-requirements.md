# Especificacao de Requisitos: PLEIADES Desktop Harness

Data: 2026-06-24
Status: **histórico — superado pela v3b.** Mantido para registro do racional original.
A especificação canônica é `desktop-harness-requirements-v3b.md`.
Produto: substituto evolutivo do PLEIADES Node

## 1. Resumo executivo

O PLEIADES Desktop Harness sera um aplicativo desktop para substituir e ampliar o papel atual do PLEIADES Node. Alem de registrar a workstation como nodo de inferencia, expor modelos locais e enviar resultados ao PLEIADES Server, o aplicativo devera oferecer uma experiencia interativa inspirada em ferramentas como Codex, Claude Code e Claude Cowork: conversas persistentes, trabalho sobre arquivos locais, execucao controlada de ferramentas, agentes assistidos, politicas de permissao e roteamento entre inferencia local e inferencia distribuida.

A aplicacao deve preservar a premissa central do PLEIADES: inferencia institucional governada, sigilo por padrao e uso de recursos locais ou distribuidos sem envio indevido de dados sensiveis para nuvens publicas.

## 2. Objetivos

- Substituir o PLEIADES Node headless por uma aplicacao desktop operavel por usuarios finais e administradores locais.
- Manter compatibilidade com o servidor PLEIADES atual: registro de nodo, heartbeat, whitelist local, whitelist central, execucao de jobs e segregacao entre Node Token e Application API Key.
- Oferecer um chatbot local avancado para uso direto de modelos locais e modelos remotos disponibilizados pelo PLEIADES Server.
- Adicionar um harness agentico para trabalhar com arquivos, projetos e tarefas locais em uma sandbox com permissoes explicitas.
- Permitir que workflows, skills e ferramentas sejam governados localmente e centralmente.
- Preservar privacidade: dados locais nao devem sair da maquina salvo por acao, politica e destino explicitamente autorizados.
- Criar uma base tecnica extensivel, preferencialmente em Python para integracao natural com o ecossistema PLEIADES.

## 3. Nao objetivos da primeira versao

- Recriar integralmente todas as funcionalidades de Codex, Claude Code ou Claude Cowork.
- Implementar um IDE completo.
- Exigir nuvem publica para funcionamento basico.
- Substituir o PLEIADES Server.
- Permitir execucao irrestrita de comandos no sistema operacional.
- Expor arquivos locais a outros nodos por padrao.
- Implementar faturamento, RBAC corporativo completo ou auditoria imutavel na primeira entrega, embora a arquitetura deva permitir esses recursos.

## 4. Personas

### 4.1 Usuario tecnico ou perito

Precisa conversar com modelos, analisar arquivos, gerar scripts, revisar documentos e executar tarefas assistidas sem enviar dados sensiveis para servicos externos.

### 4.2 Operador de nodo

Precisa verificar se a workstation esta registrada, segura, ativa, quais modelos estao compartilhados e se o servidor consegue despachar inferencias.

### 4.3 Administrador institucional

Precisa governar modelos, politicas, chaves, logs, permissao de ferramentas, retencao e integracao com o PLEIADES Server.

### 4.4 Desenvolvedor de workflows

Precisa criar skills, ferramentas, prompts e automacoes reutilizaveis para rotinas institucionais.

## 5. Principios de produto

- Sigilo por padrao: conteudo real de prompts, respostas e arquivos deve ser redigido ou nao armazenado salvo configuracao explicita.
- Controle local primeiro: o usuario deve entender quando um dado sera usado localmente, enviado ao servidor PLEIADES ou passado a uma ferramenta externa.
- Permissoes visiveis: leitura de arquivos, escrita de arquivos, execucao de comandos e acesso a rede devem ter fronteiras claras.
- Governanca institucional: escolhas locais nao podem burlar politicas centrais de modelos e seguranca.
- Experiencia direta: a tela inicial deve ser o ambiente de trabalho, nao uma landing page.
- Extensibilidade pragmatica: skills, ferramentas e provedores devem ser adicionaveis sem redesenhar o produto.
- Observabilidade sem vazamento: diagnosticos devem ajudar suporte e auditoria sem capturar dados sensiveis indevidos.

## 6. Contexto tecnico atual

O PLEIADES v0 ja possui:

- PLEIADES Server em FastAPI com registry, scheduler e dispatcher.
- PLEIADES Node headless em Python.
- Runtime local via Ollama.
- Registro de nodo, heartbeat e execucao local via `POST /local/execute`.
- Governanca por dual whitelist: modelo aprovado centralmente e compartilhado localmente.
- Separacao de credenciais: Admin API Key, Node Token e Application API Key.
- Politica `REDACTED` por padrao para prompts, respostas e payloads.
- Verificacoes de seguranca para Ollama local.
- Ponto de integracao para futura UI desktop em `pleiades-node/app/desktop_ui.py`.

O roadmap ja antecipa uma fase de harness com skills locais, skills centralizadas, workflows, automacoes, MCP, plugins, cofre de segredos, gateway local e hardening corporativo.

## 7. Referencia de harness: Pi

O Pi, disponivel em `pi.dev`, se apresenta como um harness agentico minimo e extensivel. Em 2026-06-24, a documentacao publica destaca:

- Modos interativo, print/JSON, RPC e SDK.
- Extensoes, skills, prompt templates e temas.
- Historico em arvore e compartilhavel.
- Suporte a muitos provedores e modelos, incluindo Ollama.
- Arquivos de instrucao como `AGENTS.md` e `SYSTEM.md`.
- Customizacao de contexto, compactacao e injecao dinamica por extensoes.
- Recursos como subagentes, plan mode, permission gates, path protection, sandboxing e MCP trataveis por extensoes ou pacotes, nao necessariamente no core.

Recomendacao: tratar o Pi como motor de harness acoplavel, inicialmente via RPC ou processo filho, e encapsula-lo atras de uma camada PLEIADES. A interface desktop e as politicas de seguranca nao devem depender de detalhes internos instaveis do Pi.

Fontes:

- https://pi.dev/
- https://github.com/earendil-works/pi

## 8. Visao da solucao

O aplicativo desktop devera ser composto por cinco camadas:

1. UI Desktop: interface grafica para chat, sessoes, arquivos, ferramentas, status do nodo e configuracoes.
2. Core local PLEIADES: registro, heartbeat, runtime de inferencia local, politicas de modelos, armazenamento local e integracao com servidor.
3. Harness agentico: orquestracao de conversas, contexto, ferramentas, skills, historico, compactacao e execucao de planos.
4. Sandbox e permissionamento: controle de filesystem, comandos, rede, segredos e aprovacao humana.
5. Adaptadores de inferencia: Ollama/local, PLEIADES Server, e futuramente llama.cpp, vLLM, LM Studio Server e outros.

## 9. Stack recomendada

### 9.1 Linguagem e runtime

- Python 3.11+ como runtime principal.
- FastAPI ou API local equivalente para comunicacao interna entre UI, Node e harness.
- `httpx` com `trust_env=False` para chamadas sensiveis, seguindo o padrao atual.
- `pydantic` para configuracao e contratos de dados.

### 9.2 UI desktop

Opcoes recomendadas para avaliacao:

- PySide6/PyQt6: melhor para aplicacao desktop nativa, distribuicao corporativa e controle de componentes.
- NiceGUI com empacotamento desktop: menor distancia em relacao ao ponto de integracao atual, bom para prototipo rapido.
- Tauri + frontend web + backend Python: interface mais polida, mas aumenta complexidade por misturar Rust/JS/Python.

Recomendacao inicial: prototipar com NiceGUI ou PySide6. Para um produto visualmente refinado no estilo Codex, PySide6 ou Tauri tendem a oferecer mais controle de experiencia; para menor risco tecnico imediato, NiceGUI pode acelerar o MVP.

### 9.3 Harness

- Pi como processo gerenciado ou biblioteca, preferencialmente via RPC/stdin-stdout.
- Camada `PleiadesHarnessAdapter` para traduzir mensagens, ferramentas, permissoes e eventos entre Pi e PLEIADES.
- Adaptador de modelo PLEIADES expondo modelos locais e distribuidos como provedores selecionaveis pelo harness.

### 9.4 Armazenamento local

- SQLite para sessoes, configuracoes, indices locais, auditoria local e cache.
- Diretorio de dados por usuario:
  - macOS/Linux: `~/.pleiades/`
  - Windows: `%APPDATA%/Pleiades/`
- Segredos em keychain/Credential Manager/Secret Service quando disponivel.

## 10. Requisitos funcionais

### RF-001: Registro e identidade do nodo

Prioridade: obrigatorio

O aplicativo deve registrar a workstation no PLEIADES Server usando Node Token, obter ou reutilizar `node_id`, armazenar a identidade local e manter compatibilidade com o fluxo atual.

Criterios de aceite:

- O usuario consegue configurar `PLEIADES_API_URL` e Node Token pela UI ou arquivo de configuracao.
- O app mostra estado: nao configurado, registrando, ativo, degradado, desconectado ou bloqueado.
- O `node_id` persiste entre reinicios.

### RF-002: Heartbeat e inventario de modelos

Prioridade: obrigatorio

O aplicativo deve enviar heartbeats periodicos com modelos locais detectados, modelos compartilhados e estado de seguranca do runtime local.

Criterios de aceite:

- O servidor recebe heartbeats compativeis com o contrato existente.
- A UI mostra modelos locais, modelos compartilhados e modelos bloqueados por politica.
- O usuario entende por que um modelo nao esta disponivel.

### RF-003: Governanca de modelos

Prioridade: obrigatorio

O app deve aplicar dual whitelist: um modelo so pode ser usado ou compartilhado quando permitido localmente e aprovado centralmente, respeitando o estado seguro do nodo.

Criterios de aceite:

- Modelo local nao aprovado centralmente nao aparece como disponivel para inferencia governada.
- Modelo aprovado centralmente mas nao compartilhado localmente aparece como nao compartilhado.
- Mudancas de politica central sao refletidas sem reinstalar o app.

### RF-004: Chat local simples

Prioridade: obrigatorio

O aplicativo deve oferecer uma tela de chat para conversar com modelos locais.

Criterios de aceite:

- Usuario escolhe modelo local disponivel.
- Usuario envia mensagens e recebe respostas.
- Mensagens sao acrescidas de historico recente, para permitir interacao mais assertiva com modelo de IA.
- Sessoes podem ser nomeadas, retomadas e excluidas.
- Conteudo sensivel segue configuracao de armazenamento e redacao.

### RF-005: Chat via PLEIADES Server

Prioridade: obrigatorio

O aplicativo deve permitir usar modelos remotos/distribuidos via PLEIADES Server com Application API Key, sem reutilizar Node Token para inferencia.

Criterios de aceite:

- Chamadas de inferencia usam Application API Key.
- Node Token nunca autoriza chat.
- A UI diferencia claramente modelo local direto, modelo local governado e modelo remoto/distribuido.

### RF-006: Seletor de provedor/modelo

Prioridade: obrigatorio

O usuario deve poder escolher, por thread/sessao, entre inferencia local, inferencia via servidor PLEIADES e provedores adicionais permitidos pela politica do projeto.

Criterios de aceite:

- O seletor mostra nome do modelo, origem, disponibilidade e restricoes.
- O app impede selecao de modelos bloqueados.
- A troca de modelo durante uma thread/sessao preserva o historico.
- O modelo selecionado fica registrado na thread/sessao e pode sobrescrever o modelo padrao do projeto.

### RF-007: Harness agentico

Prioridade: obrigatorio para MVP agentico

O app deve oferecer um modo agentico no qual o assistente pode observar arquivos permitidos, propor edicoes, executar ferramentas autorizadas e manter historico de trabalho.

Criterios de aceite:

- Usuario escolhe uma pasta de trabalho.
- O harness recebe apenas os caminhos e conteudos permitidos.
- Escritas em arquivos exigem aprovacao ou politica explicita.
- Execucao de comandos e rede seguem permissoes da sandbox.

### RF-008: Integracao com Pi

Prioridade: recomendado

O app deve integrar o Pi como backend de harness, mantendo uma fronteira clara entre UI PLEIADES, politicas PLEIADES e runtime Pi.

Criterios de aceite:

- O app inicia, monitora e encerra o processo Pi quando necessario.
- Eventos de streaming, tool calls, mensagens e erros sao convertidos para o modelo interno PLEIADES.
- O app pode operar sem Pi em modo chat basico.
- Falha do Pi nao derruba o Node/heartbeat.

### RF-009: Historico em arvore

Prioridade: desejavel

O usuario deve poder voltar a uma mensagem anterior, criar um ramo de conversa e continuar a partir dali.

Criterios de aceite:

- A UI permite visualizar e alternar ramos.
- Cada ramo preserva modelo, contexto, permissoes e artefatos gerados.
- Exportacao respeita politica de redacao.

### RF-010: Workspaces locais

Prioridade: obrigatorio para harness

O app deve permitir cadastrar pastas de trabalho locais como projetos/workspaces, com permissoes por pasta.

Criterios de aceite:

- Usuario adiciona/remove projetos/workspaces selecionando uma pasta raiz no computador, ao estilo OpenAI Codex.
- Cada projeto/workspace tem politica de leitura, escrita, execucao, rede, skills e inferencia.
- Cada thread/sessao pertence a zero ou um projeto/workspace.
- O app nunca le arquivos fora do projeto/workspace sem permissao explicita.

### RF-011: Explorador de arquivos contextual

Prioridade: desejavel

O app deve oferecer uma area lateral para navegar arquivos do workspace, selecionar arquivos para contexto e revisar alteracoes propostas.

Criterios de aceite:

- Usuario pode anexar arquivos ao contexto.
- Arquivos grandes sao resumidos ou indexados de forma controlada.
- Alteracoes propostas aparecem em diff antes de serem aplicadas.

### RF-012: Ferramentas locais

Prioridade: obrigatorio para harness

O harness deve ter acesso a ferramentas padrao com permissoes configuraveis:

- listar arquivos;
- ler arquivos;
- buscar texto;
- aplicar patches;
- executar comandos permitidos;
- rodar testes;
- gerar artefatos em diretorios permitidos.

Criterios de aceite:

- Cada ferramenta possui descricao, escopo, entradas, saidas e politica de permissao.
- Ferramentas perigosas sao bloqueadas por padrao.
- A UI mostra quando uma ferramenta esta em execucao.

### RF-013: Permission gates

Prioridade: obrigatorio

Operacoes sensiveis devem passar por aprovacao humana ou politica preconfigurada.

Operacoes sensiveis incluem:

- escrita ou remocao de arquivos;
- execucao de comandos;
- acesso a rede;
- uso de segredos;
- envio de conteudo ao servidor;
- exportacao de sessoes.

Criterios de aceite:

- O usuario ve comando, destino, arquivos afetados e motivo antes de aprovar.
- Aprovacoes podem ser apenas uma vez, por sessao ou por regra.
- O app registra decisoes de permissao sem armazenar conteudo sensivel indevido.

### RF-014: Sandbox local

Prioridade: obrigatorio

O app deve isolar operacoes agenticas de acordo com as capacidades do sistema operacional.

Recomendacao por plataforma:

- macOS: sandbox por processo, perfis restritos, permissao explicita de pastas e opcionalmente containers.
- Linux: bubblewrap, namespaces, containers ou politica equivalente.
- Windows: job objects, ACLs, AppContainer ou estrategia equivalente.

Criterios de aceite:

- Por padrao, o agente so acessa o workspace selecionado.
- Comandos nao herdam segredos do ambiente salvo allowlist.
- Rede e filesystem externo podem ser bloqueados.

### RF-015: Skills locais e centralizadas

Prioridade: desejavel para MVP, obrigatorio pos-MVP

O app deve instalar, carregar e gerenciar skills locais e, quando autorizado, skills distribuidas pelo PLEIADES Server.

Criterios de aceite:

- Skills possuem metadados: nome, versao, origem, permissoes, hash e assinatura quando aplicavel.
- O usuario pode instalar pacotes globais de skills em um diretorio local gerenciado pelo aplicativo.
- O usuario pode atualizar, desabilitar e remover pacotes globais de skills.
- Skills centralizadas podem ser habilitadas/desabilitadas por politica.
- Projetos/workspaces podem definir um conjunto padrao de skills habilitadas.
- Cada thread/sessao pode selecionar quais skills serao aplicadas, herdando ou sobrescrevendo o conjunto padrao do projeto/workspace.
- Skills nao executam codigo arbitrario sem permissao.

### RF-016: Templates de prompt e instrucoes de projeto

Prioridade: desejavel

O app deve suportar instrucoes globais, instrucoes por workspace e templates reutilizaveis.

Criterios de aceite:

- Arquivos de instrucao sao mostrados ao usuario.
- Usuario pode ativar/desativar instrucoes por sessao.
- O app informa quais instrucoes influenciaram uma resposta.

### RF-017: Politica de inferencia por projeto e thread

Prioridade: obrigatorio para harness

O app deve permitir definir, por projeto/workspace e por thread/sessao, quais destinos de inferencia sao permitidos.

Modos minimos:

- `local_only`: apenas modelos instalados localmente e executados pelo runtime local aprovado.
- `pleiades_server_allowed`: modelos locais e modelos remotos/distribuidos via PLEIADES Server.
- `pi_authenticated_providers_allowed`: provedores autenticados no Pi via `/login`, como Codex/OpenAI ou outros provedores permitidos pela politica institucional.

Criterios de aceite:

- Cada projeto/workspace possui uma politica de inferencia padrao.
- Cada thread/sessao herda a politica do projeto/workspace, podendo reduzir permissoes sem aprovacao adicional.
- A ampliacao de permissao de inferencia exige aprovacao explicita e deve respeitar politica central.
- A UI diferencia claramente inferencia local, inferencia via PLEIADES Server e inferencia via provedores autenticados no Pi.
- Antes de enviar conteudo de arquivos a um destino nao local, o app mostra o destino, o modelo/provedor e o escopo de dados.
- Provedores autenticados no Pi via `/login` sao tratados como destino externo salvo se uma politica institucional disser o contrario.

### RF-018: Automacoes locais

Prioridade: futuro

O app deve permitir automacoes como verificacoes periodicas, relatorios, rotinas de ingestao e tarefas agendadas, sempre com permissoes explicitas.

Criterios de aceite:

- Automacoes possuem dono, agenda, escopo, logs e botao de pausa.
- Tarefas agendadas nao podem ampliar permissao sem nova aprovacao.

### RF-019: Observabilidade local

Prioridade: obrigatorio

O aplicativo deve mostrar status operacional: servidor, nodo, Ollama/runtime local, modelos, jobs, uso de recursos, erros recentes e politicas ativas.

Criterios de aceite:

- Usuario ve diagnosticos sem abrir terminal.
- Logs tecnicos podem ser exportados com redacao.
- Erros de conectividade e politica tem mensagens acionaveis.

### RF-020: Atualizacao e empacotamento

Prioridade: obrigatorio para distribuicao

O app deve ser empacotavel para macOS, Windows e Linux, com instalador, assinatura quando aplicavel e estrategia de atualizacao.

Criterios de aceite:

- Instalacao nao exige ambiente Python manual.
- Configuracoes e sessoes sobrevivem a atualizacoes.
- Atualizacoes podem ser desabilitadas ou controladas por TI.

### RF-021: Modo offline

Prioridade: obrigatorio

O aplicativo deve funcionar parcialmente sem conexao ao PLEIADES Server.

Criterios de aceite:

- Chat local continua funcionando quando permitido.
- O app sinaliza que governanca central esta indisponivel.
- Compartilhamento de modelos e inferencia remota ficam indisponiveis ou seguem politica em cache com TTL.

## 11. Requisitos nao funcionais

### RNF-001: Privacidade

Dados de arquivos, prompts e respostas nao devem ser enviados ao servidor ou persistidos em claro sem politica explicita.

### RNF-002: Seguranca

O app deve manter a separacao entre credenciais de nodo, aplicacao e administracao. Segredos devem migrar de arquivo local para cofre do sistema operacional.

### RNF-003: Auditoria

O app deve registrar eventos de seguranca e permissoes sem capturar conteudo sensivel por padrao.

Eventos minimos:

- registro de nodo;
- alteracao de whitelist local;
- uso de Application API Key;
- concessao/negacao de permissao;
- execucao de ferramenta;
- acesso a rede;
- aplicacao de patch;
- exportacao de sessao.

### RNF-004: Performance

- A UI deve permanecer responsiva durante inferencia e tool calls.
- Streaming de tokens deve iniciar assim que disponivel.
- Operacoes de indexacao de workspace devem rodar em background e ter limite de CPU/IO.

### RNF-005: Robustez

Falhas em Pi, Ollama, servidor ou rede nao devem derrubar o aplicativo inteiro.

### RNF-006: Portabilidade

O app deve suportar macOS, Windows e Linux, ainda que o MVP possa priorizar uma plataforma piloto.

### RNF-007: Acessibilidade

Interface deve suportar teclado, contraste adequado, temas claro/escuro e textos legiveis.

### RNF-008: Internacionalizacao

O app deve iniciar em portugues, mas a arquitetura de UI deve permitir ingles e outros idiomas.

### RNF-009: Manutenibilidade

O codigo deve separar UI, core PLEIADES, harness, sandbox e adaptadores de runtime.

### RNF-010: Testabilidade

Contratos de modelo, permissoes, sandbox, redacao e integracao servidor-node devem ter testes automatizados.

## 12. Requisitos de interface

### 12.1 Estrutura principal

A tela principal deve conter:

- barra lateral de threads/sessoes e projetos/workspaces;
- area central de conversa;
- painel de contexto/ferramentas;
- seletor de modelo/provedor;
- seletor de skills ativas na thread/sessao;
- status discreto do nodo e do servidor;
- acesso rapido a configuracoes.

### 12.2 Abas ou modos

Modos recomendados:

- Chat: conversa direta com modelo.
- Agente: trabalho sobre projeto/workspace com ferramentas.
- Node: status operacional do nodo.
- Modelos: modelos locais, compartilhamento e politica.
- Skills: instalacao global, atualizacao e selecao de pacotes de skills.
- Atividade: jobs, logs e auditoria local.
- Configuracoes: servidor, credenciais, privacidade, sandbox, atualizacoes.

### 12.3 Estilo visual

Direcao visual:

- inspirado em Codex: calmo, focado, tecnico e de alta legibilidade;
- layout denso mas organizado;
- pouca ornamentacao;
- diferenciar estados com cor e icones, nao com texto excessivo;
- suporte nativo a tema claro/escuro.

### 12.4 Estados essenciais

O app deve representar claramente:

- nodo ativo;
- servidor desconectado;
- runtime local inseguro;
- modelo bloqueado;
- permissao pendente;
- comando em execucao;
- diff aguardando aprovacao;
- erro recuperavel;
- modo offline.

## 13. Arquitetura proposta

```text
Desktop UI
   |
   v
Local App Controller
   |
   +-- PLEIADES Node Core
   |      +-- registration
   |      +-- heartbeat
   |      +-- local runtime adapter
   |      +-- server inference client
   |
   +-- Harness Service
   |      +-- Pi RPC adapter
   |      +-- session manager
   |      +-- context manager
   |      +-- skill/tool registry
   |
   +-- Permission Service
   |      +-- policy engine
   |      +-- approval UI
   |      +-- audit events
   |
   +-- Sandbox Service
   |      +-- filesystem guard
   |      +-- command runner
   |      +-- network guard
   |      +-- secret guard
   |
   +-- Local Store
          +-- SQLite
          +-- encrypted secrets/keychain
          +-- redacted logs
```

## 14. Contratos principais

### 14.1 Session

Campos minimos:

- `session_id`
- `title`
- `mode`: `chat` ou `agent`
- `project_id`
- `workspace_id`
- `provider`
- `model`
- `inference_policy`
- `enabled_skill_ids`
- `created_at`
- `updated_at`
- `storage_policy`
- `redaction_policy`

### 14.2 Project/Workspace

Campos minimos:

- `project_id`
- `workspace_id`
- `name`
- `root_path`
- `default_provider`
- `default_model`
- `default_inference_policy`
- `default_skill_ids`
- `read_policy`
- `write_policy`
- `command_policy`
- `network_policy`
- `allowed_tools`

### 14.3 SkillPackage

Campos minimos:

- `skill_package_id`
- `name`
- `version`
- `origin`: `local`, `global`, `pleiades_server`, `repository`
- `install_path`
- `enabled`
- `hash`
- `signature_status`
- `declared_permissions`
- `installed_at`
- `updated_at`

### 14.4 ThreadSkillSelection

Campos minimos:

- `session_id`
- `skill_package_id`
- `enabled`
- `source`: `project_default`, `thread_override`, `policy_required`

### 14.5 ToolCall

Campos minimos:

- `tool_call_id`
- `session_id`
- `tool_name`
- `arguments_redacted`
- `status`
- `requires_approval`
- `approval_decision`
- `started_at`
- `finished_at`
- `error_redacted`

### 14.6 ModelEndpoint

Campos minimos:

- `model_id`
- `display_name`
- `provider`: `local`, `pleiades_server`, `pi_authenticated_provider`, `future_provider`
- `runtime`: `ollama`, `pleiades`, `llama_cpp`, `vllm`, etc.
- `available`
- `blocked_reason`
- `context_window`
- `capabilities`

### 14.7 InferencePolicy

Campos minimos:

- `inference_policy_id`
- `scope`: `project` ou `session`
- `mode`: `local_only`, `pleiades_server_allowed`, `pi_authenticated_providers_allowed`
- `allowed_providers`
- `allowed_model_patterns`
- `requires_confirmation_for_non_local_content`
- `source`: `local_user`, `project_default`, `central_policy`

## 15. Politicas de seguranca

### 15.1 Credenciais

- Node Token: apenas registro, heartbeat e operacoes de nodo.
- Application API Key: inferencia via PLEIADES Server.
- Admin API Key: nao deve ser exigida para uso comum do desktop.
- Segredos de ferramentas: armazenados em cofre local e injetados apenas em processos autorizados.

### 15.2 Dados

Por padrao:

- nao armazenar prompt/resposta em claro;
- nao logar payload bruto;
- nao exportar sessoes sem confirmacao;
- nao indexar arquivos fora do workspace;
- nao enviar conteudo de arquivos ao servidor sem confirmacao/politica.

### 15.3 Execucao de comandos

Comandos devem ser classificados:

- seguros por padrao: leitura nao destrutiva dentro do workspace;
- requerem aprovacao: testes, formatadores, geradores, comandos com escrita;
- bloqueados por padrao: remocao destrutiva, escalacao de privilegio, acesso irrestrito a rede, alteracao de configuracao global.

### 15.4 Rede

Rede deve ser bloqueavel por sessao/workspace. Quando habilitada, destinos devem poder ser limitados por allowlist.

## 16. Fases sugeridas

### Fase 1: Desktop Node

- UI basica.
- Registro e heartbeat.
- Status do servidor e do runtime local.
- Lista de modelos.
- Whitelist local.
- Chat local simples.
- Chat via PLEIADES Server com Application API Key.

### Fase 2: Harness MVP

- Projetos/workspaces locais por selecao de pasta raiz.
- Integracao inicial com Pi via RPC/processo.
- Ferramentas: listar, ler, buscar e aplicar patch.
- Permission gates.
- Diff antes de escrita.
- Historico de threads/sessoes.
- Selecao de modelo, politica de inferencia e skills por thread/sessao.

### Fase 3: Sandbox forte

- Isolamento por plataforma.
- Politicas persistentes de comando, rede e filesystem.
- Politicas persistentes de inferencia por projeto/workspace.
- Auditoria local.
- Segredos via keychain/Credential Manager/Secret Service.

### Fase 4: Skills e workflows

- Gerenciador global de pacotes de skills.
- Skills locais.
- Skills centralizadas pelo PLEIADES Server.
- Selecao de skills por projeto/workspace e por thread/sessao.
- Templates institucionais.
- Workflows periciais.
- Exportacao governada.

### Fase 5: Produto corporativo

- Instaladores assinados.
- Atualizacao controlada.
- RBAC institucional.
- mTLS ou canal seguro reforcado.
- PullQueueTransport para WAN/NAT.
- Observabilidade avancada.

## 17. MVP recomendado

O MVP deve entregar:

- Aplicativo desktop Python empacotavel.
- Registro/heartbeat compativel com o Node atual.
- Tela de status operacional do nodo.
- Governanca de modelos com dual whitelist.
- Chat local e chat via servidor.
- Projetos/workspaces locais por selecao de pasta raiz.
- Modo agente com Pi acoplado.
- Selecao de modelo por thread/sessao.
- Politica de inferencia por projeto/workspace e thread/sessao.
- Gerenciador inicial de skills, com instalacao global e selecao por thread/sessao.
- Ferramentas basicas de leitura/busca/escrita por patch.
- Permission gates para escrita, comandos e envio ao servidor.
- Armazenamento local com redacao por padrao.

## 18. Riscos e mitigacoes

### Risco: Pi muda API ou contrato

Mitigacao: usar adaptador PLEIADES isolado, preferir RPC/SDK documentado e manter modo chat sem Pi.

### Risco: sandbox incompleta entre plataformas

Mitigacao: definir nivel minimo comum, endurecer por plataforma e bloquear operacoes sensiveis quando isolamento nao estiver disponivel.

### Risco: vazamento acidental de arquivos

Mitigacao: permission gates, allowlist de workspaces, redacao por padrao, logs redigidos e UI clara de destino dos dados.

### Risco: complexidade de UI desktop em Python

Mitigacao: prototipo rapido em NiceGUI ou PySide6, validacao visual cedo e separacao rigorosa entre UI e core.

### Risco: conflito entre autonomia agentica e governanca institucional

Mitigacao: politicas centrais sempre prevalecem, com fallback local conservador quando o servidor estiver indisponivel.

## 19. Questoes em aberto

- O app deve substituir totalmente o Node headless ou o Node headless deve continuar como modo sem UI?
- A primeira plataforma alvo sera macOS, Windows ou Linux?
- A UI deve ser PySide6/PyQt6, NiceGUI ou Tauri com backend Python?
- O Pi sera dependencia obrigatoria, opcional ou vendorizada?
- Quais operacoes agenticas devem ser permitidas no piloto?
- O servidor PLEIADES deve distribuir skills e politicas ja no MVP?
- Quais origens de pacotes de skills serao permitidas no piloto?
- O conteudo de sessoes deve ser armazenado localmente em claro, criptografado ou apenas redigido?
- O piloto aceitara Ollama como unico runtime local?
- O app podera usar provedores autenticados no Pi via `/login` quando uma politica institucional permitir?
- Provedores autenticados no Pi via `/login` serao sempre tratados como externos para fins de alerta e auditoria?

## 20. Definicao de pronto

Uma versao piloto estara pronta quando:

- instalar e iniciar sem terminal na plataforma alvo;
- registrar-se no PLEIADES Server;
- listar modelos locais e modelos governados;
- executar chat local e via servidor;
- operar em modo offline limitado;
- abrir um projeto/workspace local por selecao de pasta raiz;
- selecionar modelo, politica de inferencia e skills por thread/sessao;
- executar uma tarefa agentica simples com leitura, busca, diff e patch aprovado;
- bloquear operacoes fora da politica;
- registrar auditoria redigida;
- preservar segredos de forma adequada para piloto;
- possuir testes automatizados para contratos criticos;
- ter documentacao de instalacao, configuracao e limites de seguranca.
