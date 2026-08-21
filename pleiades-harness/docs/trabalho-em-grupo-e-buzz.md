# Trabalho em grupo no PLEIADES Desktop — o que criar, e o que vale mesmo sozinho

**Status:** Análise para decisão — companheira de `analise-integracao-buzz.md`, escrita sem jargão
**Data:** 2026-08-02
**Escopo:** `pleiades-harness`
**Pergunta que este documento responde:** que funcionalidades novas o harness precisaria para
trabalhar bem em grupo (com ou sem Buzz), e quais delas se pagam sozinhas?

---

## 1. A tese, antes de tudo

O jeito errado de encarar isso é: *"vamos integrar ao Buzz"*. Isso seria apostar o roteiro do
produto numa ferramenta que talvez poucos na sua realidade adotem.

O jeito certo é o inverso: **o trabalho em grupo exige do harness cinco capacidades que hoje
faltam — e quatro delas resolvem problemas que você já tem trabalhando sozinho.** Construa
essas quatro porque elas se pagam agora. Se o Buzz (ou qualquer sucessor dele) chegar, a
integração deixa de ser um projeto e vira um plugue.

Isso inverte o risco. Em vez de "construímos para o Buzz e o Buzz não pegou", fica
"construímos para o harness ficar melhor, e de brinde ele ficou pronto para o Buzz".

---

## 2. Gabinete e praça

A imagem mais útil que encontrei para separar os dois mundos:

**O Buzz é uma praça.** É o lugar onde o time conversa, onde as decisões acontecem à vista de
todos, onde tudo fica registrado e assinado. Agentes circulam pela praça como as pessoas
circulam — todos veem o que foi dito.

**O PLEIADES é um gabinete.** É onde o trabalho sensível acontece, com o material que não pode
sair da sala. Perfil de sigilo, aprovação de cada escrita, conteúdo que nunca deixa a máquina —
tudo isso é arquitetura de gabinete. Não faz sentido numa praça, e não deveria.

O erro seria tentar transformar o gabinete numa sala da praça. O que faz sentido é muito mais
simples: **o gabinete recebe pedidos da praça e devolve resultados para a praça** — mas o
trabalho, o material bruto e as decisões de sigilo continuam dentro.

E note: essa divisão não depende do Buzz. A "praça" pode ser o Buzz, pode ser o
`pleiades-server`, pode ser um canal do Teams onde alguém cola o resultado. As capacidades que
o gabinete precisa ter para participar de *qualquer* praça são as mesmas.

---

## 3. Como funcionaria na prática

### Hoje, sozinho

Ana abre o harness, cria um projeto sobre o caso, arrasta os arquivos, conversa com o agente,
obtém uma análise. Bruno, na sala ao lado, faz o mesmo com os mesmos arquivos, sem saber que
Ana já fez. Se Ana quiser passar algo adiante, ela copia e cola num e-mail. O que Ana fez fica
no computador de Ana.

### Amanhã, com uma praça

1. No canal do caso, Ana escreve: *"@pleiades levanta as inconsistências entre o laudo A e o
   laudo B"*.
2. **O pedido chega numa caixa de entrada no harness da Ana** — não sai executando sozinho.
   Ana é quem responde pelo que a máquina dela faz.
3. O harness roda a análise localmente, com os arquivos sensíveis, sob o perfil de sigilo do
   projeto. Nada disso sai da máquina.
4. O resultado não é a conversa inteira. É um **recorte publicável**: a conclusão, quais
   documentos foram consultados (por referência, não por conteúdo), qual modelo respondeu,
   quando, e a assinatura de quem produziu.
5. Ana revisa o recorte e aprova a publicação. Só então ele vai para o canal — assinado.
6. Bruno vê o resultado, vê a proveniência, e não refaz o trabalho.

O ponto importante está no passo 2 e no passo 5: **o agente do PLEIADES na praça não é
autônomo — ele é a extensão de uma pessoa, e publicar é um ato governado.**

> **Uma divergência que vale registrar.** O Buzz parte do princípio de que *"agentes são
> membros, não bots"* — com identidade própria e autonomia própria. O PLEIADES parte do
> princípio de que **uma pessoa responde pelo que foi produzido**. Os dois princípios se
> chocam. A conciliação é a acima: o agente age na praça, mas sob a responsabilidade
> declarada de alguém. Onde há prestação de contas — que é a maior parte do trabalho
> profissional, não só o pericial — isso não é uma concessão, é o requisito.

