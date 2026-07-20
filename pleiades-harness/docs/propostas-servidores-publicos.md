# Propostas — ferramentas, applets, skills e funcionalidades para o serviço público

**Status:** Proposta para discussão (brainstorm estruturado, sem compromisso de implementação)
**Data:** 2026-07-20
**Escopo:** `pleiades-harness` — trabalhadores do conhecimento no serviço público, com foco em
três perfis: servidores administrativos, auditores fiscais e policiais federais (peritos em especial)
**Documentos relacionados:** `features-overview.md`, `feature-f7-ferramentas.md` (§11 — ondas A/B/C),
`feature-f13-applets-governados.md`, `feature-f4-analise-de-dados.md`, `feature-f6-automacoes.md`,
`feature-f3-conhecimento-local-okf.md`, `pacotes-de-dominio-e-edicoes.md`, `feature-f12-importacao-de-clis.md`

---

## 1. Método e princípios

Estas propostas foram derivadas do cruzamento entre (a) a documentação existente do harness e
(b) os fluxos de trabalho reais dos três perfis-alvo. Princípios respeitados:

1. **Não duplicar o que já está especificado.** As ferramentas das ondas A/B/C do F7 §11
   (`extrair_texto_documento`, `extrair_metadados_forenses`, `extrair_entidades_indicadores`,
   `inventariar_arquivos`, `comparar_documentos`, `transcrever_midia`, `analisar_geodados`,
   `renderizar_laudo`, conectores SEI/ePol) são pré-requisitos aqui, não repropostas.
2. **Mesma filosofia de ondas:** primeiro leitura local determinística (sem rede, sem escrita),
   depois análise especializada, por último efeitos governados.
3. **Ferramenta executa o verificável; skill ensina o procedimental; applet dá face visual ao
   recorrente** — divisão de trabalho do F7 §11 e F13 §2.
4. **Tudo distribui pelos mecanismos existentes:** pacote F7/F13, export F9, registro F10,
   `DomainPack`. Nada aqui cria um segundo ecossistema.

### 1.1 O insight transversal: proveniência é o produto

Os três perfis compartilham uma exigência que os "chatbots de escritório" ignoram: o trabalho
deles é **contestável por terceiros** (contraditório judicial, recurso administrativo, defesa
do autuado, revisão do TCU/CGU). O diferencial competitivo do harness não é "IA que redige
mais rápido" — é **"IA cujo caminho até a conclusão é auditável e reproduzível"**. Várias
propostas abaixo (Anexo de Método §5.1, cadeia de custódia §4.2, datasets com proveniência)
exploram exatamente esse ângulo, que nenhum concorrente genérico oferece.

---

## 2. Novos pacotes de domínio

`pacotes-de-dominio-e-edicoes.md` define `pleiades-knowledge` e `pleiades-cyber`. Os perfis-alvo
pedem três pacotes adicionais (mesmo contrato `DomainPack`, mesmas regras):

| Pacote | Público | Conteúdo típico |
|---|---|---|
| `pleiades-pericia` | Peritos criminais (PF, polícias científicas) | Ferramentas forenses locais, applets de custódia/linha do tempo/vínculos, skills de laudo, quesitos padrão |
| `pleiades-fiscal` | Auditores fiscais (RFB, estados, municípios) | Parsers de documentos fiscais, consultas DuckDB prontas para malhas/cruzamentos, skills de auto de infração |
| `pleiades-gov` | Servidores administrativos em geral | Leitor de processo SEI exportado, skills de redação oficial e linguagem simples, templates de despacho/nota técnica |

O `pleiades-pericia` intersecta o `pleiades-cyber` (perícia computacional); a fronteira sugerida:
cyber = rede, logs, IOCs, malware; perícia = documentos, mídia, locais, custódia, laudo. Ferramentas
compartilhadas (hash, metadados) vivem no Core ou num pacote-base comum.

---

## 3. Ferramentas F7 novas

