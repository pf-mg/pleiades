# F12 — Importação de CLIs como ferramentas governadas

**Status:** Fase 0 (spike Obsidian read-only) implementada em 2026-07-12 — ver §14A; fases 1–4 pendentes (dependem de decisões de contrato)  
**Data:** 2026-07-12  
**Ordem de implementação:** após F7 Fase 3 (gates, origem e hash); o spike read-only pode ser antecipado  
**Requisitos relacionados:** RF-012 (ferramentas locais), RF-013 (permission gates),
RF-014 (sandbox), RF-015 (pacotes globais), RF-019 (observabilidade), RF-020
(dependências externas)  
**Documentos relacionados:** `feature-f7-ferramentas.md`,
`feature-f3-conhecimento-local-okf.md`, `feature-f6-automacoes.md`,
`feature-f9-exportacao-importacao-de-recursos.md`,
`feature-f10-registro-de-recursos.md`, `pacotes-de-dominio-e-edicoes.md`

---

## 1. Decisão

O PLEIADES deve permitir que uma CLI já instalada na máquina seja registrada como uma
**integração de CLI** e que comandos explicitamente aprovados dessa integração sejam
expostos ao agente como ferramentas F7 tipadas e governadas.

Uma CLI **não é entregue diretamente ao modelo** e não vira um shell genérico. Ela é o
backend de execução de uma ou mais tools:

```text
CLI instalada
  + manifesto/adaptador revisado
  + bindings tipados de parâmetros → argv
  + declaração de permissões e efeitos
  + parser de saída
        ↓
tools F7 atômicas, habilitáveis por projeto/conversa
```

Exemplo: importar a CLI do Obsidian não cria uma ferramenta
`executar_obsidian(comando_livre)`. Cria ferramentas separadas como
`obsidian_buscar_notas`, `obsidian_ler_nota` e, somente após gates de escrita,
`obsidian_criar_nota`.

O modelo continua vendo JSON Schema e chamando function tools. O usuário ganha acesso ao
ecossistema de CLIs sem escrever wrappers Python/Node para cada comando, enquanto o
harness preserva validação, autorização, logs, timeout, cancelamento e auditoria.

## 2. Por que CLIs se coadunam com a F7

O motor atual da F7 já executa subprocessos com `spawn`, `cwd` do workspace, ambiente
reduzido, timeout, cancelamento e captura de stdout/stderr. A diferença é o protocolo:

| Aspecto | Tool F7 atual | CLI comum |
|---|---|---|
| Entrada | JSON por `stdin` | argumentos em `argv`, flags, posicionais ou `chave=valor` |
| Contrato para o agente | JSON Schema no `tool.json` | normalmente ajuda textual; raramente schema portável |
| Saída | JSON ou texto conforme manifesto | texto, JSON, JSONL, CSV ou arquivo |
| Configuração | seção `config` + cofre do harness | arquivos próprios, keychain, variáveis ou login prévio |
| Segurança | permissões declaradas por tool | geralmente implícita no comando executado |
| Unidade de exposição | uma tool por pacote | uma CLI pode conter dezenas ou centenas de comandos |

Portanto, o encaixe não exige substituir a F7: exige uma camada que traduza de forma
declarativa os argumentos tipados da tool para `argv` e normalize a saída da CLI.

### 2.1 Relação com skills e MCP

- **Skill:** ensina quando e como usar uma capacidade; não executa a CLI.
- **Tool F7:** é o contrato tipado, governado e auditável visto pelo modelo.
- **CLI:** é uma possível implementação local da tool.
- **MCP:** continua útil para servidores que oferecem descoberta dinâmica, resources,
  sessões longas, transporte remoto, streaming ou notificações. Não é obrigatório quando
  a capacidade já existe como programa local não interativo.

CLI e MCP não são categorias concorrentes em todos os casos. O critério é operacional:
uma CLI madura e instalada pode ser a integração mais simples; um serviço remoto ou
stateful pode continuar mais adequado como MCP ou API própria.

## 3. Evidência prática: Obsidian CLI

A CLI oficial do Obsidian é um bom caso de referência porque:

