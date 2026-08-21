# Buzz (Block) × PLEIADES Desktop — integrar ou absorver?

**Status:** Análise para decisão — nenhuma implementação proposta ainda
**Data:** 2026-08-02
**Escopo:** `pleiades-harness` (app Electron desktop) e sua fronteira com o `pleiades-server`
**Documento companheiro:** [`trabalho-em-grupo-e-buzz.md`](trabalho-em-grupo-e-buzz.md) — a mesma
questão sem jargão, focada em *quais funcionalidades criar* e se elas se pagam no uso solitário.
**Documentos relacionados:** `desktop-harness-requirements-v3b.md` (§7, §10A, §14.8, §15.5, §15.6),
`features-overview.md`, `feature-f6-automacoes.md` (§1 — recorte "o harness é um cliente"),
`feature-f9-exportacao-importacao-de-recursos.md`, `feature-f10-registro-de-recursos.md`,
`embedded-pi-spec.md`

**Referências externas:**
- [block/buzz — repositório](https://github.com/block/buzz)
- [buzz-acp — harness ACP para Goose/Codex/Claude Code](https://github.com/block/buzz/tree/main/crates/buzz-acp)
- [Agent Client Protocol (ACP)](https://agentclientprotocol.com/)
- [Connect custom ACP agent — issue #2278](https://github.com/block/buzz/issues/2278)

---

## 1. Resumo executivo

**A intuição do enunciado está correta, e a assimetria é maior do que parece:** o
`pleiades-harness` é profundo num eixo (governança de conteúdo e de execução para *uma* pessoa
num contexto regulado) e o Buzz é profundo num eixo ortogonal (coordenação verificável entre
*muitos* participantes, humanos e agentes). Eles não competem — quase não se tocam.

Mas a recomendação **não** é "integrar", e sim:

| Alternativa | Veredito | Por quê, em uma linha |
|---|---|---|
| **1a.** Pi do harness como agente sob `buzz-acp` | ❌ Não fazer | Publica um agente que *parece* PLEIADES mas roda **sem nenhuma** governança do PLEIADES — a governança mora no Electron, não no Pi. |
| **1b.** Harness rodando headless como agente Buzz | ❌ Não fazer | Contraria a decisão de produto registrada em F6 §1 ("sem webhooks, sem API local, sem execução headless") e transforma gates síncronos em impasses. |
| **1c.** `pleiades-server` como host ACP, harness como cliente | 🟡 Viável, futuro | Coerente com a arquitetura, mas exige que a instituição opere um relay Nostr *além* do servidor que já existe. Só se houver demanda real. |
| **2.** Absorver conceitos do Buzz no harness | ✅ **Recomendado** | Três ideias do Buzz resolvem lacunas reais e já mapeadas do PLEIADES, sem importar a infraestrutura dele. |

O ganho concreto está na alternativa 2, e o item de maior valor não é colaboração — é
**trilha de auditoria à prova de adulteração**, que num contexto de perícia/laudo vale mais
do que qualquer feature de chat em grupo.

---

## 2. O que o Buzz é, de fato

Verificado no repositório e na documentação do `buzz-acp`:

- **Um relay Nostr auto-hospedado**, em Rust (Axum), com PostgreSQL (eventos + busca
  full-text), Redis (pub/sub, presença) e S3/MinIO (mídia). Clientes: desktop (Tauri +
  React), mobile (Flutter), CLI.
- **Princípio central:** *"One community. One identity model. One event log."* Mensagem,
  patch de código, passo de CI, aprovação — tudo é um **evento assinado** no mesmo log
  pesquisável. Não há blockchain nem token; o par de chaves serve só para identidade e
  assinatura.
- **Agentes são membros, não bots.** Cada agente tem seu próprio par de chaves Nostr, suas
  próprias participações em canais e sua própria trilha. *"As mesmas prerrogativas de um
  colega humano, a mesma trilha de auditoria, um par de chaves diferente."*
- **`buzz-acp`** é a peça que interessa tecnicamente: um processo que escuta `@menções` no
  relay e conversa com um subprocesso agente via **JSON-RPC sobre stdio no padrão ACP**
  (`initialize` → `session/new` → `session/prompt` → `session/update`* → `stopReason`), com
  fila por canal (no máximo um prompt em voo por canal). Já traz harnesses prontos para
  **Goose, Codex e Claude Code**, e aceita qualquer binário que fale ACP via
  `BUZZ_ACP_AGENT_COMMAND`.
- **Configuração de um agente:** gerar par de chaves (`buzz-admin generate-key`), registrar a
  chave pública como membro no relay, e dar a chave privada ao processo em
  `BUZZ_PRIVATE_KEY`. O harness descobre por REST os canais em que o agente é membro e se
  inscreve automaticamente.
- **Estado declarado:** relay, canais, threads, busca, logs de auditoria, app desktop, CLI,
  workflows YAML e eventos Git funcionando; **gates de aprovação de workflow em andamento**;
  reputação por web-of-trust no futuro.

---

## 3. Onde cada um é profundo

O `pleiades-harness` acumulou, ao longo de v3b + F1–F13, uma pilha de governança que não tem
equivalente no Buzz:

- **`SecrecyProfile` × `InferencePath`** (`packages/contracts/src/index.ts:17-41`) — quatro
  destinos de inferência (`local_only`, `pleiades_server`, `pi_provider`, `openai_compat`)
  cruzados com quatro perfis de sigilo por projeto, com `SECRECY_ALLOWED_PATHS` decidindo
  o que é sequer selecionável. `local_strict` significa, literalmente, *conteúdo de arquivo
  nunca sai da máquina*.
- **Dupla lista branca de modelos** (`ModelEndpoint.shared_locally` +
  `approved_centrally`) — governança de modelo com origem local e central.
- **Permission gates com escopo** (`ApprovalScope`: `once`/`session`/`rule`/`workspace`) e
  três `PermissionProfile` anti-fadiga.
- **Aprovação de diff por arquivo** antes de qualquer escrita.
- **Confirmação pré-envio** quando conteúdo de `@`-menção vai deixar a máquina.
- **Guarda de prompt injection** (`apps/desktop/src/main/promptInjectionGuard.ts`), cofre de
  segredos de ferramenta, applets governados com limites declarados.
- **Conhecimento local OKF** — wiki navegável por agente, sem vetor, sem infra.

O Buzz não tem nada disso, e nem tenta ter: a segurança dele é de *proveniência*
(quem assinou o quê), não de *contenção* (o que pode sair daqui).

Do outro lado, o PLEIADES não tem nada do que o Buzz resolve:

- **Não existe modelo de usuário.** F10 §2 registra explicitamente: o servidor tem
  `Application`/`ApiKey`, **sem `User`**, e o modelo de "Times" com contas individuais foi
  *deliberadamente adiado*.
- **Não existe canal, presença, nem thread compartilhada.** A colaboração hoje é F9
  (arquivo passado de mão em mão) e F10 (registro versionado com *pull* manual, sem push
  nem streaming).
- **Não existe multi-agente concorrente.** Uma sessão, um Pi, um humano.
- **A trilha de auditoria é local, não assinada e mutável** — `AuditEvent` gravado em
  `~/.pleiades/store.json`. Serve para explicar, não para provar.

**Portanto:** o Buzz cobre exatamente o vazio do PLEIADES, e o PLEIADES cobre exatamente o
vazio do Buzz. A tentação de integrar é compreensível. O problema está em *onde* cada
sistema coloca a fronteira.

---

## 4. Alternativa 1 — integrar

### 4.1 A objeção decisiva: a governança não mora no Pi

Esta é a constatação que derruba a versão intuitiva da integração.

O caminho óbvio seria: *"o `buzz-acp` aceita qualquer binário ACP; o harness roda o Pi; logo,
ligue o Pi ao Buzz."* Mas a arquitetura do harness é:

```
Renderer (React)
   ↓ IPC
Electron main  ←── AQUI mora TODA a governança
   ├── realBackend.ts        (perfis de sigilo, política de inferência)
   ├── toolApprovals.ts      (gates de permissão, escopos)
   ├── promptInjectionGuard.ts
   ├── toolSecrets.ts        (cofre)
   └── piHarness.ts ──spawn──► Pi (o motor, e só)
```

O Pi é o *motor*. Ele não sabe o que é `SecrecyProfile`, não sabe o que é `InferencePath`,
não implementa gate nenhum. Quem decide se uma escrita acontece, se um conteúdo pode sair da
máquina, se um modelo é selecionável — é o processo Electron, via
`packages/contracts` + `apps/desktop/src/main`.

Consequência: **plugar o Pi diretamente no `buzz-acp` produz um agente que herda a marca
PLEIADES e nenhuma das suas garantias.** É o pior resultado possível — a aparência de
governança sem a governança. Como o Core é justamente o que sustenta sigilo, gates e auditoria
para *todos* os domínios (ver `pacotes-de-dominio-e-edicoes.md` §3.1), contorná-lo não é uma
limitação técnica localizada: é abrir mão da premissa do produto inteiro.

*(Detalhe de implementação que confirma o atrito: o Pi 0.80.10 não fala ACP. Ele tem
`--mode rpc`, que é o RPC próprio dele, hoje consumido por `piHarness.ts`. Qualquer ligação
ao Buzz exigiria um shim ACP↔Pi-RPC — trabalho real, e trabalho que só entrega valor se a
governança vier junto.)*

### 4.2 E se o harness inteiro virasse o agente?

Seria a correção da 4.1: expor o **harness** (com governança) como endpoint ACP, em vez do Pi
cru. Duas barreiras, ambas sérias.

**Barreira de produto.** `feature-f6-automacoes.md` §1 registra a decisão, tomada em
discussão de requisitos:

> "O harness é um cliente, acima de tudo. Sem webhooks, sem API local, sem execução
> headless — para APIs existe o PLEIADES SERVER."

O `buzz-acp` exige exatamente um processo headless, de vida longa, que reage a eventos
remotos. Isso não é um ajuste de escopo; é a inversão da decisão.

**Barreira de modelo de interação.** Os gates do PLEIADES são **síncronos e humanos**: o
agente para, a UI pergunta, a pessoa decide. No Buzz, o agente responde a uma menção num
canal, possivelmente sem ninguém olhando. Um `permission_request` viraria um processo
parado indefinidamente segurando a fila do canal (lembrando: `buzz-acp` mantém no máximo um
prompt em voo por canal). Os gates de aprovação de workflow do Buzz — hoje "em andamento" —
são a peça que resolveria isso, e ela ainda não existe.

### 4.3 A topologia que faria sentido (e só depois)

Se algum dia a integração for desejável, a forma coerente é:

```
Relay Buzz  ←──eventos assinados──►  pleiades-server (host ACP + identidade)
                                            ↑
                                     API já existente
                                            ↑
                                  pleiades-harness (cliente, como hoje)
```

O servidor — que já é o canal governado de saída de conteúdo, já tem `Application`/`ApiKey`,
e já está previsto em F10 como registro central — assume o papel de participante do relay. O
harness continua sendo o que decidiu ser: um cliente com humano na frente. Gates que exigem
pessoa viram notificação no harness; gates automatizáveis viram política no servidor.

**Mas repare no custo:** essa topologia pede que a instituição opere um **relay Nostr,
PostgreSQL, Redis e S3** *além* do `pleiades-server` que já existe. Duas infraestruturas
governadas, dois modelos de identidade, dois lugares onde a auditoria mora. Isso só se paga
se a demanda por trabalho em grupo multi-agente for concreta e declarada — não por
antecipação.

### 4.4 Um obstáculo de modelagem que vale registrar

Mesmo na topologia 4.3, há um conceito que hoje não existe nos contratos.

`SecrecyProfile` governa **onde a inferência acontece**. Publicar num relay é outra coisa:
é **onde a conversa fica registrada**. São eixos ortogonais. Um projeto `local_strict`
poderia, em tese, inferir 100% local e ainda assim publicar a transcrição inteira num relay
remoto — o que violaria frontalmente a promessa de `local_strict` ("conteúdo nunca sai da
máquina") sem violar nenhuma regra codificada hoje.

Qualquer integração com o Buzz precisa, antes de mais nada, de um **eixo novo de política:
egresso de registro**, separado de `InferencePath`. É um trabalho de contratos que deve
preceder qualquer linha de código de rede.

---

## 5. Alternativa 2 — o que trazer do Buzz (recomendado)

Três ideias, em ordem de valor. Nenhuma exige Nostr, relay, Rust ou infraestrutura nova.

### 5.1 Trilha de auditoria assinada e encadeada — **maior valor**

**O que o Buzz faz:** todo evento é assinado por uma chave e vive num log append-only. A
proveniência é verificável por terceiros, sem confiar no servidor.

**A lacuna no PLEIADES:** `AuditEvent` é um objeto JSON num arquivo local que qualquer
processo com acesso ao disco pode editar. Ele *narra* o que aconteceu; não *prova*.

**Por que isso importa:** a direção de pacotes de domínio
([`pacotes-de-dominio-e-edicoes.md`](pacotes-de-dominio-e-edicoes.md) §5) já lista "preservação de
hash e cadeia de proveniência dos arquivos analisados" como capacidade que o **Core** precisa
oferecer. Ela é ligada por quem precisa — resposta a incidentes, auditoria regulatória, exame
pericial — mas o mecanismo é geral, e o Core é quem o fornece.

**Absorção proposta, sem Nostr:** encadear `AuditEvent` por hash (cada evento carrega o hash
do anterior) e assinar a cadeia com uma chave do nó, guardada no cofre do SO. O
`HarnessEvent` (`packages/contracts/src/index.ts:838-859`) já tem quase o formato certo —
`event_id`, `session_id`, `type`, `payload`, `timestamp`. Falta `prev_hash` e `signature`.
Isso torna a trilha **à prova de adulteração** e exportável como anexo verificável de laudo.

Custo: baixo. Valor: alto, e independente de qualquer decisão sobre colaboração.

### 5.2 Identidade criptográfica por par de chaves — destrava F10

**O que o Buzz faz:** identidade é um par de chaves, não uma linha numa tabela `users`. Isso
é o que permite ao Buzz ter agentes como membros de primeira classe sem construir um sistema
de contas.

**A lacuna no PLEIADES:** F10 §2 adia "Times" justamente porque exigiria um modelo de
usuário no servidor — reconhecido lá como "a opção mais pesada, deliberadamente adiada".

**Absorção proposta:** **assinar os pacotes de recurso do F9/F10** (persona, prompt, skill,
tool) com uma chave por autor. Ao instalar, o harness mostra *quem assinou* e se a assinatura
confere. Resultado: o time ganha autoria verificável e detecção de adulteração em recursos
compartilhados — que é 80% do valor de um "modelo de times" — **sem** construir contas,
login, sessões ou RBAC. O precedente no Buzz é o `git-sign-nostr`.

Isso é particularmente relevante porque um pacote de tool traz **código executável**. Hoje,
um `.pleiades-tool` que circula por e-mail não tem nenhuma prova de origem.

### 5.3 ACP como fronteira do motor — desacopla do Pi

**O que o Buzz faz:** `buzz-acp` fala ACP, e por isso roda Goose, Codex, Claude Code e
qualquer agente compatível, sem código específico por agente.

**A lacuna no PLEIADES:** o harness está soldado ao Pi. `packages/harness-adapter` foi
projetado exatamente como essa costura ("o renderer nunca aprende se os eventos vieram do Pi
ou do simulador"), mas o contrato dessa costura é privado do PLEIADES, e `piHarness.ts` fala
o RPC próprio do Pi.

**Absorção proposta:** adotar **ACP como o contrato do `PleiadesHarnessAdapter`**, com
`piHarness.ts` virando *um* backend ACP entre outros. O ganho é estratégico e imediato,
independente do Buzz: reduz o risco de depender de um único fornecedor de motor agêntico
(risco já sentido — ver a memória sobre o catálogo de modelos do Pi ser versionado no
pacote), e abre a porta para rodar Claude Code ou Goose *sob a governança do PLEIADES*.

E — não por acaso — é exatamente o pré-requisito técnico que tornaria a topologia 4.3 barata
no dia em que ela fizer sentido.

### 5.4 O que **não** trazer

- **Relay Nostr + PostgreSQL + Redis + S3.** Infraestrutura pesada para um produto cuja tese
  é rodar local e offline. O `pleiades-server` já ocupa o papel de canal governado.
- **Identidade Nostr para humanos.** Gestão de chave privada por usuário final ("se perder,
  não há recuperação") é uma UX hostil num público institucional. Chaves para *nó* e
  *autor de pacote* (5.1, 5.2) são um escopo muito mais defensável.
- **Voz/huddles, canvases, workflows YAML.** Fora da tese do produto.
- **O modelo "agente responde a menção em canal".** Incompatível com gates síncronos
  enquanto o Buzz não fechar os gates de aprovação de workflow.

---

## 6. Recomendação

**Não integrar agora.** A integração ou destrói a governança (4.1), ou inverte uma decisão de
produto registrada (4.2), ou exige uma segunda infraestrutura institucional (4.3) — e nos
três casos depende de um eixo de política que ainda não existe nos contratos (4.4).

**Absorver, em três passos independentes**, cada um entregando valor sozinho:

1. **Assinatura de pacotes de recurso** (5.2) — pré-requisito do contrato `DomainPack`, cujo
   manifesto já reserva o campo `signature`, e destrava o valor central de F10 sem o modelo de
   usuário que F10 adiou. Depende de F9 estar estável.
2. **Auditoria encadeada e assinada** (5.1) — mecanismo de Core, ligado por política de projeto
   onde a proveniência precisa ser inviolável. Não depende de nada.
3. **ACP como fronteira do motor** (5.3) — reduz dependência do Pi e é o pré-requisito de
   qualquer integração futura. Pode ser feito em paralelo.

**Reavaliar a alternativa 1c** apenas quando existir uma demanda declarada de trabalho em
grupo multi-agente *e* os gates de aprovação de workflow do Buzz tiverem saído de "em
andamento". Se e quando isso acontecer, os passos 1–3 já terão pago metade do caminho.

---

## 7. Questões em aberto

1. **Existe demanda real de trabalho em grupo?** Toda a análise acima muda se a resposta for
   sim e com prazo. F9/F10 foram desenhados supondo que não — vale reconfirmar.
2. **O eixo "egresso de registro" (4.4) merece entrar nos contratos desde já?** Ele é
   necessário para o Buzz, mas também para qualquer publicação futura de transcrição — e é
   mais barato modelar antes do que retrofitar.
3. **Onde mora a chave do nó?** A auditoria assinada (5.1) exige uma chave privada por
   instalação. O `~/.pleiades/settings.json` já é uma limitação de MVP reconhecida para
   segredos; a chave de auditoria talvez seja o argumento que finalmente justifica o cofre do
   SO.
4. **Vale acompanhar o Buzz como referência de longo prazo?** Sim — o repositório é
   Apache-2.0 e o problema que ele ataca (proveniência de trabalho feito por agentes) é o
   mesmo que o PLEIADES terá quando sair do uso individual.