### 3.1 Onda A' — leitura local determinística (sem rede, sem escrita)

Complementam a onda A do F7 §11. Todas produzem `{ model_text, artifact }` com linhas
estruturadas e proveniência (`source_file`, `source_sha256`, página/posição), alimentando o F4.

#### `validar_identificadores` *(fiscal, perícia, admin — esforço baixo, valor imediato)*

Valida dígitos verificadores e estrutura de identificadores brasileiros: CPF, CNPJ, PIS/NIT,
título de eleitor, RENAVAM, chave de acesso NF-e (44 dígitos), CNJ (numeração única de processos),
código de barras FEBRABAN/GRU, IMEI. Complemento determinístico de `extrair_entidades_indicadores`:
a extração acha candidatos; esta ferramenta separa válidos de inválidos/digitados errado.

```jsonc
{
  "name": "validar_identificadores",
  "parameters": { "type": "object", "properties": {
    "valores": { "type": "array", "items": { "type": "string" } },
    "tipo": { "type": "string", "enum": ["auto", "cpf", "cnpj", "nfe", "cnj", "pis", "titulo", "renavam"] }
  }, "required": ["valores"] },
  "execution": { "kind": "subprocess", "command": ["node", "run.mjs"], "output": "json" },
  "permissions": { "filesystem": "none", "network": false, "runs_external_binary": false }
}
```

Puro cálculo (nem lê arquivo) — a ferramenta de menor risco possível; boa candidata a
"primeira ferramenta do pacote" nos três domínios.

#### `verificar_assinatura_documento` *(admin, perícia — diferencial forte)*

Verifica assinaturas digitais ICP-Brasil embutidas em PDFs (PAdES) e arquivos `.p7s` (CAdES):
integridade criptográfica, cadeia de certificação até a AC-Raiz ICP-Brasil (âncoras embarcadas
no pacote — sem rede), CPF/CNPJ do signatário, carimbo de tempo, cobertura da assinatura
(documento inteiro × parcial). Servidor administrativo confere autenticidade de documento
recebido; perito atesta integridade de evidência documental.

- Saída: uma linha por assinatura (`signatario`, `cpf_cnpj`, `valido`, `cadeia_ok`,
  `assinado_em`, `cobre_documento_inteiro`, `alertas`).
- Verificação de revogação (OCSP/CRL) exige rede → parâmetro opcional que só funciona com
  `network: true` e gate; o padrão é verificação offline com aviso explícito de que revogação
  não foi checada.
- Requisito: `openssl` ou implementação Node pura (decidir no detalhamento).

#### `ler_processo_sei` *(admin, todos — provavelmente a proposta de maior alcance)*

O conector SEI (F7 §11.1) exige rede, autenticação institucional e onda C. Mas há um degrau
anterior de enorme valor e risco zero: **ler o processo exportado**. Todo servidor consegue
exportar um processo SEI em PDF único ou ZIP de HTMLs pela própria UI do SEI. A ferramenta:

1. detecta o formato de exportação (PDF concatenado com marcadores × ZIP de HTMLs);
2. segmenta o processo em documentos individuais (tipo, número, data, unidade, signatário);
3. produz `data_table` com uma linha por documento + árvore do processo em `model_text`;
4. opcionalmente extrai o texto de cada documento (reusando `extrair_texto_documento`).

Habilita imediatamente os fluxos "resuma este processo", "monte a cronologia", "quais
documentos ainda não foram respondidos", "compare o parecer X com o despacho Y" — em cima
de um artefato que o usuário já sabe gerar, 100% local, `workspace_read`. É também a fonte
natural do applet Linha do Tempo (§4.1). O mesmo padrão vale depois para exportações do
ePol e do PJe (variações do parser, mesmo contrato de saída).

#### `ler_documentos_fiscais` *(fiscal — âncora do `pleiades-fiscal`)*