- oferece leitura, busca e escrita programática no vault;
- documenta uso por automações e ferramentas agênticas;
- possui comandos atômicos como `search`, `read`, `create`, `unresolved` e `diff`;
- permite saída JSON em operações como busca;
- depende de estado externo: no modo desktop, o aplicativo Obsidian deve estar aberto;
- inclui comandos muito poderosos, como `eval` e ferramentas de desenvolvimento, que não
  devem ser importados automaticamente.

A conclusão é dupla: CLIs podem fornecer excelente superfície de integração, mas o
harness precisa selecionar comandos, fixar contexto e negar capacidades perigosas. A
existência de `help` ou autocomplete não equivale a um contrato seguro para um agente.

### 3.1 Nem toda CLI é importável como tool

Catálogos amplos como `awesome-cli-apps` mostram que o rótulo CLI abrange programas com
modelos operacionais muito diferentes. Antes da descoberta de comandos, o importador deve
classificar a integração:

| Classe | Características | Tratamento no PLEIADES |
|---|---|---|
| **Verde — batch/filter** | execução finita, não interativa, argumentos explícitos, stdout estruturável | importação direta; melhor candidata ao MVP |
| **Amarela — cliente stateful/rede** | login, configuração global, app GUI, daemon ou serviço externo já ativo | adaptador curado, diagnóstico e gates específicos |
| **Vermelha — TUI/shell/servidor** | requer terminal interativo, aceita código/comando livre, inicia serviço, abre túnel ou controla sistema | não importar como tool comum; exige integração especializada ou fica proibida |

Subtipos relevantes:

- **filter:** recebe stdin e devolve stdout; compatível quando entrada/saída forem limitadas;
- **batch:** processa argumentos/arquivos e termina; caso ideal;
- **app bridge:** controla um aplicativo já aberto, como Obsidian; exige precondição;
- **network client:** consulta ou altera serviço remoto; exige destinos e efeitos;
- **daemon/server:** mantém processo/porta após a chamada; não cabe no lifecycle per-call;
- **TUI:** depende de PTY, cursor e interação humana; fora do MVP;
- **shell/task runner/eval:** permite execução arbitrária; proibido como importação genérica;
- **system controller:** altera SO, rede, processos ou dispositivos; requer integração
  especializada e política administrativa.

A classificação é feita por comando, não apenas por binário: uma mesma CLI pode oferecer
operações batch seguras e também TUI, daemon, `eval` ou publicação externa.

## 4. Escopo

### Objetivos

1. Registrar uma CLI externa sem copiar seu binário por padrão.
2. Associar à CLI um manifesto de integração com versão, comandos permitidos, schemas,
   bindings de argumentos, saída, permissões e efeitos.
3. Expor cada comando selecionado como uma tool F7 atômica.
4. Oferecer importação por adaptador curado, manifesto fornecido pelo time ou assistente
   de descoberta/revisão.
5. Detectar binário, versão, hash e pré-condições; desabilitar de forma segura quando a
   instalação mudar de forma incompatível.
6. Reusar habilitação por projeto/conversa, gates, cofre, auditoria, artefatos e Rotinas.
7. Permitir distribuição de adaptadores por F9/F10 e por pacotes de domínio sem distribuir
   binários ou credenciais de terceiros.

### Não objetivos

- entregar um terminal ou shell arbitrário ao modelo;
- converter automaticamente todo comando encontrado em `--help` em tool ativa;
- importar comandos interativos/TUI no MVP;
- automatizar login digitando senha, token ou MFA em nome do usuário;
- empacotar e redistribuir binários de terceiros sem análise de licença e assinatura;
- prometer compatibilidade com qualquer CLI sem adaptador revisado;
- substituir MCP, APIs ou conectores próprios quando estes forem a superfície correta.

## 5. Conceitos e armazenamento

### 5.1 Integração versus ferramenta

Uma `CliIntegration` representa o programa instalado e agrupa seus comandos. Cada
`CliCommandTool` representa uma operação exposta ao modelo.

```text
CliIntegration: Obsidian CLI
├── CliCommandTool: obsidian_buscar_notas       read-only
├── CliCommandTool: obsidian_ler_nota           read-only
├── CliCommandTool: obsidian_links_pendentes    read-only
└── CliCommandTool: obsidian_criar_nota         workspace_write / every_call
```

