---
type: "How-to Guide"
title: "Criar e instalar uma skill"
description: "Como escrever um SKILL.md, instalá-lo no Pi isolado e ativá-lo numa conversa do PLEIADES Desktop."
tags: ["how-to", "skills", "skill-md", "pi", "autoria"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "how-to"
audiencia: "autor-de-recursos, usuario"
---

# Criar e instalar uma skill

**Pergunta do leitor:** *Tenho um procedimento recorrente. Como ensino esse fluxo ao agente sem criar uma ferramenta executável?*

Use uma skill quando a capacidade é principalmente **instrução, método ou conhecimento de
processo**. Se o agente precisa receber parâmetros estruturados e executar uma operação
controlada pelo harness, use uma [ferramenta F7](empacotar-ferramenta-f7.md).

## 1. Crie o diretório

```text
minha-skill/
└── SKILL.md
```

O pacote pode conter também `scripts/`, `references/` e `assets/`. O arquivo `SKILL.md` é
o único obrigatório.

## 2. Escreva metadados que permitam a descoberta

```yaml
---
name: resumo-decisao
description: Organiza decisões em contexto, decisão, razões, riscos e próximos passos. Use quando o usuário pedir para registrar ou documentar uma decisão.
version: 1.0.0
---
```

O `name` usa letras minúsculas, números e hífens. A `description` precisa dizer **o que a
skill faz e quando deve ser usada**: ela é o trecho que o modelo vê antes de decidir se
carrega as instruções completas. Sem descrição, o Pi não carrega a skill.

A tabela completa está na [referência do `SKILL.md`](../../referencia/formatos-de-pacote/skill-md.md).

## 3. Escreva o procedimento

No corpo Markdown, declare passos, limites e formato de saída. Evite repetir instruções
genéricas do agente. Diferencie fatos fornecidos de inferências e diga o que fazer quando
faltarem dados.

Use caminhos relativos para material auxiliar:

```text
Consulte a taxonomia em `references/taxonomia.md` somente quando precisar classificar o caso.
```

Mantenha detalhes grandes em `references/`: o Pi anuncia nome e descrição e só lê o corpo
da skill quando a tarefa combina. Esse carregamento progressivo poupa contexto.

## 4. Instale no harness

1. Abra **Skills** no rail lateral. A página tem o título **Skills & Ferramentas**.
2. Na aba **Skills**, selecione **Instalar skill…**.
3. Escolha **Pasta local**, **Repositório Git** ou **Pacote npm**.
4. Informe a origem e confirme **Instalar**.
5. Revise qualquer alerta da checagem de conteúdo antes de usar o pacote.

O harness copia o pacote para
`~/.pleiades/pi-home/agent/skills/<pasta>/`. A cópia é isolada das skills globais da
máquina. Para uma skill já presente em `~/.agents/skills/`, use **Importar da máquina…**;
ela só passa a valer depois dessa importação explícita.

Quando a skill vem de um repositório que hospeda várias, aponte para a pasta dela — ou pela
URL de clone com `#subpasta`, ou colando a URL da pasta no GitHub/GitLab:

```text
https://github.com/org/repo.git#.pi/skills/minha-skill
https://github.com/org/repo/tree/main/skills/minha-skill
```

Sem isso o pacote instalado é o repositório inteiro, sem `SKILL.md` no topo, e o catálogo
mostra a versão errada. Se o `SKILL.md` e a pasta `references/` estiverem separados na
origem, nenhuma subpasta resolve: monte o diretório na mão e instale por **Pasta local**.

## 5. Atualize quando sair uma versão nova

O card da skill tem **Atualizar**, entre "abrir pasta" e "remover". Com a origem gravada na
instalação, é um clique mais confirmação; skills instaladas antes desse registro pedem a
origem uma vez.

A pasta é **substituída** pelo conteúdo novo — edições feitas nela por fora se perdem. O
nome da pasta não muda, então a skill continua ligada às personas e conversas onde já
estava, com o mesmo estado. Uma origem inacessível ou reprovada na checagem de conteúdo não
derruba o que está instalado, e conteúdo idêntico é reportado como "já estava atualizada".

Skills que trazem um atualizador próprio (um CLI que reescreve o pacote) continuam
funcionando por esse caminho. Escolha um dos dois: as duas vias gravam na mesma pasta.

## 6. Habilite onde será usada

A instalação e o toggle do catálogo controlam o estado **global exibido pelo harness**. A
seleção explícita do turno fica na conversa:

1. abra ou crie uma conversa;
2. abra o painel de contexto e entre em **Recursos**;
3. expanda **Skills** e ligue a skill para aquela thread.

Defaults do projeto podem ser herdados pela thread. Uma persona também pode trazer skills
associadas; o editor mostra **Skills habilitadas com esta persona**. O teto de sigilo da
persona continua valendo normalmente.

No runtime atual, uma conversa de projeto sem nenhuma skill selecionada ainda pode deixar o
Pi descobrir pacotes presentes no diretório isolado. Não use o toggle como corte de
segurança: para impedir completamente a descoberta, remova o pacote em **Skills &
Ferramentas**. A seleção positiva — escolher quais skills entram no turno — funciona como
descrito.

Para verificar a ativação, faça um pedido que corresponda claramente à `description`. Se o
modelo não escolher a skill, nomeie-a no pedido: “Use a skill `resumo-decisao` para…”. O
modelo precisa carregar `SKILL.md` antes de seguir o procedimento.

## 7. Conheça os limites do caminho

- Conversas de projeto sempre passam pelo Pi e podem usar as skills selecionadas.
- Conversas avulsas também podem usá-las com rotas executadas pelo Pi, inclusive Ollama
  quando o Pi está disponível.
- LM Studio e provedores OpenAI-compat configurados diretamente não têm um provedor
  equivalente no Pi. Nesses caminhos, a conversa continua sem skills.
- Uma skill não concede acesso a arquivos, rede ou comandos. Scripts incluídos só podem ser
  acionados por ferramentas já permitidas no turno.
- O corpo de `SKILL.md` é instrução para o modelo. Revise pacotes recebidos e trate alertas
  de prompt injection como questão de segurança, não como simples metadado.

## Exemplo completo

O pacote `docs/examples/skills/resumo-decisao/` é uma skill mínima, sem código
executável. O tutorial [Sua primeira skill](../../tutoriais/primeira-skill.md)
usa esse exemplo de ponta a ponta.

---

↑ [Guias — autoria de recursos](index.md)