---

## 4. As cinco capacidades — e o teste do uso solitário

Para cada uma: o que é, por que o grupo exige, e **quanto vale se ninguém do seu time adotar
praça nenhuma**.

---

### 4.1 Fila de aprovações pendentes (aprovação que não exige você na frente da tela)

**O que é.** Hoje, quando o agente quer escrever um arquivo ou usar uma ferramenta sensível,
ele **para e pergunta** — e fica parado até alguém clicar. A capacidade que falta é: o pedido
que não pode ser decidido na hora vai para uma **fila de pendências**, o agente segue com o que
consegue fazer, e a pessoa decide depois, em lote.

**Por que o grupo exige.** Numa praça, o pedido chega quando chega. Se cada aprovação trava o
trabalho até alguém estar olhando, o agente vira um gargalo que engasga a fila inteira.

**Quanto vale sozinho: MUITO — é o item de maior retorno da lista.**

Isto não é uma capacidade "de grupo" que por acaso serve solo. É o oposto: **é um bloqueio real
e presente do uso solitário**, que a análise do Buzz apenas tornou visível.

A funcionalidade de Rotinas em batch (F6) tem como caso de uso central "aplicar uma tarefa a 30
PDFs de uma pasta", e prevê explicitamente agendar isso para a madrugada, quando os servidores
estão livres. **Só que os gates de aprovação são síncronos.** Rodar 30 arquivos às 3h da manhã
com um modelo que para e pergunta a cada escrita é, na prática, impossível — ou você pré-aprova
tudo em bloco (perdendo a governança que é o diferencial do produto), ou não roda.

A fila de pendências resolve isso sem abrir mão de nada: a rotina roda a noite inteira, o que
era permitido acontece, o que precisava de gente **fica separado e esperando**, e de manhã você
revisa 4 pendências em vez de acompanhar 30 execuções.

**Veredito:** construir independentemente de qualquer decisão sobre Buzz. É pré-requisito de uma
funcionalidade já especificada.

---

### 4.2 Recorte publicável (separar o rascunho do resultado)

**O que é.** Hoje uma conversa é um bloco só: as suas perguntas, o conteúdo dos arquivos que
entraram no contexto, os passos intermediários, os becos sem saída e, no meio disso, a
conclusão. A capacidade que falta é **destacar da conversa um resultado autocontido** — a
conclusão, mais o registro de como ela foi obtida (quais fontes, qual modelo, quando, por
quem), sem arrastar junto o material bruto.

**Por que o grupo exige.** Você nunca quer despejar 40 turnos de conversa num canal. E, mais
sério: o conteúdo dos arquivos sensíveis está dentro da conversa. Publicar a conversa é vazar o
material. O recorte é a peça que torna a publicação possível **sem** violar o sigilo.

**Quanto vale sozinho: MUITO.**

É, essencialmente, "gerar o produto final a partir do trabalho" — que é o que a pessoa faz
manualmente hoje, copiando e colando num relatório. E é a evolução natural do "resumo de
transição" (F5), que já existe para passar contexto de uma conversa para outra: o mesmo
mecanismo, apontando para fora em vez de para dentro.

E é genérico por natureza: o recorte é o parecer que vai por e-mail, a seção que entra num
relatório, o resumo que se arquiva, o anexo de um laudo. A forma é a mesma — conclusão mais
proveniência, num formato que se confere.

> **Redefinição, após a análise dos usos reais**
> ([`analise-usos-reais.md`](analise-usos-reais.md) §7): descrever isto como "extrair a conclusão
> de uma conversa" estava estreito demais. Na prática, a peça publicável **já é o artefato** — o
> PDF, a apresentação, o vídeo produzido. O que falta não é extrair conclusão; é **anexar ao
> artefato a receita que o produziu**. A definição correta é **artefato + receita + autoria** — e
> ela resolve de uma vez "como refaço isto?" e "como provo como isto foi feito?".

**Veredito:** construir. Vale sozinho, e é a peça que torna qualquer publicação segura.

---

### 4.3 Identidade e autoria (provar quem produziu o quê)