Esse agrupamento evita instalar vários pacotes duplicados para o mesmo binário e permite
diagnóstico, atualização e configuração únicos, mantendo habilitação granular por comando.

### 5.2 Layout proposto

```text
~/.pleiades/pi-home/agent/cli-integrations/
└── obsidian/
    ├── cli.json             # manifesto/adaptador importado
    ├── state.json           # caminho resolvido, versão, hash e diagnóstico local
    └── README.md            # documentação opcional do adaptador
```

O executável continua no local instalado pelo fornecedor. `state.json` é específico da
máquina e nunca é exportado; `cli.json` pode ser compartilhado por F9/F10.

## 6. Contrato proposto

O formato abaixo é ilustrativo; a implementação deve validá-lo com Zod em
`packages/contracts`.

```jsonc
{
  "format": "pleiades-cli-integration",
  "manifest_version": 1,
  "id": "obsidian",
  "title": "Obsidian CLI",
  "description": "Acesso governado a um vault Obsidian.",
  "adapter_version": "1.0.0",
  "binary": {
    "name": "obsidian",
    "platforms": ["darwin", "win32", "linux"],
    "architectures": ["arm64", "x64"],
    "version_args": ["version"],
    "version_pattern": "(?<version>[0-9]+\\.[0-9]+\\.[0-9]+)",
    "supported_versions": ">=1.0.0 <2.0.0"
  },
  "preconditions": {
    "requires_gui_app": "Obsidian",
    "interaction_mode": "app_bridge",
    "lifecycle": "per_call"
  },
  "context": {
    "cwd": "workspace",
    "bindings": {
      "vault": {
        "source": "project_knowledge_source",
        "required": true
      }
    }
  },
  "commands": []
}
```

### 6.1 Definição de comando

```jsonc
{
  "command_id": "search",
  "tool_name": "obsidian_buscar_notas",
  "title": "Buscar notas no Obsidian",
  "description": "Busca texto no vault Obsidian associado ao projeto.",
  "parameters": {
    "type": "object",
    "properties": {
      "consulta": { "type": "string", "minLength": 1 },
      "limite": { "type": "integer", "minimum": 1, "maximum": 100 }
    },
    "required": ["consulta"],
    "additionalProperties": false
  },
  "argv": [
    { "kind": "literal", "value": "search" },
    { "kind": "key_value", "key": "query", "parameter": "/consulta" },
    { "kind": "key_value", "key": "limit", "parameter": "/limite", "omit_if_missing": true },
    { "kind": "key_value", "key": "vault", "context": "vault" },
    { "kind": "literal", "value": "format=json" }
  ],
  "output": {
    "format": "json",
    "max_stdout_bytes": 2097152,
    "max_stderr_bytes": 131072,
    "artifact": "data_table"
  },
  "permissions": {
    "filesystem": "workspace_read",
    "network": { "scope": "none", "hosts": [] },
    "effects": ["read"]
  },
  "approval": "none",
  "timeout_seconds": 30
}
```

### 6.2 Bindings de `argv`

O adaptador não aceita uma string de shell nem templates livres. `argv` é uma lista de
bindings estruturados, convertida diretamente no array passado a `spawn` com
`shell: false`.

Tipos necessários:

| Binding | Exemplo produzido | Uso |
|---|---|---|
| `literal` | `search` | subcomando ou flag fixa |
| `positional` | `arquivo.pdf` | argumento posicional |
| `flag` | `--recursive` | booleano presente/ausente |
| `option` | `--limit`, `20` | flag e valor em argumentos separados |
| `key_value` | `query=texto` | CLIs como Obsidian |
| `repeat` | `--tag`, `a`, `--tag`, `b` | arrays repetíveis |
| `json` | `--payload`, `{...}` | objeto serializado como um único argumento |
| `stdin` | bytes/texto no stdin | apenas quando declarado e limitado |
| `context` | vault configurado | valor injetado pelo harness, invisível ao agente |

Referências a parâmetros usam JSON Pointer (`/arquivo`, `/itens/0/path`) para também
resolver caminhos aninhados — evolução necessária em relação ao `path_arguments` atual.

### 6.3 Permissões e efeitos

Permissão técnica e efeito de negócio são dimensões diferentes. Uma CLI pode não escrever
no workspace e ainda enviar um e-mail, publicar conteúdo ou alterar um sistema remoto.

