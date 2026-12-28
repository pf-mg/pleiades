# Modelos pelo Painel, páginas Cluster e Workers

Tradução da seção "Models from the Panel" de [operations.md](../operations.md). Em caso de divergência, vale o texto em inglês.

Um administrador instala e remove modelos de um worker na página Workers do Painel (`/ui/pleiades-fleet?worker=<id>`, aba Modelos e botão "Adicionar modelo"). O Gateway nunca se conecta a um worker: ele manda a ordem pelo WebSocket do próprio worker, e o Worker_Agent executa `ollama pull` ou `ollama delete`.

## O que acontece

1. O Painel pede ao Gateway uma verificação prévia (`POST /pleiades/admin/workers/<id>/model-push/preflight`). O Gateway confere, nesta ordem, o nome do modelo (`[espaço/]nome[:tag]`), se o modelo não é de nuvem (`:cloud` ou `-cloud`), o estado no Catálogo, o disco livre do worker menos a reserva de armazenamento e se o modelo cabe na VRAM utilizável. Nada é enviado ao worker.
2. Um modelo que não cabe (`too_large`) ou cuja VRAM é desconhecida (`unknown_vram`) precisa de confirmação do administrador: o Painel mostra o aviso e um segundo passo com uma caixa de seleção, e só então envia `POST .../model-push` com os códigos de aviso confirmados. Um modelo de nuvem, ou que precisa de mais disco do que o worker tem, é recusado mesmo com confirmação.
3. O Gateway envia `model_push` ao worker. O worker informa `model_push_progress` e, no fim, `model_push_result`. Um download sem progresso por 5 minutos, ou que dure mais de 4 horas, é interrompido. Se o worker desconectar, a operação fica `interrupted` por 30 minutos e o Gateway retoma o mesmo download até 3 vezes quando ele voltar.
4. Só um download roda por vez em cada worker. O download de uma alocação e o de um envio usam o mesmo bloqueio no agente. Enquanto um envio roda, o Painel desativa "Adicionar modelo" e mostra uma barra de progresso com botão de cancelar.
5. Uma remoção (`DELETE .../workers/<id>/models/<modelo>`) é recusada com `model_allocated` enquanto o modelo está em uma alocação e com `model_busy` enquanto um job o usa.

## Alocação do administrador

`PUT /pleiades/admin/workers/<id>/allocation` substitui a alocação inteira. Em um worker com dono, os modelos ficam ativos na hora e não sobra nenhuma linha `pending_owner` (o dono continua usando `allocation set` na máquina). A aba Modelos envia o conjunto inteiro quando o administrador salva.

## Pausa