**O que é.** Hoje o harness não sabe "quem é você". As conversas não têm autor, os pacotes de
persona/prompt/ferramenta que circulam entre colegas não têm origem verificável, e o registro
de auditoria é um arquivo comum que qualquer um com acesso ao disco pode editar. Ele **conta** o
que aconteceu; não **prova**.

A capacidade que falta é uma identidade criptográfica da instalação — na prática, uma assinatura
digital — que permita afirmar de forma conferível: *este resultado foi produzido nesta máquina,
por esta pessoa, nesta data, com este modelo, a partir destas fontes*.

**Por que o grupo exige.** Numa praça, é a única coisa que separa "o Bruno disse" de "alguém
digitou em nome do Bruno". E quando circulam pacotes de ferramenta — que carregam **código
executável** — a origem verificável deixa de ser conforto e vira segurança: hoje um pacote que
chega por e-mail não traz nenhuma prova de quem o fez.

**Quanto vale sozinho: MUITO — por três motivos independentes, e só o terceiro é de domínio.**

**1. Pacotes carregam código executável.** Instalar uma ferramenta, uma skill ou um pacote de
domínio de terceiro sem prova de origem é o problema clássico de cadeia de suprimento. A direção
arquitetural já aprovada em [`pacotes-de-dominio-e-edicoes.md`](pacotes-de-dominio-e-edicoes.md)
lista "assinatura, hash, origem e atualização segura de pacotes" como responsabilidade do **Core**,
e o manifesto do `DomainPack` já reserva o campo `signature`. Isso vale para qualquer usuário, em
qualquer área.

**2. Compartilhar resultado exige autoria.** No instante em que um recorte publicável (4.2) sai da
máquina, "quem produziu isto" deixa de ser detalhe. E aqui há um efeito colateral estratégico:
**isso destrava o compartilhamento em time sem construir um sistema de contas.** O registro de
recursos do time (F10) foi adiado justamente porque exigiria um modelo de usuários no servidor —
reconhecido lá como a opção mais pesada. Com autoria assinada, você ganha "quem publicou isto, e
ninguém mexeu depois", que é a maior parte do valor pretendido, sem login, sem senhas, sem
permissões por usuário.

**3. Algumas áreas exigem proveniência inviolável.** Aí sim entram exame pericial, resposta a
incidentes, auditoria regulatória — onde a resposta pode precisar sobreviver a contestação. Este é
o **reforço opcional**: cadeia de auditoria encadeada por hash e preservação do hash dos arquivos
analisados. Note que mesmo isso já está previsto como capacidade de **Core**, demandada pelo
pacote `pleiades-cyber` (§5 do documento de pacotes) — o Core fornece o mecanismo, o domínio
decide se liga.

**Veredito:** construir os níveis 1 e 2 como Core, por motivos que nada têm de específico. O
nível 3 fica como reforço, ligável por política de projeto.

---

### 4.4 Caixa de entrada (trabalho e resultados que chegam quando você não está)

**O que é.** O harness hoje só faz o que você manda enquanto está na frente dele. Não existe
lugar onde algo **chega**. A capacidade que falta é uma caixa de entrada: pedidos que aguardam
sua decisão, resultados de trabalho que rodou sem você, pendências de aprovação (4.1),
notificações de que algo terminou ou falhou.

**Por que o grupo exige.** É por onde o pedido da praça entra e por onde a resposta é revisada
antes de sair. Sem isso, não há como participar de nada assíncrono.

**Quanto vale sozinho: RAZOÁVEL — mas é consequência, não causa.**

Sendo franco: sozinho, esta capacidade não se justifica por si. Ela se justifica porque **as
outras a exigem**. Se você vai agendar uma rotina para as 3h da manhã (F6) e ela vai empilhar
pendências de aprovação (4.1), *onde* isso aparece de manhã? A caixa de entrada é a resposta a
essa pergunta. Ela é a superfície que dá sentido às outras duas.

**Veredito:** construir junto com 4.1, não antes. É a interface dela.

---

### 4.5 Vários agentes no mesmo assunto

**O que é.** Hoje: uma conversa, um agente, uma pessoa. Numa praça: vários agentes, de várias
pessoas, no mesmo canal, vendo o que os outros produziram.

**Por que o grupo exige.** É a definição de trabalho em grupo multi-agente.

**Quanto vale sozinho: POUCO. Este é o único item que não passa no teste.**

Existe um caso solo imaginável — uma persona "revisora" checando o trabalho de uma persona
"analista" — mas é especulativo, ninguém pediu, e resolveria um problema que talvez não exista.

