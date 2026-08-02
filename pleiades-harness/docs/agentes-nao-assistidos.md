# Agentes não assistidos — responder pelo time sem vazar a máquina de ninguém

**Status:** Desenho para discussão — nasce de um pedido concreto, não de especulação
**Data:** 2026-08-02
**Escopo:** `pleiades-harness` Core, com ou sem Buzz
**Documentos relacionados:** [`trabalho-em-grupo-e-buzz.md`](trabalho-em-grupo-e-buzz.md),
[`analise-integracao-buzz.md`](analise-integracao-buzz.md),
[`analise-usos-reais.md`](analise-usos-reais.md),
`feature-f3-conhecimento-local-okf.md`, `feature-f8-prompt-injection.md`

---

## 1. O pedido

> "criar agentes para usar conhecimento (OKF, LLM Wiki) e dados privados (nas máquinas dos
> usuários) para responder automaticamente a perguntas, mesmo que os usuários nem estejam no
> trabalho (os agentes cuidam disso usando o conteúdo pessoal autorizado)."

Dos três desejos levantados sobre o Buzz, este é de longe o mais difícil — e o único que pode
causar dano real se for feito com pressa. Os outros dois (agentes na conversa; discussão guardada
em base própria) são, em comparação, questões de plataforma.

Este documento trata só dele.

---

## 2. Por que é difícil

Junte os três elementos do pedido:

1. **dados privados na máquina de uma pessoa** — que ninguém do time revisou;
2. **resposta automática** — sem revisão antes de sair;
3. **pessoa ausente** — sem ninguém para interromper.

Cada um isolado é tratável. Os três juntos descrevem exatamente a situação que toda a arquitetura
de governança do PLEIADES existe para impedir: conteúdo saindo da máquina sem decisão humana.

E o contexto amplifica. Numa Unidade de Gestão Estratégica da PF, o material na máquina de alguém
pode ser de caso, pode ser pessoal, pode ser de outra unidade. Um agente que "responde com o que
achar" não é um recurso de produtividade — é uma superfície de vazamento com login.

Some-se a isso o que o F8 já reconhece: **conteúdo não confiável que entra no contexto pode
carregar instrução maliciosa**. Aqui a pergunta vem de um canal com várias pessoas. Um agente não
assistido que aceita perguntas de terceiros e tem acesso a arquivos locais é o alvo mais óbvio
que existe para injeção de prompt — e não haverá ninguém olhando.

Nada disso é motivo para não fazer. É motivo para fazer com uma regra clara em vez de com bom
senso do modelo.

---

## 3. O princípio

> **Pré-autoriza-se o corpus e a receita. Nunca a pergunta.**

O desenho ingênuo seria dar acesso ao agente e confiar que ele julgue o que é sensível. Isso
transfere para o modelo uma decisão que ele não tem como tomar: ele não sabe o que é de caso, o
que é pessoal, o que está sob embargo, o que já foi liberado.

A inversão é o que torna o problema tratável. A pessoa declara, **antes e explicitamente**:

- **de qual material** o agente pode responder na ausência dela (uma pasta, um bundle OKF, uma
  wiki — não "minha máquina");
- **em que forma** a resposta pode sair (só referência? trecho? artefato gerado?);
- **para quem** (qual canal, qual grupo).

O que é pré-aprovado é um recorte declarado, verificável e revogável. A pergunta que chega
continua sendo imprevisível — e é por isso que ela nunca pode ser o objeto da autorização.

---

## 4. Quatro níveis de autonomia

| Nível | O que o agente faz na sua ausência | Risco | Quando usar |
|---|---|---|---|
| **0. Silencioso** | Nada. A pergunta espera você voltar (vai para a caixa de entrada). | Nenhum | Padrão de fábrica |
| **1. Disponibilidade** | "Existe material relacionado a isto na base da Ana; ela precisa liberar." Sinaliza existência, **não** entrega conteúdo. | Baixo — mas ver §5.1 | Padrão recomendado |
| **2. Corpus liberado** | Responde livremente, **mas só a partir de um corpus já sancionado pelo time** — tipicamente a wiki OKF compartilhada. | Baixo | O caso central do pedido |
| **3. Receita declarada** | Responde a partir de dados locais, por uma receita específica que você aprovou antes ("perguntas sobre X, desta pasta, respondidas assim"). | Médio | Casos repetitivos e bem delimitados |
| **4. Livre na máquina** | Responde com o que encontrar no computador. | Inaceitável | **Nunca** |