```ts
type CliNetworkScope = 'none' | 'loopback' | 'institutional' | 'internet';
type CliEffect =
  | 'read'
  | 'create'
  | 'update'
  | 'delete'
  | 'send'
  | 'download'
  | 'scan_network'
  | 'start_service'
  | 'expose_service'
  | 'control_gui'
  | 'modify_system'
  | 'execute_code'
  | 'launch_app';
type CliApproval = 'none' | 'once_per_session' | 'every_call';
```

Regras:

- `read` local dentro do workspace pode executar sem gate, conforme F7.
- escrita, criação, atualização, exclusão, envio, varredura e execução de código exigem
  política explícita; efeitos irreversíveis usam `every_call`.
- iniciar serviço, expor porta/túnel, controlar GUI ou modificar o sistema nunca herda
  aprovação de uma operação read-only da mesma CLI.
- rede declara escopo e destinos; `network: true` sem destino não é suficiente.
- valores vindos de contexto não podem ser sobrescritos pelo modelo.
- comando sem declaração completa entra como **não confiável**, desabilitado, até revisão.

### 6.4 Saída

Preferência de importação:

1. JSON estável;
2. JSONL para streams/coleções;
3. CSV/TSV para resultado tabular;
4. texto com limite e normalização;
5. arquivo de saída somente quando declarado e aprovado.

O executor deve:

- adicionar flags fixas de JSON quando o adaptador as declarar;
- remover ANSI e caracteres de controle de saída textual;
- limitar stdout/stderr antes de acumular em memória;
- validar JSON contra `output_schema` opcional;
- mapear coleções para `data_table` quando configurado;
- enviar ao modelo apenas `model_text` compacto e manter o resultado completo no artefato;
- rejeitar saída binária em stdout no MVP;
- redigir segredos conhecidos antes de persistir logs;
- tratar exit codes esperados de forma declarativa, sem assumir que todo código diferente
  de zero significa a mesma coisa.

## 7. Arquitetura de execução

### 7.1 Fluxo

```text
modelo chama tool tipada
  → Pi valida JSON Schema
  → harness resolve integração, versão e contexto do projeto
  → calcula argv estruturado
  → valida caminhos, permissões, destino e efeito
  → apresenta gate quando necessário
  → spawn(binary, argv, { shell: false, env mínimo, cwd controlado })
  → normaliza stdout/stderr
  → ToolCall + AuditEvent + artefato
```

### 7.2 Integração com o registro da F7

`resolveSessionTools` achata os comandos habilitados de cada `CliIntegration` em entradas
de tool comuns. Duas opções de implementação são possíveis:

1. **Recomendada:** adicionar `execution.kind = 'cli'` ao registro interno e implementar
   `executeCli` no shim, compartilhando timeout, cancelamento, logs e artefatos com
   `executeSubprocess`.
2. **Spike/compatibilidade:** um adaptador Node genérico recebe o JSON por stdin usando o
   protocolo F7 atual, constrói o `argv` e chama a CLI. Isso permite provar o fluxo antes
   da alteração de contrato, mas não deve gerar um wrapper diferente para cada comando.

O estado persistido continua agrupado por integração; apenas o registro efêmero da sessão
é achatado. Assim, a UI e a auditoria conhecem tanto a tool chamada quanto a CLI de origem.

### 7.3 Ambiente e credenciais

- A CLI não herda o ambiente completo do Electron.
- Variáveis permitidas são declaradas no adaptador e revisadas na instalação.
- Segredos do cofre não devem ser passados em `argv`, pois podem aparecer em logs ou na
  lista de processos; usar stdin ou env específico quando inevitável.
- Preferencialmente, a CLI usa sua própria sessão autenticada/keychain, criada pelo usuário
  fora da conversa. O PLEIADES apenas diagnostica “autenticado/não autenticado”.
- Diretórios de configuração (`HOME`, `XDG_CONFIG_HOME`, perfis) precisam de política
  explícita: perfil normal do usuário ou perfil isolado do PLEIADES.
- Telemetria da CLI deve ser desabilitada quando houver opção documentada e política
  institucional que assim determine.

### 7.4 Binário, versão e atualização