**Veredito original: não construir.** Este seria o pedaço que só se paga se o time adotar uma
praça de verdade.

> **Revisão (2026-08-02).** O dia chegou antes do previsto. O usuário integra a Unidade de Gestão
> Estratégica da PF em Minas Gerais, cujo time **recebe muitas demandas de transformação de
> arquivos** e as discute hoje por Teams e WhatsApp. O pedido explícito inclui agentes que
> respondem a partir de conhecimento OKF e de dados locais autorizados, **na ausência das
> pessoas**. Isso é evidência direta, não hipótese.
>
> **4.5 sai de "adiado" e entra em "no caminho"** — sem virar prioridade sobre 4.1–4.4, que
> continuam sendo suas fundações. O desenho de como fazer isso sem transformar a máquina de cada
> um numa superfície de vazamento está em
> [`agentes-nao-assistidos.md`](agentes-nao-assistidos.md).

---

## 5. O placar

| Capacidade | Grupo exige? | Vale sozinho? | Decisão |
|---|---|---|---|
| 4.1 Fila de aprovações pendentes | Sim | **Muito** — destrava rotinas em batch (F6) | ✅ Construir primeiro |
| 4.3 Identidade e autoria | Sim | **Muito** — assinatura de pacote; destrava F10 sem contas | ✅ Construir (nível 3 é reforço) |
| 4.2 Recorte publicável | Sim | **Muito** — é o anexo de laudo; evolução do F5 | ✅ Construir |
| 4.4 Caixa de entrada | Sim | Razoável — é a interface de 4.1 | ✅ Construir junto com 4.1 |
| 4.5 Vários agentes no mesmo assunto | Sim | **Pouco** | ▶️ Revisto — demanda real apareceu (ver 4.5) |

**Quatro de cinco se pagam sozinhas.** É esse o argumento: nenhuma dessas quatro é uma aposta no
Buzz. Todas são coisas que o harness deveria ter de qualquer forma, e que a análise do Buzz
ajudou a enxergar.

---

## 5A. Onde tudo isso entra no modelo de camadas

A direção arquitetural aprovada em
[`pacotes-de-dominio-e-edicoes.md`](pacotes-de-dominio-e-edicoes.md) (2026-07-12) já resolve a
questão do enquadramento: **um Core comum, geral, mais pacotes de domínio opcionais** —
`pleiades-knowledge` e `pleiades-cyber` como os dois primeiros. O Core detém execução,
governança, auditoria, sigilo, gates e interface; o pacote traz personas, prompts, ferramentas,
skills, rotinas e políticas recomendadas de uma área.

As cinco capacidades acima passam limpo por esse crivo:

| Capacidade | Camada |
|---|---|
| 4.1 Fila de aprovações pendentes | **Core** — §3.1 já reserva "permission gates e confirmação de efeitos externos" ao Core |
| 4.2 Recorte publicável | **Core** — é forma, não conteúdo de domínio |
| 4.3 Identidade e autoria, níveis 1–2 | **Core** — §5 já lista "assinatura, hash, origem e atualização segura de pacotes" |
| 4.3 Proveniência inviolável (nível 3) | **Core fornece, domínio liga** — §5 já lista "preservação de hash e cadeia de proveniência" como demanda do pacote cyber |
| 4.4 Caixa de entrada | **Core** — superfície comum |
| 4.5 Vários agentes no mesmo assunto | **Core**, adiado |

**Nenhuma delas é pacote de domínio.** Isso é confirmação, não coincidência: elas são
infraestrutura de trabalho, e por isso passaram no teste do uso solitário. Uma capacidade que só
se justifica dentro de uma área é, por definição, candidata a pacote — e a única da lista com
esse cheiro (4.5) é justamente a que reprovou.

