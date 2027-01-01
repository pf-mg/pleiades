# Inferência distribuída: runtimes, estados e backend externo
Tradução das seções "Distributed inference" de [architecture.md](../architecture.md), "Distributed inference: runtimes, states and External_Backend" de [operations.md](../operations.md) e dos itens correspondentes de [security.md](../security.md). Em caso de divergência, vale o texto em inglês.
O Pleiades tem dois fornecedores de modelos atrás de um único provedor LiteLLM (`pleiades`): os Workers nas máquinas dos usuários e o External_Backend, um serviço HTTP com API compatível com a da OpenAI. Os hooks de autenticação, admissão e medição rodam antes de qualquer um dos caminhos, então os dois fornecedores seguem as mesmas regras.
## Contrato de runtime (Worker)
O Worker_Core fala com um runtime só por meio de um `RuntimeAdapter` (`worker/runtimes/base.py`): `discover`, `catalog`, `load`, `unload`, `memory`, `stream_chat` e `capabilities`. Cada trecho do stream traz `content` e `reasoning` em campos separados.
| Adaptador | Gerenciado pelo Worker | Observações |
|---|---|---|
| `llamacpp` | Sim | Um processo `llama-server` por modelo carregado, em loopback, com porta e chave aleatórias. Todas as camadas na GPU, sem CPU. O contexto é fixado ao iniciar o processo; mudar o contexto reinicia o processo. |
| `ollama` | Não (detectado) | O Worker usa um Ollama já instalado. Nunca descarrega um modelo que não carregou, a menos que o dono habilite o descarregamento, e então só depois do tempo ocioso. `num_gpu` continua 999. |
| `vllm` | Não | Só Linux, igual ao que era, exceto pelo contrato. |
- **Versão fixa do llama.cpp.** O Worker baixa só a tag de `worker/runtimes/llamacpp_pin.json`, com um SHA-256 por arquivo (builds CUDA 12 e CUDA 13). Confere o hash antes de extrair, instala ao lado da versão atual, roda uma checagem de início e só então troca o ponteiro `current`. Nunca pede a última versão.
- **Só GPU.** A regra de encaixe, o planejador e os adaptadores aceitam apenas a colocação completa na memória de vídeo NVIDIA. `fit_basis` guarda `gpu` e nada mais.
- **Planejador de VRAM** (`worker/cli/vram_planner.py`, puro e neutro quanto ao runtime). O orçamento é a memória de vídeo total menos a reserva. Um modelo só carrega quando os já carregados mais o planejado cabem no orçamento. O tamanho planejado cresce com o contexto e com os slots. O planejador escolhe o maior contexto suportado que cabe, nunca encurta um pedido (um pedido maior que o contexto carregado é recusado como `context_too_large`) e não descarrega um modelo residente por ociosidade. Um modelo que informa bytes fora da memória de vídeo é descarregado e fica `unavailable` com o motivo `offloaded`. Um estado de segurança (`ok`, `degraded`, `cooldown`) lê a memória de vídeo livre a cada 5 segundos, não aceita job novo em `degraded` e só se recupera acima de um limite maior que o que o disparou.
- **Mudanças no protocolo são aditivas.** `hello.runtimes` aceita uma lista de nomes ou uma lista de objetos (`name`, `version`, `managed`, `backend`, `status`). `hello.models[]` ganha `format`, `quantization`, `context_loaded`, `fit_basis` e `state`, todos opcionais. `chunk` ganha `reasoning`, opcional. O Gateway ignora tipos de mensagem e campos desconhecidos, aceita o runtime `llamacpp` antes de qualquer bundle anunciá-lo e mantém os campos de `assign`. Workers da versão 1.1.0 continuam funcionando.
## Estados do Worker
Um worker tem quatro configurações independentes, e o Gateway decide a elegibilidade por lista de permissão: um valor que o código não conhece torna o worker inelegível.
| Configuração | Valores | Efeito |
|---|---|---|
| Compartilhamento | `private`, `shared` | `private` atende só o dono. `shared` atende o cluster, com os jobs do dono primeiro. |
| Disponibilidade | `active`, `paused`, `offline`, `revoked` | Só `active` recebe jobs. A pausa dura de 30 minutos a 8 horas e termina sozinha ou quando o dono retoma. Revogar fecha a conexão e apaga o token. |
| Agenda | faixas de dia da semana e minutos (`worker_schedules`) | Havendo agenda, os jobs do cluster vão ao worker só dentro dela. |
| Escopo de modelos | `authorized`, `not_authorized` por modelo (`worker_model_scope`), com limite de concorrência opcional | Um worker compartilhado atende um job do cluster só para um modelo autorizado e nunca acima do limite. |
Um worker é elegível para um job do cluster em um modelo só quando o compartilhamento é `shared`, a disponibilidade é `active`, não há pausa, o horário está dentro da agenda, o modelo está `authorized` e o status de encaixe é `fits`. A função `serves_cluster` (`server/governance/model_catalog.py`) guarda essa regra e a fila a usa. A migração que cria o escopo copia os modelos atuais dos workers compartilhados como `authorized`, então nada muda na atualização.
## Identificadores de modelo e rotação de token
- **Public_Model_Id.** Um modelo tem o mesmo nome em todo worker: `família:tamanho-quantização`, por exemplo `qwen3:8b-q4_k_m`. As funções puras estão em `server/governance/model_id.py`. Quando o identificador não pode ser derivado, o modelo fica `pending_approval` até um administrador informá-lo.
- **Rotação de token.** Um worker tem até dois hashes de token válidos (`token_hash`, `next_token_hash`) com prazos. `POST /pleiades/admin/workers/{id}/rotate` cria o próximo token, o worker o recebe na mensagem `token_rotate`, e a primeira conexão com o novo token o promove e apaga o hash antigo. A sobreposição é limitada por `PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS` (padrão 24).
## External_Backend
O External_Backend (`server/backends/`) é um serviço HTTP com API compatível com a da OpenAI. Quem conecta é o Gateway; o backend não conecta ao Gateway.
| Módulo | Função |
|---|---|
| `registry.py` | Backends e instâncias (`external_backends`, `backend_instances`). A chave de API fica cifrada com o auxiliar de segredos existente. |
| `client.py` | Um cliente HTTP por instância. Envia `x-api-key` quando há chave, confere o certificado em `https` e também confia no pacote da Platform_CA. |
| `sync.py` | Lê `/models` a cada intervalo e reconcilia `backend_models`. Um id listado só é publicado quando é o nome real do modelo servido: ids do conjunto de recusa de apelidos genéricos e de mercado (`PLEIADES_BACKEND_ALIAS_DENY`) são descartados e, quando vários ids têm o mesmo `root`, fica o primeiro. Um 404 para um nome publicado dispara uma sincronização imediata. |
| `limiter.py` | Contador de pedidos em andamento por instância, com o limite de concorrência. Um limitador cheio recusa na hora e nunca espera. |
| `health.py` | Disjuntor. A instância fica `unavailable` após N falhas em uma janela e volta a `available` após uma sondagem bem-sucedida. |
| `dispatcher.py` | Acha a instância do modelo, pega uma vaga no limitador, chama o cliente, converte os erros e libera a vaga. |
Uma instância tem um tipo: `chat`, `ocr` ou `speech`. Um modelo de backend também tem linhas em `models` e `model_profiles`, que começam em `pending_approval`, então aprovação, cotas e painel funcionam como para os modelos dos workers. O Auto lê os modelos de backend aprovados como candidatos: a capacidade é o limite de concorrência, a carga é o contador em andamento dividido por ele, uma instância `unavailable` não dá candidato e um modelo só de OCR é escolhido apenas quando o pedido pede OCR.
- **Raciocínio.** `server/provider/reasoning.py` lê `reasoning_content`, `reasoning` ou `thinking` de um delta e devolve conteúdo e raciocínio separados. O texto de raciocínio nunca entra em `content` e conta como saída no uso.
- **OCR.** Uma instância de OCR é uma instância de chat cujo modelo tem a capacidade `ocr`. O limite de entrada é `max_input_tokens` do perfil, conferido antes da chamada.
- **Transcrição.** `POST /v1/audio/transcriptions` (`server/backends/transcribe.py`) faz autenticação e admissão, com os segundos estimados pelo tamanho do arquivo e por `PLEIADES_STT_MIN_BYTES_PER_SECOND`. Envia o corpo multipart a uma instância de fala e fecha a conta com o `duration` da resposta `verbose_json`. Os tokens ponderados são os segundos vezes `PLEIADES_STT_TOKENS_PER_SECOND`. A rota é registrada antes da rota do LiteLLM para o mesmo caminho. O áudio passa em fluxo e nunca é gravado em disco. Arquivos acima de `PLEIADES_STT_MAX_BYTES` são recusados.
- **Canal sem criptografia.** Nesta fase as instâncias são acessadas em `http` puro. O tráfego entre o Gateway e uma instância, inclusive a chave de API e o prompt, não é criptografado. O painel mostra um aviso para cada URL base `http`. HTTPS e a chave de API já são suportados no código, e o canal continua sem criptografia até a organização habilitar HTTPS nas instâncias.
- **Configurações.** `PLEIADES_BACKEND_SYNC_SECONDS`, `PLEIADES_BACKEND_BREAKER_FAILURES`, `PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS`, `PLEIADES_BACKEND_PROBE_SECONDS`, `PLEIADES_BACKEND_ALIAS_DENY`, `PLEIADES_STT_TOKENS_PER_SECOND`, `PLEIADES_STT_MAX_BYTES`, `PLEIADES_STT_MIN_BYTES_PER_SECOND`.
## Local_API e diagnóstico
O Worker oferece um canal de controle local sem porta TCP: um named pipe `\\.\pipe\pleiades-worker` no Windows (acesso do usuário atual e do SYSTEM) e um socket Unix no Linux (`$XDG_RUNTIME_DIR/pleiades-worker.sock` no modo de usuário, `/run/pleiades-worker/api.sock` no modo de sistema, com modo 0660 e o grupo `pleiades-worker`). Fala linhas JSON e oferece `status`, `models`, `pause` e `resume`. `python -m cli status --json` usa a Local_API e, sem ela, lê o `status.json`. `python -m cli doctor` confere `nvidia-smi`, o driver, cada runtime, a confiança na Platform_CA, um handshake TLS e um `hello` de teste, com saída sem segredos. O Rocket Desktop usa a Local_API para mostrar status, modelos e disponibilidade.
## Operação
- **Registrar um External_Backend.** No painel, abra Backends, crie um backend e adicione uma instância por serviço: tipo `chat`, `ocr` ou `speech`, a `base_url`, uma chave de API opcional e o limite de concorrência. Em anotações e chamados use um nome reservado de exemplo, como `http://backend.example.test:8000/v1`, nunca um host real. O Gateway lê `/models` de cada instância a cada `PLEIADES_BACKEND_SYNC_SECONDS`, publica os nomes reais e cria cada modelo como `pending_approval`. Aprove como qualquer outro modelo, defina `multiplier` e `max_input_tokens`, e ele entra nas cotas e no Auto.
- **Falhas.** Uma instância cheia responde na hora com erro de ocupado. Após `PLEIADES_BACKEND_BREAKER_FAILURES` falhas em `PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS` a instância fica `unavailable` e não recebe pedidos; uma sondagem a cada `PLEIADES_BACKEND_PROBE_SECONDS` a recoloca após um sucesso.
- **Girar o token de um worker.** `POST /pleiades/admin/workers/<id>/rotate`. O worker grava o novo token e a próxima conexão com ele encerra a rotação.
- **Estados.** `use-scope owner` é `private` e `use-scope cluster` é `shared`. `pause --for` e `resume` controlam a pausa. Agenda e escopo de modelos ficam na visão do Worker, no painel.
## Segurança
- A elegibilidade é uma lista de permissão (ver "Estados do Worker"). Um worker `private` atende só o dono.
- O Worker baixa só a tag fixada do llama.cpp e confere o SHA-256 de cada arquivo antes de extrair. Cada `llama-server` escuta só em loopback, com porta e chave aleatórias, e a chave não vai para os logs. Os modelos rodam só na GPU.
- Um token girado convive com o antigo por um tempo limitado; depois só vale o novo. Revogar um worker fecha a conexão e apaga o token.
- A Local_API é um named pipe ou um socket Unix e não abre porta TCP.
- A chave do External_Backend fica cifrada e vai em `x-api-key`. Todo pedido passa antes por autenticação, admissão e medição, com a mesma cota dos modelos dos workers. Os limites de entrada são conferidos antes da chamada. O áudio nunca é gravado em disco.
- **Canal sem criptografia:** o prompt, o áudio e a chave de API cruzam a rede sem criptografia enquanto a instância usar `http`. Use só em uma rede que você controla e habilite HTTPS nas instâncias assim que a organização permitir.
## Ordem de implantação
Primeiro o Gateway e as migrações, depois o novo bundle do Worker, por último a seção do Rocket Desktop. Cada marco pode ser implantado sozinho, e nada é implantado antes de o responsável pedir.
| Marco | Conteúdo |
|---|---|
| M0 | Registro de decisão, CI no Windows e no Linux |
| M1 | Servidor: elegibilidade por lista de permissão, `llamacpp` aceito, migrações 0017 a 0019, Public_Model_Id, normalização de raciocínio, rotação de token |
| M2 | External_Backend: registro, sincronização, despachante, saúde, painel, cota |
| M3 | Auto com candidatos de backend e relatório de avaliação |
| M4 | Refatoração do Worker_Core: contrato de runtime, Ollama detectado, planejador de VRAM |
| M5 | Adaptador gerenciado do llama.cpp |
| M6 | Modos do instalador, Local_API, `status --json`, `doctor`, atualização automática no Linux |
| M7 | Seção do Rocket Desktop e exibição do raciocínio, exibição do raciocínio no Rocket Web |
| M8 | Rota de transcrição |
As migrações são numeradas, aditivas e reversíveis: 0017 `worker_safety`, 0018 `catalog_normalization`, 0019 `worker_scope_and_tokens`, 0020 `external_backends`. Como o Gateway ignora o que não conhece e aceita `llamacpp` cedo, um worker antigo continua funcionando enquanto o Gateway é atualizado primeiro. Para voltar atrás, implante a imagem anterior: as migrações são aditivas, então o Gateway antigo ignora as novas colunas e tabelas. A decisão de manter desligados os retries, fallbacks e estratégias de roteamento do LiteLLM está em [decisions.md](../decisions.md) (ADR 17).