Na importação, registrar:

- caminho canônico resolvido;
- plataforma e arquitetura suportadas pelo adaptador;
- nome e versão informados pela CLI;
- hash SHA-256 do executável ou launcher;
- origem declarada do adaptador;
- intervalo de versões suportadas;
- data do último diagnóstico.

Ao iniciar o app ou antes do primeiro uso, verificar se caminho, versão ou hash mudaram.
Mudança compatível gera aviso e atualização do diagnóstico; mudança incompatível ou
executável diferente desabilita a integração até nova revisão. Launchers que mudam a cada
update podem usar política de versão em vez de bloquear por hash, mas essa exceção deve
estar explícita no adaptador.

## 8. Modos de importação

### 8.1 Adaptador curado — recomendado

O PLEIADES ou o registro institucional fornece `cli.json` revisado para uma CLI conhecida.
O usuário seleciona o adaptador; o harness localiza o binário, verifica a versão e mostra
os comandos/permissões antes de instalar.

É o melhor modo para Obsidian, Git, GitHub CLI, Azure CLI, ExifTool, ffmpeg e CLIs
corporativas estáveis.

### 8.2 Manifesto fornecido pelo time/fornecedor

O usuário importa uma pasta ou arquivo `pleiades-cli-integration`. O fluxo é o mesmo de
F9/F10: origem, hash, assinatura, preview, compatibilidade, permissões e comandos.

O manifesto nunca carrega credenciais nem caminhos específicos da máquina.

### 8.3 Descoberta assistida

Para uma CLI sem adaptador:

1. usuário escolhe explicitamente o executável;
2. harness executa somente probes configuráveis e limitados, como `--version`, `--help`
   ou `help`, sem shell e com timeout curto;
3. importador classifica interação/lifecycle e rejeita TUI, shell/eval e servidor genérico;
4. parser sugere subcomandos e opções;
5. usuário escolhe comandos e corrige tipos/bindings;
6. permissões, efeitos e saída são declarados manualmente;
7. um teste read-only é executado com preview do `argv`;
8. o resultado é salvo como **rascunho não confiável** até revisão/assinatura.

O texto de ajuda é evidência auxiliar, não fonte normativa: formatos variam, opções podem
ser dinâmicas e a ajuda não descreve adequadamente efeitos ou rede.

### 8.4 Autodescrição futura

CLIs internas podem implementar um comando padronizado, por exemplo
`minha-cli --pleiades-manifest`, que emite o contrato completo. Isso torna a importação
quase automática, mas ainda exige preview, verificação da assinatura e aprovação das
permissões. Um eventual `--help-json` também pode ajudar na descoberta, sem substituir a
declaração de efeitos.

## 9. UI

### 9.1 Fluxo “Importar CLI…”

Na aba Ferramentas:

1. **Escolher origem:** catálogo curado, manifesto local ou descoberta assistida.
2. **Localizar CLI:** detecção no PATH ou seleção explícita do executável.
3. **Diagnóstico:** versão, caminho, hash, pré-condições, login e dependências.
4. **Classificar:** batch/filter, app bridge, rede, TUI, daemon, shell ou controlador.
5. **Selecionar comandos:** nenhum comando perigoso vem marcado por padrão.
6. **Revisar contrato:** nome da tool, parâmetros, `argv` sanitizado, saída, permissões,
   destinos e efeitos.
7. **Testar:** somente operação read-only ou dry-run declarado pelo adaptador.
8. **Instalar:** confirmação e auditoria; comandos ficam disponíveis para habilitação em
   projetos/conversas.

### 9.2 Card de integração

O card exibe:

- título, adaptador, versão e origem;
- binário resolvido e estado compatível/incompatível;
- pré-condições (“Obsidian precisa estar aberto”, “login necessário”);
- permissões agregadas da integração;
- lista de comandos com toggle individual;
- ações Testar, Revalidar, Abrir documentação, Exportar adaptador e Remover.

Na conversa, o tool call mostra a tool semântica e uma seção técnica recolhível com CLI,
versão, comando/argumentos redigidos, duração e exit code.

### 9.3 Limite de ferramentas no contexto