E o "reforço para perícia" que a provocação sugere **não é uma funcionalidade** — é uma
composição do que já existe: um pacote de domínio (`pleiades-cyber` já prevê "personas separadas
para inteligência, resposta a incidentes e exame pericial") somado a um perfil de política mais
estrito, com o nível 3 de proveniência ligado. Sem fork, sem edição separada, sem ramo de
código. O harness já tem a máquina para ser aberto por padrão e reforçado sob demanda.

---

## 6A. O argumento que eu tinha subestimado: onde a conversa mora hoje

Eu havia tratado a auto-hospedagem do Buzz como **custo** — mais um relay, mais um PostgreSQL,
mais um Redis para a instituição operar. Faltava a outra metade da conta.

A discussão do time hoje acontece em **Teams e WhatsApp**. Ou seja: o artefato passa por perfis de
sigilo, permission gates e auditoria dentro do PLEIADES — e depois é anexado num grupo de
mensagens, onde perde proveniência, perde autoria verificável, e passa a residir fora do domínio
institucional.

**A governança é rigorosa no meio do processo e evapora na ponta.** Isso é pior do que não ter
governança, porque produz sensação de controle sem controle.

Sob essa luz, "guardar tudo em base nossa" deixa de ser conforto e vira correção de uma brecha
concreta — e é o argumento mais forte a favor do Buzz em toda esta análise. Duas ressalvas o
mantêm como opção e não como plano:

- **O Buzz tem doze dias de vida** (lançado em 21/07/2026). Apostar o fluxo de trabalho de uma
  unidade da PF numa plataforma dessa idade é imprudente, por melhor que seja a ideia. E os
  *gates de aprovação de workflow* — exatamente a peça que agentes não assistidos exigem — ainda
  constam como "em andamento".
- **O `pleiades-server` também não está pronto** para o papel: não tem modelo de usuário nem
  canais. Nenhuma das duas praças existe hoje.

Daí a recomendação prática: **há um ganho disponível antes de escolher praça alguma.** Um artefato
que carrega receita e autoria já é melhor do que um arquivo solto no grupo — *mesmo enviado pelo
mesmo WhatsApp de sempre*. Quem recebe passa a saber de onde veio, como foi feito e por quem, o
que hoje se perde por completo. Isso não depende de decisão institucional nenhuma.

---

## 6. Então e o Buzz?

Com 4.1 a 4.4 no lugar, a integração com uma praça — qualquer praça — vira uma peça pequena:
algo que traduz "mensagem que chegou lá" em "item na caixa de entrada daqui", e "recorte
aprovado aqui" em "mensagem assinada lá". Não mexe na governança, não mexe nos contratos, não
exige rodar o harness sem gente na frente.

E há uma consequência que talvez seja a mais confortável de todas: **a praça não precisa ser o
Buzz.** O `pleiades-server` já é o canal governado de saída de conteúdo da instituição. As
mesmas quatro capacidades permitem publicar resultados assinados lá, para os colegas que usam
PLEIADES, sem que ninguém precise operar um relay Nostr, PostgreSQL, Redis e armazenamento de
mídia — que é o que o Buzz exige em infraestrutura.

O Buzz vira, então, **uma opção a mais para quem já a tiver**, e não uma dependência. Que é
exatamente o que se quer quando só alguns vão adotá-lo.

---

## 7. O que eu recomendaria decidir agora

1. **Confirmar 4.1 como próxima prioridade**, apresentando-a pelo que ela é de fato: o que falta
   para as Rotinas em batch (F6) funcionarem de madrugada. O Buzz não precisa nem ser mencionado
   para justificá-la.
2. **Tratar 4.3 como pré-requisito do `DomainPack`**, não como item de colaboração nem de
   perícia. O manifesto proposto em `pacotes-de-dominio-e-edicoes.md` §6 já reserva o campo
   `signature`, e o instalador ali descrito exige "exibir origem, assinatura, versão e
   compatibilidade" no passo 1. Sem assinatura, o modelo de pacotes de domínio não fecha.
3. **Adiar 4.5 explicitamente**, registrando o motivo — para que a decisão não precise ser
   retomada do zero toda vez que alguém trouxer uma ferramenta nova de colaboração.
4. **Minerar os 20+ usos reais.** As funcionalidades F1–F13 foram derivadas da análise de um
   curso; hoje existe evidência muito melhor. Classificar esses usos responde duas perguntas de
   uma vez: quais capacidades faltaram no Core, e se há recorrência suficiente para justificar um
   terceiro pacote de domínio ao lado de `knowledge` e `cyber`.
5. **Acompanhar o Buzz como referência**, não como destino. Os detalhes técnicos dessa avaliação
   — incluindo por que ligar o motor do harness diretamente ao Buzz seria um erro — estão em
   [`analise-integracao-buzz.md`](analise-integracao-buzz.md).
