---
type: "Explanation"
title: "Recursos: skills, ferramentas e applets"
description: "Três formas de acrescentar capacidades ao PLEIADES Harness, diferenciadas pela ativação e pela execução."
tags: ["explanation", "recursos", "ferramentas", "applets", "skills"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "explanation"
---

# Recursos: skills, ferramentas e applets

Skills, ferramentas e applets ampliam o que o harness consegue fazer sem exigir uma nova
compilação do aplicativo. Eles ficam próximos na interface porque compartilham instalação,
habilitação, distribuição e auditoria. Isso não significa que sejam intercambiáveis: a
diferença principal está em **quem os ativa e onde o trabalho acontece**.

## Três formas de capacidade

| Recurso | Conteúdo principal | Quem ativa | Onde acontece |
|---|---|---|---|
| Skill | instruções e método em `SKILL.md` | o modelo, quando a tarefa combina; o usuário escolhe antes quais estão disponíveis | no raciocínio agêntico do Pi, que lê as instruções sob demanda |
| Ferramenta F7 | operação e parâmetros em `tool.json` | o modelo solicita uma chamada | no harness, com argumentos validados, logs, limites e permission gates |
| Applet | face visual declarada pelo pacote | o humano abre pela galeria | numa view governada, com bridge restrito para dados e ações |

Uma skill responde “**como conduzir este tipo de trabalho?**”. Uma ferramenta responde
“**qual operação concreta pode ser executada?**”. Um applet responde “**qual interface o
humano precisa para operar essa capacidade?**”.

Uma skill pode orientar o agente a usar uma ferramenta, mas não a cria nem amplia suas
permissões. Da mesma forma, incluir um script na pasta da skill não autoriza sua execução.
O turno continua limitado pelas ferramentas disponíveis e pela política do projeto.

## Por que skills usam carregamento progressivo

O corpo de uma skill pode ser extenso: procedimentos, referências e instruções sobre
scripts. Colocar tudo no contexto de toda conversa consumiria tokens e criaria conflitos
entre capacidades irrelevantes.

O Pi primeiro anuncia somente o nome e a descrição das skills selecionadas. Quando a tarefa
combina, o agente usa `read` para carregar o `SKILL.md` completo e segue suas referências
relativas. A descrição funciona, portanto, como índice semântico: precisa dizer o que a
skill faz **e quando usá-la**.

Esse mecanismo também explica por que instalar não basta. O harness mantém o Pi isolado das
skills globais da máquina e passa explicitamente um `--skill <diretório>` para cada skill
ativa no turno. Há, porém, uma limitação no caminho de projeto atual: quando nenhuma skill
é selecionada, o processo não recebe `--no-skills` e o Pi ainda pode descobrir pacotes do
diretório isolado. A seleção já governa o conjunto explícito, mas o estado “nenhuma” ainda
não é uma fronteira de segurança completa.

## Instalação, disponibilidade e ativação

Há três níveis distintos:

1. **Instalação:** copia uma pasta, repositório Git ou pacote npm para o diretório isolado
   `~/.pleiades/pi-home/agent/skills/` ou `tools/`.
2. **Disponibilidade global:** o card em **Skills & Ferramentas** habilita ou desabilita o
   pacote para todo o aplicativo.
3. **Ativação contextual:** a aba **Recursos** escolhe o que vale naquela thread. Defaults
   do projeto e associações da persona podem semear essa seleção.

A mesma tela de gestão reduz fragmentação: instalação, origem, assinatura e estado global
são preocupações comuns. Na conversa, skills e ferramentas aparecem juntas porque ambas
alteram a capacidade do agente naquele turno.

## Projeto, conversa avulsa e persona

Conversas de projeto sempre usam o Pi, portanto podem receber as skills selecionadas. Em
conversas avulsas, o harness também prefere o Pi quando a rota possui provedor equivalente,
inclusive para Ollama. Se o modelo é atendido diretamente — por exemplo, LM Studio ou um
provedor OpenAI-compat configurado — não há loop agêntico do Pi e a resposta segue sem
skills nem ferramentas.

Uma persona reúne identidade, teto de sigilo e recursos associados. Ao iniciar uma
conversa, suas skills entram junto das selecionadas na sessão. A associação respeita a política de sigilo. O estado global e os toggles controlam o
catálogo e o conjunto explícito; devido à limitação de descoberta descrita acima, a remoção
do pacote ainda é o único corte forte enquanto o turno de projeto não aplicar
`--no-skills` incondicionalmente.

## “Um pacote, duas faces”

Ferramenta e applet podem ser duas faces do mesmo pacote. O `tool.json` descreve a operação
headless usada pelo modelo e, opcionalmente, uma face visual aberta pelo humano. A gestão é
única porque versão, origem, permissões e habilitação pertencem ao pacote. A ativação é
diferente porque um applet não deve surgir sozinho em resposta a um prompt.

Skills não são a terceira face desse mesmo manifesto: seguem o padrão Agent Skills e têm
`SKILL.md`. Elas permanecem no mesmo domínio conceitual — capacidades instaláveis —, mas
seu contrato e sua forma de carregamento são próprios.

## Segurança e distribuição

O texto de `SKILL.md` chega ao modelo como instrução. Por isso o harness verifica o arquivo
inteiro na instalação em busca de sinais de prompt injection. Ferramentas exigem outra
camada: manifesto, validação de argumentos, requisitos, timeout e gates para escrita, rede
ou binários externos. Applets somam isolamento visual e um bridge limitado.

Pacotes de recursos podem transportar personas, prompts, skills e ferramentas juntos. A
importação não torna os itens ativos automaticamente e não elimina as verificações de cada
pacote. O objetivo é distribuir um kit coerente sem transformar compartilhamento em
execução implícita.

## Atualização: por que só a skill se atualiza

Uma skill guarda a origem de onde foi instalada, então atualizá-la é reinstalar por cima a
partir daquela origem — com o mesmo gate de prompt injection da primeira vez, porque o texto
novo entra no contexto do modelo exatamente como o antigo. É isso que a seção
**Configurações → Atualizações** verifica e aplica, junto do runtime Pi.

Ferramentas ainda não têm esse caminho. Trocar a versão de uma ferramenta exige removê-la e
instalá-la de novo — e **remover apaga também os valores de configuração e os segredos** que
ela guardava no cofre, de modo que uma ferramenta configurada precisa ser configurada outra
vez. Preservar configuração e segredos através da troca é justamente o trabalho que falta
para que ferramentas se atualizem como skills.

Pacotes de recursos não se atualizam por natureza: são arquivos de transporte, sem origem
remota a consultar. A versão nova de um kit chega importando o pacote novo, item a item.

## Escolhendo o recurso

- Procedimento editorial, checklist ou método de análise: **skill**.
- Conversão de arquivo, consulta a serviço ou operação reproduzível: **ferramenta**.
- Fluxo que precisa de formulário, visualização ou interação direta: **applet**.
- Identidade estável que combina instruções, sigilo e várias capacidades: **persona**.

Na prática, capacidades mais completas combinam os quatro: uma persona seleciona a skill,
a skill orienta o uso de ferramentas e um applet oferece a operação manual equivalente.

## Fontes no repositório

- `docs/feature-aba-recursos.md`
- `docs/estudo-skills-tools-conversas-avulsas.md`
- `docs/feature-f1-personas.md`
- `docs/feature-f7-ferramentas.md`
- `docs/feature-f9-exportacao-importacao-de-recursos.md`
- `docs/feature-f13-applets-governados.md`
- `docs/feature-f18-atualizacoes.md`

---

↑ [Explicação](index.md)