Parser de documentos fiscais eletrônicos brasileiros, todos XML de esquema público:
NF-e/NFC-e (nota fiscal), CT-e (transporte), NFS-e, MDF-e. Recebe pasta/glob de XMLs e produz
datasets normalizados: uma tabela de cabeçalhos (emitente, destinatário, valores, chave),
uma de itens (produto, NCM, CFOP, quantidades, valores), uma de eventos (cancelamento, CC-e).

- É o "hello world" perfeito do fluxo F7 §11.2 → F4: milhares de XMLs viram um DuckDB
  consultável em português ("total por CFOP", "notas canceladas após 24h", "fornecedores
  com NCM incompatível com CNAE").
- Extensão natural: arquivos SPED (EFD ICMS/IPI, ECD, ECF — layouts posicionais públicos)
  como segundo formato, `ler_sped`.
- Determinístico, local, `workspace_read`. A validação de dígito da chave reutiliza
  `validar_identificadores`.

#### `ler_extrato_financeiro` *(perícia financeira, fiscal)*

Normaliza extratos bancários e faturas em formatos estruturados (OFX, CSV dos principais
bancos, CNAB 240/400) para um dataset único: `data`, `valor`, `contraparte`, `documento`,
`saldo`, `origem`. Análise financeira em inquéritos (afastamento de sigilo bancário) e
auditorias hoje consome semanas de "arrumação de planilha" antes de qualquer análise.
PDF de extrato (sem camada estruturada) fica explicitamente **fora** do MVP — é OCR + layout
por banco, esforço aberto; registrar como evolução.

#### `deduplicar_midia` *(perícia)*

Hash perceptual (pHash/dHash) de imagens e vídeos (frames amostrados) do workspace:
identifica duplicatas e quase-duplicatas em apreensões grandes, produz clusters com
representante por grupo. Uma linha por arquivo (`phash`, `cluster_id`, `e_representante`),
alimenta a Galeria de evidências (F13 §2) e reduz drasticamente o volume de triagem manual.
Requisito: `sharp`/`ffmpeg`. Sem rede; leitura apenas.

### 3.2 Onda B' — análise especializada

#### `montar_linha_do_tempo` *(todos)*

Consolida datasets heterogêneos do projeto que contenham colunas temporais (saída de
`ler_processo_sei`, `extrair_metadados_forenses`, `transcrever_midia`, `ler_extrato_financeiro`,
logs do F4) num dataset canônico de eventos: `quando` (com precisão declarada), `o_que`,
`quem`, `fonte`, `confianca`, proveniência. É deliberadamente uma ferramenta (mapeamento
verificável de colunas → eventos) e não "o modelo monta a cronologia": o modelo *sugere* o
mapeamento; a ferramenta o *executa* determinicamente. Face applet no §4.1.

#### `anonimizar_dataset` *(todos — pré-requisito de colaboração)*

Pseudonimização governada: recebe dataset + política (colunas/tipos a mascarar) e produz cópia
com CPF/CNPJ/nomes/contas substituídos por tokens estáveis (`PESSOA_01`, `CONTA_03` — mesmo
valor ⇒ mesmo token, preservando junções e análise de vínculos), mais a tabela de
correspondência gravada **separadamente** sob gate de escrita. Casos: compartilhar análise com
colega sem compartilhar dados pessoais (LGPD), preparar dado para rota de inferência menos
restrita quando a política do projeto exigir minimização. Importante: é *pseudonimização*
(reversível por quem detém a tabela), não anonimização — a UI deve dizer isso com todas as
letras para não vender segurança que não existe.

### 3.3 Onda C' — efeitos governados (depois de rede/auth institucionais)

Registradas para não perder, na ordem de dependência do F7 §11:

- `consultar_diario_oficial` — busca em DOU/DOEs (APIs públicas; rede com allowlist);
- `consultar_cadastros_publicos` — CNPJ na Receita (dados abertos), CEP, tabelas de
  referência (NCM, CNAE, municípios IBGE) — leitura pública, mas ainda assim rede + gate;
- conector SEI/ePol (já previsto no F7 §11.1) — o `ler_processo_sei` do §3.1 é o degrau
  local que valida o modelo de dados antes do conector.

---

## 4. Applets F13 novos

Todos no padrão "um pacote, duas faces" (a face tool produz o dataset; a face applet o torna
navegável) e todos viáveis com o bridge v1 já implementado (leitura + escrita gated + storage).

### 4.1 Linha do tempo do caso *(todos os perfis — candidato a 3º applet do sistema)*

Visualização temporal do dataset canônico de `montar_linha_do_tempo`: zoom, filtro por fonte/
ator/tipo, cor por origem, clique abre a proveniência do evento (arquivo, página, hash).
Anotações do usuário (marcos, períodos de interesse) via `storage` do applet ou arquivo de
anotações com gate de escrita. Perito reconstrói a dinâmica dos fatos; auditor enxerga o fluxo
temporal de operações; administrativo vê a tramitação do processo. SVG local, sem libs externas
(CSP do F13 §6 já obriga).

### 4.2 Cadeia de custódia *(perícia — aderência direta ao CPP arts. 158-A a 158-F)*

Registro estruturado de vestígios digitais do projeto: cada item com identificador, descrição,
hashes (via `tools.run('hash_arquivo')` — a tool já existe como exemplo vivo), datas, agente,
e **histórico append-only de movimentações** (recebimento, acesso, processamento, transferência).
Grava em `cadeia-de-custodia.jsonl` no workspace (dado do usuário em arquivo visível e
versionável — F13 §7.5), com gate de escrita por sessão. O botão "Conferir integridade"
re-hasheia os arquivos e destaca divergências. Com Git do projeto ativo, cada movimentação
commitada dá trilha imutável de graça. É o applet que transforma "governança e auditoria" de
argumento abstrato em recurso que o perito usa todo dia.

### 4.3 Grafo de vínculos *(perícia, fiscal — o applet de maior efeito-demo)*

Análise de vínculos leve sobre datasets do projeto: nós = entidades (CPF, CNPJ, telefone,
conta, e-mail — saída de `extrair_entidades_indicadores`, `ler_documentos_fiscais`,
`ler_extrato_financeiro`), arestas = coocorrência ou transação (mesmo documento, transferência,
sociedade). Layout força-dirigida em SVG/Canvas local, filtro por tipo/grau, destaque de
caminhos entre dois nós, exportação da subrede selecionada como dataset (gate de escrita).
Não é um substituto do i2/Caseboard — é o degrau "80% do valor para o caso pequeno, dentro do
perímetro, sem licença". A face tool (`montar_grafo_vinculos`) materializa a tabela de arestas
com proveniência; o applet só renderiza e navega — mesma divisão verificável do §4.1.

### 4.4 Conferidor de laudo/relatório *(perícia, fiscal, admin)*

O usuário aponta o rascunho (laudo, relatório de auditoria, nota técnica) e o applet executa
uma revisão estruturada por checklist: quesitos todos respondidos? cada afirmação factual tem
fonte/evidência citada? valores citados batem com os datasets do projeto (conferência
determinística via `executar_sql`)? seções obrigatórias presentes (conforme template do domínio)?
Usa `pleiades.infer` com persona revisora (gate de 1ª chamada; rota resolve pela política do
projeto) para os itens qualitativos e ferramentas para os quantitativos. O resultado é uma
lista de apontamentos aprovar/descartar — **não** edita o documento (o texto continua do
usuário, coerente com F7 §11.1).

### 4.5 Triagem de achados *(já era candidata — reforço de prioridade)*

A F13 §11 já lista "triagem de achados" como candidato a 3º applet do sistema. Este documento
reforça: para os três perfis, aprovar/descartar linhas de dataset (entidades extraídas,
duplicatas de mídia, apontamentos do conferidor, divergências fiscais) é o gesto de trabalho
mais frequente. Vale promovê-la a applet do sistema genérico ("Triagem" sobre qualquer
`data_table` com coluna de decisão) em vez de um applet por caso.

---

## 5. Funcionalidades de plataforma

### 5.1 Anexo de Método (relatório de reprodutibilidade) — **a proposta estratégica deste documento**

Laudos e relatórios produzidos com IA enfrentarão, cada vez mais, a pergunta do contraditório:
*"como exatamente a ferramenta chegou a isso?"*. O harness é o único produto da categoria que
já registra a resposta (`AuditEvent` por inferência, tool call, escrita — com hash, rota,
modelo). Falta só a **saída editorial**: um comando "Gerar anexo de método" no projeto que
compila, a partir da auditoria:

- inventário de arquivos de entrada com hashes;
- ferramentas executadas (nome, versão, hash do pacote, parâmetros, quando);
- modelos e rotas de inferência utilizados (com a política de sigilo vigente);
- consultas SQL executadas e datasets derivados (com proveniência);
- escritas aprovadas (o quê, quando, diff-stat).

Formato: Markdown no workspace (conversão a DOCX/PDF via ferramenta F7, como decidido no
F6 §10.1). Esforço baixo (os dados já existem no store); valor institucional altíssimo —
transforma a auditoria de "camada de segurança" em **peça do trabalho entregue**. Para o
perito, vira apêndice do laudo; para o auditor, papel de trabalho; para o gestor, evidência
de conformidade com as diretrizes de uso de IA no setor público.

### 5.2 Priorizar o F14 (visualizador de arquivos)

A F13 §13 já reserva o F14. Este documento registra o argumento de prioridade: os três perfis
vivem dentro de PDFs, imagens e planilhas. Cada "abra no aplicativo externo" quebra o fluxo e
tira o documento do perímetro visual do harness. O host da F13 já é a fundação; pdf.js e um
visualizador de imagens com zoom cobrem 80% do uso. Sem F14, os applets §4.2–§4.4 perdem
metade da fluidez (clicar na proveniência deveria abrir o documento na página certa).

### 5.3 Templates de Rotina nos pacotes de domínio

`DomainPack.resources.routines` já existe no contrato. Vale especificar cedo os primeiros
exemplos concretos, porque são o material de demonstração mais persuasivo por perfil:

- **admin:** "classificar documentos da pasta de entrada por tipo e urgência";
- **fiscal:** "para cada XML da pasta, validar chave, conferir totais e apontar inconsistências";
- **perícia:** "para cada mídia da pasta, extrair metadados + hash + transcrever se áudio".

### 5.4 Wikis OKF de referência por domínio

A F3 torna bundles OKF navegáveis; o exemplo vivo (`wiki-legislacao-ambiental`) prova o
formato. Cada pacote de domínio deve embarcar um bundle OKF inicial: redação oficial e
fluxos SEI (`pleiades-gov`); tabelas NCM/CFOP/CST anotadas e teses recorrentes
(`pleiades-fiscal`); procedimentos periciais e quesitos padrão por tipo de exame
(`pleiades-pericia`). Conteúdo é trabalho editorial, não de engenharia — candidato ideal
para coautoria com design partners das respectivas carreiras.

---

## 6. Skills e personas por pacote (conhecimento procedural)

Skills ensinam *como*; ficam nos pacotes de domínio, atuando junto às ferramentas acima:

| Pacote | Skills | Personas |
|---|---|---|
| `pleiades-gov` | Redação oficial (padrão Manual da Presidência); Linguagem simples (reescrita de comunicações ao cidadão); Elaboração de nota técnica/despacho; Resumo de processo com apontamento de pendências | "Revisor de redação oficial", "Analista de processo" |
| `pleiades-fiscal` | Estrutura de auto de infração (fato, enquadramento, prova, valoração); Papéis de trabalho de auditoria; Interpretação de cruzamentos (o que um CFOP × CNAE divergente pode significar — com ressalvas) | "Auditor revisor" (cético, exige evidência por afirmação) |
| `pleiades-pericia` | Redação de laudo (estrutura, objetividade, cadeia de inferência explícita); Cadeia de custódia CPP 158-A–F; Resposta a quesitos (responder o perguntado, declarar limitações); Vocabulário técnico × linguagem acessível ao juízo | "Perito revisor", "Assistente de quesitos" |

Regra comum a todas (alinhada ao F7 §11): a skill **nunca** afirma fato que não esteja em
dataset/documento do projeto; toda afirmação factual sai com fonte. O "Conferidor" (§4.4) é a
materialização executável dessa regra.

---

## 7. Priorização sugerida

Critério: valor no perfil-alvo × esforço × dependências já prontas (F7/F13 implementadas).

| # | Proposta | Perfis | Esforço | Por quê primeiro |
|---|---|---|---|---|
| 1 | `validar_identificadores` (§3.1) | todos | Muito baixo | Zero risco, útil em toda demo, exercita o catálogo |
| 2 | `ler_processo_sei` (§3.1) | admin, todos | Médio | Maior alcance; nenhuma dependência de rede/auth |
| 3 | Anexo de Método (§5.1) | todos | Baixo–médio | Dados já existem; diferencial estratégico único |
| 4 | Applet Triagem genérica (§4.5) | todos | Médio | Já era candidata F13; destrava os demais fluxos de revisão |
| 5 | `ler_documentos_fiscais` (§3.1) | fiscal | Médio | Âncora do `pleiades-fiscal`; melhor demo do F4 |
| 6 | Applet Cadeia de custódia (§4.2) | perícia | Médio | Governança como recurso de uso diário; usa `hash_arquivo` existente |
| 7 | `montar_linha_do_tempo` + applet (§3.2, §4.1) | todos | Médio–alto | Consolida valor dos extratores; depende de datasets existirem |
| 8 | Grafo de vínculos (§4.3) | perícia, fiscal | Alto | Efeito-demo máximo; deixar para quando houver 2–3 extratores maduros |
| 9 | `verificar_assinatura_documento` (§3.1) | admin, perícia | Médio | Valor claro; detalhar a questão OCSP/offline antes |
| 10 | `anonimizar_dataset` (§3.2) | todos | Médio | Ganha importância quando F9/F10 (compartilhamento) forem usados de fato |

Demais itens (§3.3, §5.2–§5.4, deduplicação de mídia, extratos) seguem por demanda dos
design partners de cada carreira.

## 8. Questões em aberto

1. **Fronteira `pleiades-pericia` × `pleiades-cyber`:** ferramentas comuns (hash, metadados,
   entidades) viram pacote-base compartilhado ou permanecem no Core?
2. **`ler_processo_sei`:** quais versões/formatos de exportação do SEI cobrir no MVP
   (PDF único × ZIP HTML variam por versão do SEI)? Colher amostras reais com design partners.
3. **Triagem genérica (§4.5):** qual o contrato mínimo de "dataset triável" (coluna de
   decisão, coluna de contexto) para o applet ser reutilizável entre domínios?
4. **Anexo de Método:** nível de detalhe configurável? (o hash do modelo e a consulta SQL
   interessam ao contraditório; o prompt completo pode expor estratégia de investigação —
   interage com `payload_storage_policy`.)
5. **Grafo de vínculos:** SVG puro aguenta quantos nós antes de precisar de Canvas/WebGL?
   Definir teto honesto do MVP (ex.: 2.000 nós) e comportamento acima dele (amostragem).
6. **Skills de domínio:** quem valida o conteúdo procedimental (manuais internos são, por
   vezes, restritos)? Provável: esqueleto genérico no pacote público + OKF interno da
   instituição por cima (F3 já permite).