A aba Configurações inicia uma pausa com uma das cinco durações fixas (30 minutos, 1, 2, 4 ou 8 horas) com `POST /pleiades/admin/workers/<id>/pause` e encerra qualquer pausa antes do prazo, com confirmação, com `POST /pleiades/admin/workers/<id>/resume`. A aba mostra quem pausou, o início, a duração escolhida e o prazo. Veja [Pausar um worker](#pausar-um-worker). O escopo de uso (`somente o dono` ou `todo o cluster`) de um worker com dono aparece só para leitura: apenas o dono o altera.

## Pausar um worker

Quem está na máquina do worker pausa o fornecimento da GPU para o cluster por um tempo fixo, e a pausa termina sozinha. Um administrador pausa a utilização de um worker pelas mesmas regras. Texto em inglês: [operations.md](../operations.md#pausing-a-worker).

```sh
python -m cli pause --for 30m     # 30m, 1h, 2h, 4h ou 8h
python -m cli status              # mostra "Paused: yes, until <hora>, <restante> left"
python -m cli resume              # encerra agora uma pausa do dono
```

- **Cinco durações, no máximo 8 horas.** `pause --for` aceita exatamente `30m`, `1h`, `2h`, `4h` e `8h`. O Gateway recusa qualquer outro valor (`invalid_pause_duration`) e um pedido sem duração (`pause_duration_required`). Nenhuma configuração aumenta o máximo de 8 horas, e nenhuma rota prolonga uma pausa ativa.
- **`pause` sem `--for` é recusado.** O comando mostra os cinco valores, não muda nada e termina com status 2. Um valor fora da lista é recusado do mesmo jeito.
- **O Gateway guarda o prazo.** Ele calcula o prazo com o próprio relógio ao aceitar o pedido e encerra a pausa sozinho em até 10 segundos depois do prazo (evento `worker.pause_expired`), mesmo com o worker desligado ou com o Gateway reiniciado. Só vale o relógio do Gateway: um relógio errado no worker ou no navegador não prolonga, encurta nem encerra a pausa. Se o Gateway não responde, `pause --for` falha e não cria pausa local.
- **Enquanto a pausa está ativa**, o Gateway não envia job ao worker, deixa terminar os jobs em andamento, mantém a alocação e não conta os modelos do worker como capacidade (eles saem de `GET /v1/models`, dos números "cabe em", do cartão de VRAM e dos candidatos de `auto`). O próprio worker também recusa um job com `worker_paused`. A pausa fica gravada no worker e sobrevive a reinício do agente ou da máquina; a cada conexão vale o estado do Gateway, nos dois sentidos.
- **O dono continua usando o Pleiades como cliente.** Com a mesma chave, cota e modelos, `auto` e os modelos do cluster seguem funcionando. Um pedido a `minha-gpu/<modelo>` responde 503 com `own_worker_paused` até a pausa acabar.
- **Um administrador pausa qualquer worker**, com dono ou sem dono, na aba Configurações do detalhe do worker. O Painel oferece as mesmas cinco durações e o Gateway aplica o mesmo limite de 8 horas. O administrador também encerra qualquer pausa, com uma confirmação que nomeia o worker e o tempo restante. O dono não encerra uma pausa do administrador: `resume` responde `pause_set_by_admin`.
- **Uma pausa por vez.** Uma segunda pausa com outra ativa é recusada com `already_paused` e o tempo restante. Encerre a primeira ou espere o fim, e então pause de novo.
- **Envio, remoção e atualização continuam.** Um envio de modelo, uma remoção e uma atualização automática são aceitos com o worker pausado (a atualização começa quando o worker está ocioso).
- **Auditoria.** `worker.pause_started` (ator, duração, prazo), `worker.pause_ended` (ator `owner` ou `admin`, tempo restante) e `worker.pause_expired` (ator `system`).
- **Depois da atualização não existe pausa.** A migração cria as colunas da pausa vazias e o agente descarta uma pausa local sem prazo (o `paused` sem limite de uma versão anterior). Cada dono pausa de novo, agora com limite.
- **Escopo de uso é outra configuração.** `use-scope owner|cluster` diz quem pode usar um worker com dono. Não tem prazo e uma pausa nunca o altera.

## Escopo de uso

O comando `use-scope owner|cluster` (e `register --use-scope`, e `-UseScope` no instalador) diz quem pode usar um worker com dono: `owner`, só o dono; `cluster`, todo o cluster, com o dono em primeiro lugar. O Painel mostra "Escopo de uso: somente o dono" ou "Escopo de uso: todo o cluster" só para leitura, e um worker sem dono aparece com a etiqueta "Cluster". O comando antigo e a opção antiga não existem mais.

## Remover um worker

A aba Configurações pede o nome do worker, revoga o token, muda o estado para `revoked` e mantém o histórico. Um envio ativo é cancelado antes, e os dois eventos vão para o log de auditoria.

## Configurações do Gateway

Variáveis de ambiente, todas opcionais.

| Variável | Padrão | Efeito |
| --- | --- | --- |
| `PLEIADES_REGISTRY_READER` | ligado | Desliga o leitor de registro. Sem ele nada é lido de um registro e todos os números ficam `unknown`, então cada envio precisa de confirmação. |
| `PLEIADES_REGISTRY_MIRROR` | registro público | Host de um espelho de registro. É o único host de onde o leitor e os workers podem baixar. Uma credencial nele nunca vai para log, auditoria ou resposta. |
| `PLEIADES_REGISTRY_CACHE_TTL_SECONDS` | `3600` | Por quanto tempo o cache guarda os metadados de um modelo. Um registro fora do ar é respondido com uma entrada antiga. |
| `PLEIADES_CURATED_MODELS_FILE` | `server/workers/curated_models.json` | A lista sugerida no seletor (no máximo 50 entradas). O arquivo é lido a cada pedido, então editar não exige reiniciar. |
| `PLEIADES_STORAGE_RESERVE_GB` | `10` | Disco que o worker mantém livre depois de um download. |
| `PLEIADES_VRAM_CONTEXT_TOKENS`, `PLEIADES_VRAM_KV_GIB_PER_BILLION` | ver `server/workers/model_registry.py` | Contexto e sobrecarga do cache KV na estimativa de VRAM. |
| `PLEIADES_AUTO_UPDATE`, `PLEIADES_AUTO_UPDATE_CHECK_SECONDS`, `PLEIADES_AUTO_UPDATE_BOUND_SECONDS` | ver [worker-auto-update.pt-BR.md](worker-auto-update.pt-BR.md) | Atualização automática do Worker_Agent. |

## Dados da página Cluster

`GET /pleiades/admin/overview?range=24h|7d|30d` alimenta os cartões, os quatro gráficos e os alertas. Usa agregação SQL sobre `usage` e `jobs` (nunca a coluna `payload`), o índice `usage (at)` das migrações `0013` e `0014` e um cache de 30 segundos por período, compartilhado por todos os Painéis abertos. Não há configuração. Um gráfico cuja consulta falha aparece como indisponível, e as outras seções continuam carregando.

## Ordem de implantação

1. Implante o Gateway primeiro. Ele recusa um worker que não informa as capacidades `model_push`, `auto_update` e `timed_pause` (erro `agent_too_old`) e não tem alternativa para um agente antigo, então um worker de uma versão anterior desconecta até ser instalado de novo. As migrações `0014` a `0016` rodam na inicialização e só adicionam colunas, tabelas e índices, sem reescrever dados (a `0013` é a migração de identidade, descrita no Cutover, e já deve ter sido aplicada). Nenhuma pausa existe depois delas.
2. Gere os Worker_Bundles com o agente novo e instale nos dois workers piloto com o Instalador. Cancele o registro de cada worker piloto e registre de novo com um código de registro novo, que o dono aceita, para que nada da versão anterior seja lido. Esta é a última atualização manual. As versões seguintes chegam pela atualização automática.
3. O Painel vai na mesma imagem do Gateway (`deploy/Dockerfile.gateway`). Nada mais é implantado para ele.

## Teste de aceitação em um worker piloto

Envie um modelo pequeno. Envie um modelo com aviso de ajuste e confirmação. Cancele um download. Remova o modelo. Confira o log de auditoria de cada passo. Confira uma atualização automática. Pause o worker por 30 minutos, encerre a pausa pelo Painel e confira o log de auditoria.