O nível 2 merece destaque porque é onde mora quase todo o valor pedido, com quase nenhum risco: a
wiki OKF do time **já é material coletivo e revisado**. Um agente que responde a partir dela,
24 horas por dia, resolve boa parte do "esperar opiniões" sem tocar em nada privado. Note também
que é justamente o material do caso #5 — a wiki de legislação — que já existe e já é mantida.

O nível 3 é o que exige a maquinaria nova, e deve vir depois de o nível 2 estar rodando.

---

## 4A. Onde o agente roda — e por que isso reorganiza o nível 2

Há uma contradição física no pedido que precisa ser resolvida antes de qualquer implementação.

O objetivo é responder **quando as pessoas não estão no trabalho**. Mas um agente que vive no
notebook de alguém só responde enquanto aquele notebook estiver ligado e conectado — e às 22h de
uma terça ele está fechado dentro de uma mochila. **A disponibilidade é exigida exatamente no
momento em que a máquina menos existe.**

Três saídas:

| Saída | Avaliação |
|---|---|
| **(a) Aceitar a intermitência** — perguntas esperam a máquina voltar | Funciona, mas entrega bem menos: vira "a pessoa responde de manhã, com ajuda" |
| **(b) Máquina sempre ligada** | Cria um computador permanentemente aceso, com dados privados e sem gestão — troca um problema por um pior |
| **(c) Mover o corpus, não o agente** | ✅ A saída certa para o nível 2 |

A saída (c) vem de uma observação simples: **o corpus do nível 2 não é privado.** A wiki OKF do
time já é material coletivo, já revisado, já sancionado. Se o conteúdo não é de uma pessoa, a
resposta não precisa passar pela máquina dela. Publica-se o corpus no `pleiades-server` e um
agente **do time** responde continuamente, sem depender de notebook nenhum.

O que torna isso mais do que um contorno é que as duas restrições do problema — disponibilidade e
privacidade — apontam para a mesma direção:

> **O que pode ser respondido sem você não precisa estar na sua máquina.
> O que precisa estar na sua máquina precisa de você.**

Consequências de desenho:

1. **O nível 2 deixa de ser "o agente da Ana".** Vira um agente do time sobre conhecimento do
   time — mais simples, mais auditável, e sem exigir que ninguém delegue nada pessoal. Some
   junto a questão de "quem responde por esta resposta": responde a curadoria do corpus.
2. **Os níveis 1 e 3 ficam na máquina e aceitam a intermitência.** É aceitável precisamente
   porque são os casos que já deveriam ter humano no circuito.
3. **A parte difícil já está feita.** O commit `0690fb0` fez a gestão do conhecimento funcionar
   com pasta Obsidian **e repositório GitHub** — o corpus do nível 2 já tem forma distribuída,
   já é um repositório. Tirá-lo do notebook não é obra nova.
4. **O custo é uma decisão de sigilo, não um conceito novo.** Publicar o corpus significa que ele
   passa a residir no servidor: trivial para legislação (pública), decisão real para uma wiki com
   conteúdo interno. Isso cai exatamente na *declaração de corpus publicável* (§6) — nada
   adicional a inventar.

---

## 5. Três invariantes

### 5.1 Existência também vaza

O nível 1 parece inofensivo, mas não é: dizer *"a Ana tem material sobre a operação X"* pode
revelar que a operação X existe, que a Ana trabalha nela, ou que há acervo sobre um alvo. Em
alguns contextos isso é mais sensível do que o conteúdo.

Portanto a declaração de corpus precisa dizer o que é **mencionável**, e não apenas o que é
legível. São duas permissões distintas, e a primeira é a que se esquece.

### 5.2 Resposta não assistida é visivelmente diferente de resposta sua

Uma resposta produzida sem revisão precisa chegar ao canal **marcada como tal** — assinada como
"agente da Ana, sob a política P, não revisado por ela" — e precisa ser **retratável** quando ela
voltar.

Isso não é formalidade. Num time que decide com base no que lê no canal, confundir "o agente da
Ana achou isto" com "a Ana concluiu isto" é um erro de consequências reais. A distinção é o que
permite ao time confiar no mecanismo sem confiar demais em cada resposta.

