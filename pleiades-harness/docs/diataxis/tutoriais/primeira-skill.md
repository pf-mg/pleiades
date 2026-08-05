---
type: "Tutorial"
title: "Sua primeira skill"
description: "Instale uma skill de exemplo, ative-a numa conversa e observe o agente aplicar um procedimento especializado."
tags: ["tutorial", "skills", "pi", "recursos"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "tutorial"
audiencia: "usuario, autor-de-recursos"
---

# Sua primeira skill

Neste tutorial, você instalará uma skill sem código executável e verá o agente transformar
uma decisão informal numa ficha padronizada.

## Antes de começar

O app precisa estar rodando com o Pi disponível. Use uma conversa vinculada a projeto; esse
caminho sempre passa pelo Pi e evita as limitações das rotas diretas.

O exemplo está em:

```text
docs/examples/skills/resumo-decisao/
└── SKILL.md
```

## 1. Instale o pacote

1. No rail lateral, abra **Skills**.
2. Confirme que a página **Skills & Ferramentas** está na aba **Skills**.
3. Clique em **Instalar pacote…** e escolha **Pasta local**.
4. Selecione `docs/examples/skills/resumo-decisao/`.
5. Clique em **Instalar**.

**Resultado esperado:** aparece um card chamado **resumo-decisao**, versão `1.0.0`, com a
descrição “Organiza decisões…”. O toggle global fica ligado. O caminho exibido aponta para
a cópia gerenciada em `~/.pleiades/pi-home/agent/skills/`.

Se a política de conteúdo mostrar um alerta, leia o trecho indicado. O harness examina o
`SKILL.md` inteiro porque esse texto poderá orientar o modelo.

## 2. Ative a skill na conversa

1. Abra um projeto e crie uma conversa nele.
2. No painel de contexto, abra **Recursos**.
3. Expanda **Skills**.
4. Ligue **resumo-decisao**.

**Resultado esperado:** o toggle fica ativo nesta thread. Se o projeto já a definiu como
padrão, aparece também a indicação **herdado do projeto**.

## 3. Faça um pedido compatível

Envie exatamente este texto:

```text
Use a skill resumo-decisao para registrar isto:
Escolhemos publicar a documentação em Markdown porque ela precisa funcionar no Git e na
wiki local. Ainda precisamos decidir quem revisará os links antes de cada release.
```

**Resultado esperado:** a resposta usa estes cinco títulos, definidos pela skill:

```text
## Contexto
## Decisão
## Razões
## Riscos e questões em aberto
## Próximos passos
```

A questão sobre quem revisará os links deve aparecer como aberta; o agente não deve
inventar responsável ou prazo.

Nenhum permission gate de ferramenta é esperado: esta skill só orienta a resposta e não
executa scripts.

## 4. Veja o carregamento progressivo

Abra a pasta instalada pelo botão de pasta no card da skill. O `SKILL.md` contém o
procedimento e o formato observados na resposta.

O Pi não coloca esse corpo inteiro em todas as conversas. Primeiro anuncia ao modelo apenas
`name` e `description`; diante do pedido compatível, o agente lê o arquivo completo. Esse é
o motivo de a descrição mencionar tanto a capacidade quanto o momento de uso.

## 5. Confirme o escopo da ativação

Desligue **resumo-decisao** na aba **Recursos**. O toggle registra que ela não faz mais
parte do conjunto explícito daquela thread. Ligar ou desligar no card da página **Skills &
Ferramentas** controla o estado global exibido pelo harness; o toggle de **Recursos**
controla a seleção da conversa.

Há uma limitação atual: em conversas de projeto com zero skills selecionadas, o Pi ainda
pode descobrir pacotes presentes no diretório isolado. Portanto, não use o toggle como
barreira de segurança. Para impedir totalmente o uso, remova o pacote em **Skills &
Ferramentas**.

Você concluiu o percurso: instalou uma capacidade, autorizou seu uso numa thread e observou
um comportamento que veio do `SKILL.md`, não de uma ferramenta executável.

## Próximos passos

- [Criar e instalar uma skill](../guias/autoria-de-recursos/criar-skill.md)
- [`SKILL.md` — pacote de skill](../referencia/formatos-de-pacote/skill-md.md)
- [Recursos: skills, ferramentas e applets](../explicacao/recursos-skills-ferramentas-applets.md)

---

↑ [Tutoriais](index.md)
