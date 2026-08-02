# O que os usos reais dizem sobre o que o PLEIADES virou

**Status:** Análise empírica — insumo para decisão sobre Core e pacotes de domínio
**Data:** 2026-08-02
**Escopo:** `pleiades-harness`
**Base:** 13 casos de uso reais relatados pelo usuário em 2026-08-02 (de um total declarado de 20+)
**Documentos relacionados:** [`pacotes-de-dominio-e-edicoes.md`](pacotes-de-dominio-e-edicoes.md),
[`trabalho-em-grupo-e-buzz.md`](trabalho-em-grupo-e-buzz.md),
[`analise-integracao-buzz.md`](analise-integracao-buzz.md),
`feature-f12-importacao-de-clis.md`, `feature-f6-automacoes.md`, `feature-f4-analise-de-dados.md`

---

## 1. Método e ressalva

Os 13 casos foram lembrados de memória, de um conjunto declarado como maior. Isso enviesa a
amostra para o recente e para o marcante. As conclusões abaixo são **direcionais, não
definitivas** — mas o sinal é forte o bastante para não depender de precisão estatística, e há
uma confirmação independente (§4) que não passa pela memória de ninguém.

---

## 2. O achado principal

**Doze dos treze casos são transformação de artefato: entra arquivo, sai arquivo.**

O modelo quase nunca é quem *produz* o conteúdo — ele é quem **opera as ferramentas** que
produzem. Extrair áudio, cortar páginas, concatenar vídeo, montar imagem para gráfica, converter
apresentação, diagramar PDF: em todos, o valor está na cadeia de transformações, e o LLM é o
maestro, não o instrumento.

Isso não é o que os documentos do projeto descrevem. Eles descrevem um assistente agêntico
governado com gestão do conhecimento — algo que *conversa*. O que o produto virou, na prática,
é outra coisa:

> **Uma bancada governada para transformar arquivos em peças prontas, operando ferramentas que
> já estão na máquina.**

O único caso fora desse padrão é o #5 (wiki de legislação ambiental). Volto a ele em §6.5,
porque ele é o mais revelador de todos — justamente por ser a exceção.

---

## 3. Classificação dos 13

| # | Caso | Entra | Sai | Binário externo | Onde se encaixa hoje |
|---|---|---|---|---|---|
| 1 | PDF diagramado de página web | web | PDF | render + PDF | **nenhum pacote** |
| 2 | Organizar PDFs (compactar, remover, reordenar) | PDF | PDF | Python/PDF | **nenhum pacote** |
| 3 | Analisar CSV → tabelas/gráficos | CSV | tabela/gráfico | DuckDB | Core (F4) |
| 4 | Multi-CSV → relatório PDF | CSVs | PDF | DuckDB + PDF | **nenhum pacote** |
| 5 | Criar e manter wiki OKF (legislação) | docs | wiki MD | — | `knowledge` |
| 6 | Batch: extrair dados de N textos → XML/JSON | textos | XML/JSON | — | Core (F6) |
| 7 | Concatenar vídeos com entrada e transições | vídeo | vídeo | ffmpeg | **nenhum pacote** |
| 8 | Vídeo → áudio → legenda → imagens de ilustração | vídeo | legenda + imagens | ffmpeg, whisper | **nenhum pacote** |
| 9 | Comparar versões de normativos (PDF/DOCX) | documentos | diff/relatório | conversor | `knowledge` |
| 10 | Baixar do YouTube automatizando yt-dlp | URL | vídeo | yt-dlp | **nenhum pacote** |
| 11 | Imagens 3x4 → cortes e montagem para gráfica | imagens | folha 10x15/A4 | imagemagick | **nenhum pacote** |
| 12 | Apresentação em HTML (Reveal.js) | conteúdo | HTML | — | **nenhum pacote** |
| 13 | Reveal.js → PowerPoint | HTML | PPTX | conversor | **nenhum pacote** |

**O placar:**