Uma CLI grande não deve expor centenas de comandos ao modelo. O usuário seleciona um
subconjunto por projeto/persona/conversa, e o harness pode impor limite configurável. É
preferível uma tool atômica por operação a uma tool genérica com `operation: string`, pois
schemas e gates ficam mais precisos.

## 10. Caso de referência: adaptador Obsidian

### 10.1 Contexto

- requisito: `obsidian` encontrado no PATH e versão compatível;
- no desktop, requisito adicional: app Obsidian aberto;
- `vault` é associado na configuração do projeto/conhecimento e injetado pelo harness;
- o agente não escolhe livremente outro vault;
- vault fora do workspace exige, futuramente, raiz externa governada; no MVP, o projeto
  deve usar o próprio vault ou uma wiki companheira dentro do workspace.

### 10.2 Comandos candidatos

| Tool | CLI conceitual | Efeito | Gate |
|---|---|---|---|
| `obsidian_buscar_notas` | `obsidian search … format=json` | read | nenhum no workspace |
| `obsidian_ler_nota` | `obsidian read …` | read | nenhum no workspace |
| `obsidian_listar_tarefas` | `obsidian tasks …` | read | nenhum no workspace |
| `obsidian_links_pendentes` | `obsidian unresolved …` | read | nenhum no workspace |
| `obsidian_comparar_versoes` | `obsidian diff …` | read | nenhum no workspace |
| `obsidian_criar_nota` | `obsidian create …` | create | `every_call` inicialmente |
| `obsidian_anexar_nota_diaria` | `obsidian daily:append …` | update | `every_call` inicialmente |

### 10.3 Comandos excluídos por padrão

- `eval`: execução arbitrária de JavaScript no contexto do Obsidian;
- comandos `dev:*`, DevTools e inspeção DOM/CSS;
- reload/instalação de plugins;
- comandos interativos/TUI;
- qualquer comando de remoção ou alteração em massa sem adaptador específico;
- operações de Sync/Publish até haver modelo claro de rede, autenticação e efeitos.

O pacote `pleiades-knowledge` pode distribuir esse adaptador junto às skills de uso do
Obsidian, sem distribuir o Obsidian nem modificar `.obsidian/`.

## 11. Segurança

### 11.1 Ameaças principais

| Ameaça | Controle |
|---|---|
| Injeção de shell por parâmetro | `spawn` com `shell: false`; bindings estruturados; nunca concatenar comando |
| Escape do workspace | JSON Pointer para caminhos; `realpath`; bloqueio de `..`, absoluto e symlink externo |
| Comando mais poderoso que o declarado | allowlist exata de subcomando/flags fixas; hash/versão do binário |
| Prompt ou TUI bloqueando o processo | stdin fechado por padrão; modo não interativo; timeout e SIGKILL |
| Daemon/túnel deixa processo ou porta ativos | lifecycle per-call obrigatório no MVP; bloquear `start_service`/`expose_service` genéricos |
| Exposição de segredos | cofre; env/stdin restrito; redação de logs; nunca segredo em `argv` |
| Saída excessiva/maliciosa | limites incrementais; parser; remoção ANSI; artefato separado do contexto |
| Rede oculta na CLI | destino/escopo declarado; sandbox de rede; default deny para adaptador desconhecido |
| Mudança de comportamento após update | versão suportada, hash e revalidação |
| CLI usa configuração global sensível | perfil explícito/isolado; aviso de escopo; auditoria |
| Tool genérica contorna gates | uma tool por operação; proibir comando e argumentos livres |

### 11.2 Regra de confiança

Há duas coisas independentes a confiar:

1. **o adaptador**, que afirma o que será executado;
2. **o binário**, que efetivamente executará.

Ambos precisam de origem, versão e hash. Adaptador assinado com binário trocado não é
suficiente; binário conhecido com adaptador permissivo também não.

### 11.3 Sandbox

No piloto read-only, as primeiras integrações podem rodar com as proteções atuais e escopo
reduzido. Para CLIs cyber, rede, arquivos não confiáveis ou escrita, a sandbox RF-014 é
pré-requisito: filesystem, rede e recursos precisam ser aplicados pelo harness/SO, não
apenas declarados pelo manifesto.

## 12. Auditoria e proveniência

Cada chamada registra, respeitando `payload_storage_policy`:

