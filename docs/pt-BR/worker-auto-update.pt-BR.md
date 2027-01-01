# Atualização automática do Worker_Agent

Tradução da seção "Worker auto-update" de [operations.md](../operations.md). Em caso de divergência, vale o texto em inglês.

O Worker_Agent se atualiza sozinho a partir do Worker_Bundle que o Gateway serve. Ninguém recebe pergunta e nenhuma janela abre.

## Como a versão é carimbada

A versão dos bundles e do `manifest.json` é o campo `version` de `worker/pyproject.toml`. Ela precisa ser igual a `VERSION` em `worker/cli/agent.py`, que é a Agent_Version enviada no `hello`. O `scripts/build-worker-bundle.py` para com erro quando os dois números diferem, e `tests/worker/test_auto_update.py` confere o mesmo. O agente só se atualiza para uma versão do manifesto **maior** que a sua. Por isso, uma mudança que precisa chegar aos workers sobe os dois números no mesmo commit. Esta versão é a `1.1.1`; a anterior à atualização automática era a `1.0.0`. Uma versão tem até quatro componentes numéricos, comparados como números (`1.10.0` é mais nova que `1.9.9`, `1.1` é igual a `1.1.0`). Qualquer outro texto, como `1.1.0-rc1`, não é versão e nunca conta como mais nova.

## O que o agente faz (Windows)

1. Ao conectar e depois a cada hora (`PLEIADES_AUTO_UPDATE_CHECK_SECONDS`, de 60 s a 7 dias), lê `https://<host>:4001/worker-bundles/manifest.json` pela mesma conexão verificada do Installer (o Trust_Bundle). Uma leitura ou um download que falha é repetido após 1, 2, 4 minutos e assim por diante, até 6 horas, e não conta como tentativa.
2. Para uma versão mais nova que ainda não tentou, baixa o bundle `windows-x64` para `%LOCALAPPDATA%\Pleiades\worker\update`, confere o tamanho e o SHA-256 do manifesto (a mesma verificação do `install.ps1`), descompacta em `app.staged`, ao lado de `app` (nenhuma entrada pode sair da pasta e links são recusados) e confere a assinatura Authenticode de `pleiades-worker.exe` e `pleiades-workerw.exe` (status `Valid`, assinante "Python Software Foundation", o interpretador original do python.org que o bundle carrega). Qualquer verificação que falha apaga os arquivos, informa `failed` e encerra a tentativa daquela versão.
3. Espera até não haver Active_Push, download de alocação nem medição, para de aceitar jobs (as vagas fecham e o worker não fica pausado), deixa terminar os jobs em andamento e recusa um `model_push` com `worker_updating`. Um worker em pausa com prazo também se atualiza quando está ocioso.
4. Grava `update-pending.json` na pasta de estado, informa `updating`, inicia o `pleiades-worker-swap.ps1` (copiado para `update\`, sem janela) e encerra. O auxiliar espera o agente sair, renomeia `app` para `app.rollback` e `app.staged` para `app`, e inicia a tarefa agendada `pleiades-worker`. A tarefa, as pastas e os executáveis são os mesmos de uma instalação.
5. O novo build grava `update-ok.json` depois que o Gateway aceitou a conexão (o primeiro `policy`) e informa `current`. Se o arquivo não aparecer em `PLEIADES_AUTO_UPDATE_BOUND_SECONDS` (padrão 300 s, de 60 s a 1 hora), o auxiliar para o novo build, devolve `app.rollback` para `app`, grava `update-result.json` e inicia a tarefa de novo. O agente restaurado informa `rolled_back` (`no_reconnect`) e não tenta mais aquela versão. `app.rollback` fica até a próxima atualização.

Cada versão é tentada uma vez. Uma tentativa `failed` ou `rolled_back` bloqueia aquela versão até o manifesto indicar uma maior (`update_attempted_version` no arquivo de configuração). `PLEIADES_AUTO_UPDATE=false` no Gateway desliga a frota: a mensagem `policy` avisa cada agente, que então não baixa nem instala nada e descarta uma atualização preparada. O auxiliar escreve `logs\update.log` na pasta de estado (horários, nomes de pasta e códigos, sem token).

## O que o Gateway mostra

`GET /pleiades/admin/agent-update` lista cada worker com `agent_version`, `update_state` (`current`, `outdated`, `updating`, `failed`, `rolled_back`, `disabled`), `outdated` (verdadeiro também com a atualização automática desligada) e a última tentativa. `GET /pleiades/admin/workers/<id>/agent-update` acrescenta as dez últimas tentativas. `workers.update_state` e `update_attempts` guardam os mesmos dados, e cada tentativa que termina grava um evento de auditoria `worker.agent_update` (ator `system`: versão alvo, estado final, código e versão do agente).

## Limites

- Linux: a instalação padrão pertence ao root, e o usuário do serviço não consegue renomeá-la nem reiniciar a unidade. Por isso o agente não se atualiza lá e o worker aparece como `outdated` até ser instalado de novo com `install.sh`. O `pleiades-worker-swap.sh` tem os mesmos passos do auxiliar PowerShell e funciona onde a pasta de instalação é gravável e a unidade pode ser reiniciada, mas nada o inicia ainda. O próximo passo é um gancho `ExecStartPre=+` do root na unidade.
- A primeira atualização exige um worker que já contenha este código. Um worker instalado com a versão anterior à `1.1.0` precisa ser instalado de novo uma vez.
- Uma queda de energia entre as duas renomeações deixa sem a pasta `app`; instale o worker de novo.
- O Gateway encerra uma tentativa que ficou `updating` quando chega o próximo `hello` (`current` se a versão alcançou o alvo, `rolled_back` caso contrário). Nenhum temporizador faz isso para um worker que nunca volta.