- **9 de 13** não pertencem a nenhum pacote previsto (`knowledge` ou `cyber`).
- **2 de 13** são `knowledge` (#5, #9).
- **2 de 13** são Core puro já especificado (#3 via F4, #6 via F6).
- **0 de 13** são `cyber` — o pacote que a estratégia aprovada manda desenvolver em ondas.
- **8 de 13** dependem de um **binário externo já instalado na máquina**.
- **10 de 13** produzem um artefato para consumo humano (documento, mídia, impresso).

---

## 4. A confirmação que não depende de memória

Se os 13 casos fossem só lembrança enviesada, as **ferramentas que você já construiu** contariam
outra história. Não contam — contam a mesma. Em `docs/examples/tools/`:

| Ferramenta | Cluster |
|---|---|
| `baixar_video_youtube`, `reprocessar_video`, `transcrever_audio`, `pdf_transformar`, `gerar_imagem` | **produção de mídia/documento — 5** |
| `obsidian_buscar_notas`, `obsidian_ler_nota`, `obsidian_links_pendentes`, `validar_wiki_okf` | knowledge — 4 |
| `hash_arquivo`, `validar_identificadores` | cyber — 2 |
| `send_email` | geral — 1 |

**O maior grupo de ferramentas que você efetivamente construiu é exatamente o grupo que a
arquitetura não prevê.** Duas fontes independentes — o que você lembra ter feito e o que você
de fato codificou — apontam para o mesmo vazio. Isso é o mais perto de evidência forte que dá
para ter aqui.

---

## 5. O pacote que falta

A direção aprovada em `pacotes-de-dominio-e-edicoes.md` prevê `pleiades-knowledge` e
`pleiades-cyber`. Falta um terceiro, e ele é hoje o mais usado — chame-o provisoriamente de
**`pleiades-studio`**: produção e transformação de documentos e mídia.

Recursos que ele reuniria, todos já esboçados ou existentes:

- **Documento:** diagramação de PDF, manipulação de PDF (compactar, extrair, reordenar),
  conversão entre formatos, apresentações (Reveal.js ↔ PPTX), comparação de versões.
- **Mídia:** ffmpeg (concatenar, transições, extrair áudio), transcrição/legendagem, download
  governado (yt-dlp).
- **Imagem:** recorte, redimensionamento, montagem para impressão em formatos de gráfica.
- **Personas e skills** de diagramação e redação de peça final (a "Impeccable" que você já usa).
- **Templates de saída** — o que separa "gerou um PDF" de "gerou um PDF bonito".

Uma dúvida honesta de recorte: isso é **um** pacote ou três (documento / mídia / imagem)? As
ferramentas são bem diferentes entre si. Mas as **lacunas de Core que os três expõem são
idênticas** (§6), e são elas que importam agora. A decisão de empacotamento pode esperar; a de
Core, não.

> **Correção (2026-08-02, após informação do usuário).** Eu havia escrito aqui que `cyber` tinha
> "zero casos reais" e sugerido reexaminar sua prioridade. **Estava medindo a coisa errada** —
> medi o que já foi construído, não a demanda disponível. O usuário tem especialização em
> Segurança da Informação (UnB) e dois anos na Diretoria de Crimes Cibernéticos da INTERPOL em
> Singapura; e há um canal de demanda ativo com o Coordenador de Crimes de Alta Tecnologia da PF
> (extração de dados estruturados, grafos de redes criminosas). `cyber` não é pacote
> especulativo: é o único dos três com **especialista e cliente já identificados**.
>
> Duas consequências concretas:
>
> - **O caso #6 é cyber disfarçado.** "Extração de dados estruturados de inúmeros arquivos → XML/JSON"
>   é exatamente a demanda descrita. Classifiquei como Core/F6 — o *mecanismo* é Core, mas o
>   *domínio* é cyber. E `hash_arquivo` e `validar_identificadores` já existem em
>   `docs/examples/tools/`: o pacote começou sem ser nomeado.
> - **Falta um tipo de artefato: grafo.** "Grafos de redes criminosas" não é tabela nem gráfico
>   de barras — é rede de entidades e relações, que o harness não modela (§6.1). E há uma
>   convergência bonita: o bundle OKF do `knowledge` **também é um grafo** (links Markdown = arestas
>   dirigidas). Grafo de conhecimento e grafo de rede criminosa têm a mesma forma. Um único tipo
>   de artefato serve aos dois pacotes.
>
> A prioridade de `cyber` segue atrás de `studio` por volume de uso, mas pelo motivo certo — não
> por ausência de demanda. E a ordem em ondas do documento de pacotes (análise local read-only
> primeiro, ações de rede por último) continua acertada: extração de dados e grafos caem na
> primeira onda, a mais barata.

---

## 6. As lacunas de Core que os 13 revelam

Esta é a parte acionável. O pacote é embalagem; o que segue trava o trabalho hoje.

### 6.1 Artefatos de mídia não são cidadãos de primeira classe

O harness modela hoje três tipos de artefato: `data_table`, `chart` e `image`. Só isso.

Mas dez dos treze casos produzem **PDF, vídeo, áudio, legenda, apresentação ou folha de
impressão** — nenhum dos quais o harness sabe representar, exibir, versionar ou encadear. O
resultado sai como "um arquivo que apareceu numa pasta", fora do modelo de dados. Numa bancada,
o artefato produzido é o objeto central; aqui ele é o que escapa pela borda.

**Lacuna:** ampliar o modelo de artefatos para documento e mídia, com pré-visualização e
identidade própria (de onde veio, com que ferramenta, a partir de quê).

### 6.2 Falta encadeamento — F6 resolve o outro eixo

O caso #8 é uma cadeia explícita: vídeo → extrair áudio → transcrever → buscar imagens. O #4 é
outra: N CSVs → análise → relatório → PDF. O #13 é uma conversão em dois passos.

As Rotinas (F6) resolvem **fan-out**: a mesma tarefa aplicada a muitos arquivos (é literalmente
o caso #6). Não resolvem **encadeamento**: muitos passos sobre o mesmo artefato, onde a saída de
um é a entrada do próximo, e onde repetir a receita com outra entrada deveria ser trivial.

Hoje cada passo é uma conversa, e a receita mora na cabeça de quem conduziu.

**Lacuna:** transformar uma sequência bem-sucedida em **receita re-executável**. E note a
conexão: uma receita registrada é exatamente a *proveniência* do artefato — o mesmo objeto
resolve "como refaço isto?" e "como provo como isto foi feito?".

### 6.3 F12 não é acessório — é o coração

Oito dos treze casos dependem de um binário externo (ffmpeg, yt-dlp, whisper, ferramentas de
PDF, imagemagick, conversores). O caso #10 é, na sua própria descrição, *"automatizando uso de
yt-dlp"*.

A importação de CLIs como ferramentas governadas (F12) está em Fase 0 — só o spike read-only do
Obsidian, de 12/07. As fases 1–4 estão pendentes de decisões de contrato.

**Se 8 de 13 usos passam por ali, F12 deixou de ser "após F7 Fase 3" e virou caminho crítico.**
E o desenho dela está certo: CLI não vira shell genérico, vira ferramentas atômicas tipadas e
governadas. É justamente esse desenho que permite ao harness ser uma bancada **governada** em
vez de um terminal com um LLM em cima.

### 6.4 Diagramação é uma capacidade, não um detalhe

"PDF bonito", "relatório bonito e organizado", "montagem para impressão fácil em gráfica",
"apresentação". Em quatro casos, **a qualidade da peça final é o produto**, não um acabamento.

Isso é território de skill + template + tipografia, e hoje depende de você invocar uma skill
específica que sabe fazer isso. Merece existir como capacidade nomeada, com templates
versionados e reutilizáveis — que é, aliás, exatamente o tipo de recurso que um pacote de
domínio distribui.

### 6.5 O produto foi arquitetado para o caso raro — e a correção já começou

Este é o ponto mais desconfortável e o mais útil.

Dos 13, **apenas o #5 é uma relação duradoura** — criar e *manter* uma wiki, consultada
constantemente, integrada a processos. Os outros doze são **trabalhos**: faça isto, me dê o
arquivo, acabou.

E o harness é construído em torno de **Projetos**: pasta persistente, estado Git, perfis de
sigilo, pacotes de conhecimento, sessões que continuam. Tudo isso é infraestrutura para o #5 —
o caso que apareceu uma vez em treze.

A boa notícia: **você já percebeu isso e já começou a corrigir.** As decisões sobre skills e
tools em conversas avulsas (jul/2026) e o commit recente *"Agora arquivo pode ser inserido em
conversa avulsa ou projeto"* movem o produto exatamente nessa direção — do projeto para o
trabalho. Esta análise apenas dá nome ao movimento e sugere levá-lo até o fim: **a conversa
avulsa com arquivos e ferramentas não é um atalho para quem tem preguiça de criar projeto — é o
modo principal de uso.**

---

## 7. O que isso muda na análise do Buzz

Confirma a maior parte e afia um ponto.

- **Fila de aprovações pendentes** — confirmada pelo caso #6 (batch sobre muitos arquivos),
  que é um uso real e não hipotético.
- **Assinatura de pacotes** — confirmada e reforçada: você instala ferramentas Python de PDF e
  adaptadores de CLI, ou seja, código executável, rotineiramente.
- **Caixa de entrada** — confirmada como o lugar onde resultados de batch pousam.
- **Vários agentes no mesmo assunto** — segue sem nenhuma evidência. Mantida adiada.
- **Recorte publicável** — **precisa ser redefinido.** Eu o descrevi como "extrair a conclusão
  de uma conversa". Nos seus usos, a peça publicável **já é o artefato** — o PDF, a
  apresentação, o vídeo. O que falta não é extrair conclusão: é **anexar ao artefato a receita
  que o produziu**. Isso converge com §6.2, e a definição melhor é: *artefato + receita +
  autoria*.

> **Correção (2026-08-02).** Eu havia concluído que "nenhum dos 13 casos é trabalho em grupo" e
> rebaixado mais um degrau a urgência do Buzz. **Errado, e pelo mesmo vício da correção anterior:**
> perguntei o que a ferramenta faz hoje, não o que o trabalho exige. O usuário integra a Unidade
> de Gestão Estratégica da PF em Minas Gerais, e o time **recebe muitas demandas de transformação
> de arquivos** — ou seja, os 13 casos *são* trabalho de time; eu só não tinha visto o time.
>
> A coordenação hoje acontece por **Teams e WhatsApp**, no padrão "sobe o arquivo, manda para
> todos, espera opiniões". Isso inverte um argumento inteiro meu (§8 abaixo): o problema de
> governança não está no harness — está no **repasse**. O material passa por perfis de sigilo,
> gates e auditoria dentro do PLEIADES e depois é colado num grupo de WhatsApp. A máquina de
> governança protege o meio do caminho e larga a mão exatamente na ponta.
>
> Isso eleva a urgência do trabalho em grupo e muda o peso do argumento de auto-hospedagem do
> Buzz, que eu havia tratado só como custo de infraestrutura: guardar a discussão em base própria
> não é conforto, é a correção de uma brecha real. Ver
> [`trabalho-em-grupo-e-buzz.md`](trabalho-em-grupo-e-buzz.md) §6A e
> [`agentes-nao-assistidos.md`](agentes-nao-assistidos.md).

---

## 8. Sigilo: a brecha não está onde eu procurei

Dos 13 casos, **nenhum aparenta ser sigiloso**: legislação ambiental é pública, anúncio de
evento é público, vídeo do YouTube é público, apresentação é para mostrar. Daí eu havia sugerido
que a máquina de governança fosse "seguro, não o motor do valor diário", e que não deveria cobrar
pedágio no caso comum.

**A primeira metade continua válida; a segunda estava mal colocada.** Sabendo que o destino
desses artefatos é uma discussão de time que hoje corre por Teams e WhatsApp, o quadro vira:

- O harness aplica perfis de sigilo, gates e auditoria **enquanto o trabalho acontece**.
- Na hora de discutir o resultado, o artefato sai por um canal fora do controle institucional,
  sem proveniência, sem autoria verificável e sem retenção sob domínio da PF.

Ou seja: **a governança é rigorosa no meio do processo e inexistente na ponta.** Isso é pior do
que não ter governança nenhuma, porque produz a sensação de controle sem o controle.

A consequência prática inverte minha recomendação anterior. Não se trata de aliviar o pedágio no
caso comum — trata-se de **estender a cobertura até onde o artefato realmente vai**. E há um ganho
disponível antes de qualquer decisão sobre plataforma: um artefato que carrega **receita e autoria**
(§6.2, §7) já é melhor do que um arquivo solto no grupo, *mesmo que continue sendo enviado pelo
WhatsApp*. Quem recebe passa a saber de onde veio, como foi feito e por quem — o que hoje se perde
por completo.

---

## 9. Recomendações

1. **Fechar as lacunas de Core de §6.1 e §6.2** — artefatos de documento/mídia de primeira
   classe, e receita re-executável. São as duas que travam nove casos de uma vez.
2. **Promover F12 a caminho crítico** — 8 de 13 usos passam por binário externo, e ela está na
   Fase 0.
3. **Reconhecer `pleiades-studio` como o terceiro pacote**, e reexaminar a prioridade de
   `pleiades-cyber` à luz de zero casos reais.
4. **Assumir a conversa avulsa como modo principal** (§6.5), levando adiante o movimento que os
   commits recentes já iniciaram.
5. **Redefinir o "recorte publicável" como artefato + receita + autoria** em
   [`trabalho-em-grupo-e-buzz.md`](trabalho-em-grupo-e-buzz.md) §4.2.
6. **Manter a análise do Buzz onde está** — sem urgência nova.

---

## 10. Perguntas em aberto

1. **Os outros 7+ casos mudam o quadro?** Especificamente: aparece trabalho em grupo? Aparece
   algo sigiloso? Aparece algo `cyber`?
2. **`pleiades-studio` é um pacote ou três?** A resposta depende de quantas ferramentas cada
   sub-área acumular, e pode esperar.
3. **A "receita re-executável" (§6.2) é uma Rotina F6 generalizada ou um objeto novo?** F6 hoje
   modela fan-out; encadeamento é outro eixo. Vale decidir antes de implementar qualquer um dos
   dois.
4. **Quanto do valor de #5 (a wiki) vem do harness e quanto do Obsidian?** É o único caso
   duradouro, e entender isso decide o peso futuro do `pleiades-knowledge`.