- integration id, adapter version e origem;
- tool/command id;
- caminho canônico, versão e hash do binário;
- `argv` redigido ou hash dos argumentos sensíveis;
- contexto injetado (projeto/vault/fonte), sem segredo;
- permissões, efeito e decisão do gate;
- início, duração, exit code, timeout/cancelamento;
- hash ou referência do resultado/artefato;
- stderr redigido e limitado.

Para ferramentas forenses, resultados tabulares seguem a proveniência definida em F7
§11.2: arquivo-fonte, SHA-256, página/tempo e método de extração.

## 13. Distribuição e pacotes de domínio

- F9 exporta o **adaptador**, README e metadados; não exporta executável, `state.json`,
  credenciais ou configuração local.
- Ao importar em outra máquina, o harness refaz detecção, versão, hash e diagnóstico.
- F10 pode distribuir adaptadores curados/assinados pelo registro institucional.
- `DomainPack` pode referenciar integrações de CLI como dependências. Exemplos:
  `pleiades-knowledge` → Obsidian CLI; `pleiades-cyber` → ferramentas de IOC, PCAP e logs.
- Licença e origem do binário são exibidas, mas sua instalação continua sendo realizada
  pelo fornecedor, administrador ou mecanismo corporativo aprovado.

## 14. Plano de implementação

### Fase 0 — spike Obsidian read-only

1. Adaptador genérico Node sobre o protocolo stdin JSON atual.
2. Detectar `obsidian`, versão e requisito de app aberto.
3. Expor somente busca, leitura e links pendentes.
4. Forçar JSON quando disponível, limitar saída e testar cancelamento.
5. Validar execução em projeto-vault e erro acionável quando app/binário estiver ausente.

### 14A. Notas do spike (Fase 0 — 2026-07-12)

Implementado como três pacotes F7 comuns em `docs/examples/tools/` (adaptador Node sobre
o protocolo stdin JSON, sem mudança de contrato): `obsidian_buscar_notas` (search,
`format=json`, tabela `data_table`), `obsidian_ler_nota` (read, truncado em 60k chars) e
`obsidian_links_pendentes` (unresolved verbose). Achados:

1. **A CLI é o próprio binário do app** (`/Applications/Obsidian.app/Contents/MacOS/Obsidian`
   no macOS); um comando `obsidian` no PATH só existe se o instalador registrar. O adaptador
   resolve: config `binario` → PATH → caminho padrão da plataforma.
2. **Interface confirmada como a spec previu:** argumentos `chave=valor` em posições
   separadas de argv (binding `key_value`), `vault=<nome>` para mirar o vault,
   `format=json` em search/unresolved. `spawn` sem shell funciona.
3. **App bridge com modo de falha silencioso:** com instalador desatualizado (ou app
   fechado/vault errado), a ponte responde **vazio com exit 0** — não há erro da CLI.
   O adaptador converte saída vazia em erro acionável (app aberto? vault exato? instalador
   atualizado?). Validado nesta máquina: instalador antigo + pacote 1.12.7 → só `help` e
   `vaults` funcionam; comandos de ponte exigem reinstalar com o instalador atual.
4. **Boilerplate no stdout:** a CLI mistura log do asar e aviso de instalador à saída (em
   stdout E stderr); o adaptador filtra essas linhas antes de parsear.
5. **Vault fixo via config F7** (campo `required`, invisível ao modelo) já cobre a
   necessidade de contexto injetado do MVP — sem contrato novo.
6. **Cancelamento:** o shim SIGKILLa o processo `node` do adaptador; como o adaptador usa
   `spawnSync`, o processo da CLI pode sobreviver como órfão por alguns segundos. Aceito no
   spike (chamadas curtas); o `executeCli` da Fase 1 deve matar a árvore de processos.
7. Erros acionáveis de vault ausente, caminho com `..` e binário inexistente validados via
   protocolo stdin; manifestos validados por teste vivo em `packages/contracts`
   (`tool-manifest.test.ts`).

### Fase 1 — contratos e executor CLI

1. `CliIntegrationManifest`, `CliCommandTool`, package/state e parsers Zod.
2. Bindings estruturados de `argv` e JSON Pointer.
3. `execution.kind = 'cli'` + `executeCli` sem shell.
4. Diagnóstico de caminho, versão, hash e pré-condições.
5. Flatten de comandos habilitados em `resolveSessionTools`.
6. Testes unitários de injeção, paths, arrays, limites e parsers de saída.