É também onde as capacidades já recomendadas se encaixam: a marcação é a **autoria assinada**, e
o "como chegou nisso" é a **receita** — os dois componentes do artefato publicável.

### 5.3 A política não depende de você estar presente

Tentador: "responde sozinho quando eu não estiver". Ruim: o comportamento do agente mudaria em
silêncio conforme sua presença, e ninguém no canal saberia qual regime está valendo.

Melhor: **a política vale sempre**. O que sua presença muda é apenas se você consegue intervir a
tempo — não o que o agente está autorizado a fazer. Isso torna o sistema previsível para todo o
time e elimina uma classe inteira de surpresa.

---

## 6. O que isso exige de novo (quase nada)

O resultado mais confortável desta análise: **os quatro níveis se apoiam em capacidades já
recomendadas** em `trabalho-em-grupo-e-buzz.md`, por motivos que nada tinham a ver com este
pedido.

| Precisa de | Já recomendado como |
|---|---|
| Perguntas que esperam decisão humana | **Fila de aprovações pendentes** (4.1) |
| Onde elas pousam e são revisadas | **Caixa de entrada** (4.4) |
| Resposta com origem e "como foi feito" | **Artefato + receita + autoria** (4.2 redefinido) |
| Marcar quem produziu, e provar | **Identidade e autoria assinada** (4.3) |
| Vários agentes no mesmo canal | **4.5** — que agora deixa de ser adiável |

**O único objeto genuinamente novo é a declaração de corpus publicável**: qual material, em que
forma, para qual canal, mencionável ou não. Tudo o mais é composição.

Isso é uma boa notícia de roteiro — o caminho não muda, ganha destino. E é um bom teste da
recomendação anterior: quatro capacidades escolhidas por se pagarem sozinhas sustentam, sem
retrabalho, o caso mais ambicioso que apareceu depois.

---

## 7. O que eu não faria

- **Nível 4, em nenhuma circunstância.** "O agente lê minha máquina e responde" não tem desenho
  seguro, e a tentação de implementá-lo como atalho para o nível 3 vai existir.
- **Deixar o modelo julgar sensibilidade.** É a decisão que a §3 tira dele de propósito.
- **Agente não assistido antes do F8 estar sólido.** Perguntas vindas de um canal são entrada
  não confiável, por definição.
- **Começar pelo nível 3.** O nível 2 entrega a maior parte do valor com uma fração do risco, e
  ensina o time a conviver com respostas automáticas antes que elas toquem em dado privado.

---

## 8. Recomendação

1. **Construir o nível 2 primeiro** — agente que responde a partir da wiki OKF compartilhada. É o
   coração do pedido, é baixo risco, e o corpus já existe.
2. **Tratar o nível 1 como padrão** para todo o resto: sinalizar disponibilidade, nunca conteúdo,
   respeitando a distinção entre legível e mencionável (§5.1).
3. **Adiar o nível 3** até o nível 2 ter rodado tempo suficiente para o time calibrar confiança.
4. **Modelar a declaração de corpus publicável** como objeto de contrato desde já — é o único
   componente novo, e é o que trava tudo se for retrofitado depois.
5. **Reposicionar 4.5 (vários agentes)** de "adiado" para "no caminho" — este pedido é a
   evidência que faltava.

---

## 9. Questões em aberto

1. **A declaração de corpus é por projeto, por pasta, ou por bundle de conhecimento?** O modelo
   atual tem os três; o mais natural parece ser o bundle, por já ser uma unidade curada.
2. **Quem pode perguntar?** O `buzz-acp` já traz o conceito (`RESPOND_TO`: só o dono, lista,
   qualquer um, ninguém). Vale ter o equivalente independentemente de plataforma.
3. ~~O que acontece se a máquina estiver desligada?~~ **Resolvido em §4A:** o corpus do nível 2
   vai para o `pleiades-server` e o agente passa a ser do time, não da pessoa. Resta decidir *qual*
   servidor hospeda a inferência sobre esse corpus, e sob qual perfil de sigilo.
4. **Retratação:** quando a pessoa volta e discorda da resposta do próprio agente, o que acontece
   com a mensagem já lida pelo time? Corrigir é fácil; desfazer a decisão que ela influenciou, não.