### Fase 2 — gestão e importação curada

1. Wizard “Importar CLI…”.
2. Cards agrupados e toggle por comando/projeto/conversa.
3. Preview/teste read-only.
4. Adaptadores de referência: Obsidian e uma CLI local simples com JSON estável.
5. Classificador de compatibilidade batch/filter/app bridge/rede/TUI/daemon/shell.
6. Auditoria completa de versão/binário/argv redigido.

### Fase 3 — gates e efeitos

1. Efeitos e aprovação por chamada/sessão.
2. Rede `loopback`/`institutional`/`internet` com allowlist.
3. Escrita no workspace e raízes externas governadas.
4. Perfil de configuração normal versus isolado.
5. Comandos Obsidian de escrita, inicialmente `every_call`.

### Fase 4 — compartilhamento e descoberta

1. Export/import por F9 e registro por F10.
2. Dependência em `DomainPack`.
3. Descoberta assistida por help/version.
4. Protocolo opcional `--pleiades-manifest` para CLIs internas.
5. Política de atualização/revalidação de adaptador e binário.

## 15. Critérios de aceite

- Importar adaptador Obsidian em máquina sem a CLI → diagnóstico acionável, nenhuma tool
  quebrada registrada no turno.
- CLI instalada e app fechado → tool falha rapidamente com orientação; não fica pendurada.
- CLI/comando classificado como TUI, shell/eval ou daemon genérico → importação como tool
  comum é bloqueada com explicação da alternativa necessária.
- Habilitar somente `obsidian_buscar_notas` → o modelo não vê leitura/escrita ou comandos
  excluídos.
- Parâmetro contendo metacaracteres de shell chega como um único `argv`; nenhum comando
  adicional é executado.
- Parâmetro de caminho que resolve fora do workspace/vault governado é bloqueado antes do
  spawn, inclusive por symlink.
- Saída JSON válida vira resultado/artefato; JSON inválido gera erro estruturado.
- stdout acima do limite interrompe a CLI e registra falha acionável sem exaurir memória.
- Mudança incompatível de versão/hash desabilita a integração até revisão.
- Comando de escrita mostra destino, efeito e preview; negativa do gate impede o spawn.
- Exportar/importar adaptador em outra máquina não leva binário, credenciais ou caminho
  local e exige novo diagnóstico.
- ToolCall/AuditEvent identifica tool, integração, adaptador e binário efetivo.

## 16. Questões em aberto

1. `execution.kind = 'cli'` entra no `ToolManifest` público ou apenas no registro interno?
2. Integrações aparecem como uma terceira aba ou como grupo dentro de Ferramentas?
3. Quais formatos de help serão suportados pela descoberta assistida no primeiro corte?
4. Como detectar de forma portátil que um aplicativo GUI requerido está pronto?
5. O perfil isolado da CLI será opt-in ou obrigatório para ferramentas institucionais?
6. Qual limite de comandos ativos por conversa equilibra capacidade e contexto do modelo?
7. Adaptadores curados poderão declarar instaladores corporativos ou apenas instruções?
8. Quando raízes externas governadas serão introduzidas para vaults fora do workspace?

## 17. Referências

- [Obsidian CLI](https://obsidian.md/cli) — comandos de leitura, busca, escrita,
  automação, saída JSON, uso agêntico e requisito do app desktop em execução.
- [Azure CLI — visão geral](https://learn.microsoft.com/en-us/cli/azure/what-is-azure-cli)
  — exemplo de CLI ampla com estrutura de subcomandos e JSON como saída padrão.
- [awesome-cli-apps](https://github.com/agarrharr/awesome-cli-apps) — catálogo usado para
  validar a diversidade entre filtros, clientes de rede, TUIs, daemons, servidores,
  controladores de sistema e ferramentas de produtividade.
- `feature-f7-ferramentas.md` — motor, manifesto, subprocessos e governança de tools.
- `pacotes-de-dominio-e-edicoes.md` — distribuição futura de integrações em pacotes de
  gestão do conhecimento e cyber.
