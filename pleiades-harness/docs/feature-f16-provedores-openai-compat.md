# F16 — Provedores OpenAI-compat configuráveis, com zona de confiança declarada

> **Nota posterior (2026-08-06) — a rota `openshift_ai` não existe mais.** Este documento é o
> registro de projeto da F16 e descreve as CINCO rotas que existiam quando ela foi escrita.
> Depois de implementada, a rota fixa `openshift_ai` foi removida: um endpoint do Red Hat
> OpenShift AI é alcançado como um provedor `openai_compat` com custódia declarada
> `institutional`, que é exatamente o caso de uso que motivou a F16. Onde o texto abaixo cita
> `openshift_ai`, leia "a segunda rota institucional fixa, hoje removida". O modo
> `openshift_ai_allowed` foi renomeado para `institutional_allowed`; `normalizeInferenceMode` e
> `normalizeInferencePath` (em `packages/contracts`) leem os nomes antigos de dado persistido.
> As tabelas de custódia (§4.2) não mudaram — a rota removida era `institutional`, e a zona
> `institutional` continua existindo.

**Status:** Fases 1–5 implementadas (2026-08-04) — feature completa em código e coberta por
350 testes. **Falta a verificação contra um servidor real de intranet (§13.4, §16.6)**, que
depende de um endpoint do usuário e é o que separa a feature de "pronta". Notas de
implementação por fase nos §12–§16.
**Data:** 2026-08-04
**Origem:** Necessidade de usar servidores de inferência com API compatível com OpenAI aos
quais o usuário tem acesso — desde uma máquina na rede segmentada até uma VPS em nuvem
**Numeração:** F14 está reservada ao visualizador de arquivos
(`feature-f13-applets-governados.md` §13)
**Requisitos relacionados:** RF-003 (dupla whitelist de modelos), RF-006 (caminhos de
inferência), RF-017 (política de inferência por projeto), RF-019 (auditoria)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`,
`feature-f8-prompt-injection.md`, `desktop-harness-requirements-v3b.md`

---

## 1. Motivação

O harness hoje alcança quatro destinos de inferência, cada um com um cliente próprio:
Ollama e LM Studio em loopback, o PLEIADES Server, o OpenShift AI e os provedores
autenticados do Pi. Todos são **descobertos**, não **configurados**: o usuário não pode
apontar o harness para um servidor de inferência arbitrário que ele mesmo administre.

Isso deixa de fora um cenário concreto e cada vez mais comum: servidores rodando vLLM,
llama.cpp, LM Studio ou similar em máquinas às quais o usuário tem acesso — um PC na rede
segmentada do laboratório, um servidor da instituição fora do domínio físico do usuário,
ou uma VPS contratada em nuvem. Todos expõem a **mesma API compatível com OpenAI**
(`/v1/models`, `/v1/chat/completions`), e o harness já sabe falar esse protocolo.

O que falta não é protocolo. É **governança**: o harness precisa saber, para cada um
desses servidores, até onde o conteúdo do usuário está viajando.

## 2. A descoberta que orienta o desenho

O cliente OpenAI-compat já existe e é genérico: `packages/core/src/lmstudio.ts` implementa
`/v1/models`, `/v1/chat/completions` com SSE e `Authorization: Bearer`. Ele está amarrado
ao LM Studio por três decisões reversíveis (allowlist de loopback, só `node:http`, campos
singleton em `settings.ts`).

O problema real está noutro lugar. Até hoje, **cada rota de inferência tinha exatamente
uma custódia associada**:

| Rota (`InferencePath`) | Custódia implícita |
|---|---|
| `local_only` | a máquina do usuário |
| `pleiades_server` | institucional |
| `openshift_ai` | institucional |
| `pi_provider` | externa |

Por isso `SECRECY_ALLOWED_PATHS` (`packages/contracts/src/index.ts:1129`) pôde ser
indexada por rota: **mecanismo e custódia coincidiam por acidente**.

O provedor OpenAI-compat quebra essa coincidência pela primeira vez. Um mesmo mecanismo —
HTTP para `/v1/chat/completions` — pode ter três custódias diferentes, dependendo apenas de
**onde a máquina está e de quem a controla**. Não é um caso especial a acomodar: é a
evidência de que os dois eixos sempre foram distintos e estavam colapsados.

### 2.1 Por que a zona não pode ser inferida da rede

A tentativa óbvia — classificar por faixa de IP — falha nas duas direções:

- a **VPS que o usuário controla** tem IP público e pode estar em outro país;
- o **PC na rede segmentada** tem IP privado, mas não é a máquina do usuário.

A zona de confiança é uma **declaração de custódia** feita por quem conhece o arranjo
físico e administrativo. Rede não pode ser o mecanismo de aplicação — só de corroboração
(§6.2).

Há **uma exceção**, e ela é justamente a que importa: `machine` é verificável. Loopback não
sai do host, ponto. Por isso a zona `machine` continua sendo aplicada por rede, e é ela que
protege o perfil `local_strict`.

## 3. Decisões estruturantes

Fechadas com o usuário em 2026-08-04:

1. **Dois eixos.** `InferencePath` passa a significar só **mecanismo**; a custódia vira um
   enum novo, `TrustZone`. A governança de sigilo migra para o eixo de custódia.
2. **A zona é declarada pelo usuário**, não inferida — exceto `machine`, que exige loopback
   e é verificada.
3. **Três zonas apenas:** `machine`, `institutional`, `external`. A ideia de uma zona
   intermediária ("local estrito num PC meu na rede segmentada") foi **descartada
   deliberadamente**: uma máquina na rede segmentada é classificada como
   `institutional`. Ver §3.1.
4. **Nenhum `SecrecyProfile` novo**, e `local_strict` mantém o significado literal atual.
5. **Um único valor novo em `InferencePath`** (`openai_compat`), para os provedores
   remotos. Provedores em loopback permanecem em `local_only` (§5.3).
6. **A migração é preservadora de comportamento por construção** (§4.2).

### 3.1 Sobre a zona intermediária descartada

A primeira versão do desenho previa uma zona `local_perimeter` e um `SecrecyProfile`
`local_perimeter`, para o caso "PC meu, na minha rede segmentada, mas não esta máquina".

Foi descartada a pedido do usuário, por simplicidade — e o resultado é melhor do que uma
simplificação neutra. A alternativa que se cogitou (alargar `local_strict` para aceitar
endpoints declarados locais) teria feito todo projeto e toda persona **já classificados**
como `local_strict` passarem a poder enviar conteúdo pela rede, sem reconfirmação. Numa
ferramenta cujo produto é governança, esse alargamento retroativo silencioso é
inaceitável. Ao mandar a máquina da rede segmentada para `institutional`, o perfil
`local_strict` fica **intocado**: continua significando "o conteúdo nunca sai desta
máquina".

O custo é honesto e deve estar visível na UI: um PC na rede segmentada do usuário e um
servidor institucional em outro prédio recebem a mesma classificação, embora o primeiro
seja materialmente mais protegido. Se essa distinção passar a doer na prática, a zona
intermediária volta como adição não-quebrante (novo valor de `TrustZone` + novo
`SecrecyProfile`, ambos com `Record<>` exaustivo apontando os pontos a ajustar).

## 4. O modelo de dois eixos

### 4.1 Contratos

```ts
// eixo 1 — MECANISMO: como o tráfego trafega. Ganha UM valor.
export const InferencePath = z.enum([
  'local_only',      // Pi → Ollama/loopback OpenAI-compat. Streams. Offline.
  'pleiades_server', // App → PLEIADES Server → nó. Governado.
  'openshift_ai',    // App → Red Hat OpenShift AI.
  'pi_provider',     // Pi → provedor externo via /login.
  'openai_compat',   // NOVO — App → servidor OpenAI-compat remoto configurado pelo usuário.
]);

// eixo 2 — CUSTÓDIA: até onde o conteúdo viaja, em termos de controle.
export const TrustZone = z.enum([
  'machine',       // não sai desta máquina (loopback — VERIFICADO, não declarado)
  'institutional', // sob controle institucional, fora do domínio físico do usuário
  'external',      // sem controle institucional algum
]);
```

As rotas existentes têm zona constante; só `openai_compat` tem zona declarada por provedor:

```ts
export function zoneOf(endpoint: ModelEndpoint): TrustZone {
  switch (endpoint.inference_path) {
    case 'local_only':      return 'machine';
    case 'pleiades_server': return 'institutional';
    case 'openshift_ai':    return 'institutional';
    case 'pi_provider':     return 'external';
    case 'openai_compat':   return endpoint.trust_zone; // declarada na configuração
  }
}
```

`ModelEndpoint` ganha `trust_zone: TrustZone` (derivável para as rotas fixas, obrigatório
para `openai_compat`) e `provider_id: string | null` (qual provedor configurado o serviu).

### 4.2 A tabela de governança

`SECRECY_ALLOWED_PATHS` é substituída por `SECRECY_ALLOWED_ZONES`:

```ts
export const SECRECY_ALLOWED_ZONES: Record<SecrecyProfile, readonly TrustZone[]> = {
  local_strict:             ['machine'],
  institutional_internal:   ['machine', 'institutional'],
  pi_subscriptions_allowed: ['machine', 'institutional', 'external'],
  mixed_controlled:         ['machine', 'institutional', 'external'],
};
```

A checagem vira `SECRECY_ALLOWED_ZONES[perfil].includes(zoneOf(endpoint))`.

**Esta tabela é isomórfica à atual** para as quatro rotas que já existem:

| Perfil | Zonas | Rotas resultantes | Igual a `SECRECY_ALLOWED_PATHS` hoje? |
|---|---|---|---|
| `local_strict` | `machine` | `local_only` | ✓ idêntico |
| `institutional_internal` | `machine`, `institutional` | `local_only`, `pleiades_server`, `openshift_ai` | ✓ idêntico |
| `pi_subscriptions_allowed` | todas | as quatro | ✓ idêntico |
| `mixed_controlled` | todas | as quatro | ✓ idêntico |

Ou seja: o refactor **preserva comportamento por construção**, e a única expressividade
nova é a zona declarada do provedor OpenAI-compat. Isso é testável diretamente (§9).

### 4.3 Por que este desenho é mais barato que a alternativa

A proposta anterior (um valor de `InferencePath` por nível de sigilo) exigiria tocar os
**63 pontos de ramificação por `inference_path` espalhados por 25 arquivos** — e apenas 2
deles são `Record<InferencePath, …>` exaustivos (`renderer/util.ts:67` e `:74`); o resto
são cadeias de `if` que o TypeScript **não** acusa, com risco de fall-through silencioso.

Com dois eixos, esses 63 pontos perguntam coisas de **mecanismo** ("faz streaming?", "é o
Pi?", "vai pelo servidor?") — e para as rotas existentes nada disso muda. Só o dispatch
precisa do caso novo, e ali entra um guard exaustivo (§5.3).

Do lado da custódia, `SecrecyProfile` tem **4 `Record<>` exaustivos**
(`renderer/util.ts:94`, `components/AssistantsPanel.tsx:35`, `components/common.tsx:79`,
`contracts/index.ts:1129`), então qualquer mudança futura nesse eixo é apontada pelo
compilador.

### 4.4 O desmembramento futuro de `pi_subscriptions_allowed`

O usuário observou que `pi_subscriptions_allowed` hoje empacota duas coisas — assinaturas
do Pi (ChatGPT Codex etc.) e APIs em nuvem pública — e que a nomenclatura pode precisar de
desmembramento no futuro.

O eixo de custódia resolve isso **sem perfil novo**. Ambas são custódia `external`; o que
as distingue é **mecanismo**, e mecanismo já tem casa: `InferencePolicy.allowed_providers`
(`contracts/index.ts:58`) existe e está sem uso efetivo. Quando o desmembramento for
necessário, a política passa a ser "zona `external` permitida; mecanismo `pi_provider` sim,
`openai_compat` não" — sem migração de dado persistido.

Renomear o valor `pi_subscriptions_allowed` é migração de dado e fica para quando o
desmembramento acontecer de fato.

## 5. Modelo de configuração

### 5.1 A lista de provedores

Os campos singleton `lmStudioUrl` / `lmStudioApiKey` (`project-store/src/settings.ts:21`)
são substituídos por uma lista:

```ts
export interface OpenAiProvider {
  id: string;                    // estável, gerado; usado no namespace do model_id
  label: string;                 // nome de exibição escolhido pelo usuário
  baseUrl: string;               // IP/host e porta embutidos aqui (ex.: https://10.32.0.60:8000)
  trustZone: TrustZone;          // declarada; 'machine' só é aceita em loopback
  apiKeyRef: string | null;      // ponteiro para o safeStorage — NUNCA o valor
  enabled: boolean;              // desligar sem apagar a configuração
  runtime: ModelRuntime;         // 'vllm' | 'llama_cpp' | 'lm_studio' | ...
  tlsFingerprint: string | null; // pinagem de certificado interno (§6.3)
  declaredAt: string;            // atestação: quando a zona foi declarada
  declaredZoneHistory: { zone: TrustZone; at: string }[]; // trilha de auditoria (§6.4)
}
```

`ModelRuntime` já contém `vllm` e `llama_cpp` (`contracts/index.ts:78`) — esse enum não
muda.

### 5.2 Migração do LM Studio existente

No primeiro boot após a atualização, se `settings.json` tiver `lmStudioUrl`, cria-se
automaticamente uma entrada:

```
{ id: 'lmstudio-migrado', label: 'LM Studio (local)', baseUrl: <lmStudioUrl>,
  trustZone: 'machine', runtime: 'lm_studio', enabled: true, ... }
```

com a chave migrada para o `safeStorage`. Os campos antigos são removidos do JSON. Como a
URL herdada é loopback, a zona `machine` é válida e verificada — o comportamento observável
não muda.

### 5.3 Loopback continua em `local_only`

Provedores com URL de loopback permanecem na rota `local_only`; só os remotos usam
`openai_compat`. É exatamente o que o código já faz hoje — `realBackend.ts:761` casa
`inference_path === 'local_only'` **com** `runtime === 'lm_studio'` —, então o LM Studio
migra para a lista de provedores sem tocar em dispatch nem em sessões persistidas.

É uma impureza reconhecida: o mesmo cliente HTTP aparece em duas rotas. Aceita-se porque,
com governança lendo **zona**, a rota é apenas chave de despacho — e essa é a divisão que o
código já pratica. O dispatch de `realBackend.ts:829` ganha um `default:` com
`assertNever` para que o caso novo não caia em silêncio.

### 5.4 `model_id` com namespace

`realBackend.ts:361` faz `models.find(m => m.model_id === session.model)` assumindo
unicidade global. Com N provedores, dois servidores servindo `llama-3.1-8b` quebram o
roteamento — o modelo escolhido pode ser resolvido para o servidor errado, **inclusive
para um de zona mais permissiva**. É uma falha de governança, não só de UX.

O `model_id` passa a ser `<provider_id>::<model_id_remoto>`; `display_name` continua legível
(`llama-3.1-8b · Servidor Lab`). Sessões persistidas com IDs antigos resolvem por
compatibilidade para o provedor migrado.

## 6. Segurança

### 6.1 O que esta feature muda no modelo de ameaças

A garantia "o conteúdo nunca sai da máquina" deixa de valer para os endpoints remotos — e
isso é o ponto da feature, não um defeito. O que não pode acontecer é essa mudança ser
**silenciosa** ou **retroativa**. Daí as invariantes abaixo.

### 6.2 Invariantes (não negociáveis)

1. **`machine` exige loopback.** URL fora do loopback recusa a zona `machine` na
   configuração — não na hora da chamada. É o que preserva `local_strict`.
2. **Zona nunca é inferida para `institutional`/`external`** — só declarada. Rede é
   corroboração (§6.5).
3. **Rebaixar zona não retroage.** Mudar um provedor de `external` para `institutional` é
   evento governado e **não** reclassifica sessões já existentes.
4. **Nenhuma chave em texto claro no disco** a partir desta feature (§6.6).
5. **Sem `rejectUnauthorized: false` global** em nenhuma circunstância (§6.3).
6. **Provedor desabilitado ou fora do ar não contribui modelos** — nunca aparece como
   opção selecionável (§7).

### 6.3 TLS com certificado interno

Servidor de intranet costuma ter certificado self-signed. A solução **não** é desligar a
verificação: é **pinagem por fingerprint**, com confirmação explícita do usuário no momento
da configuração (mostrando o fingerprint SHA-256 para conferência fora de banda).

Se o fingerprint mudar depois, o provedor é **suspenso automaticamente** até reconfirmação.
É o sinal mais barato disponível de que a máquina do outro lado deixou de ser a que o
usuário declarou.

Requer `node:https` além do `node:http` atual. O bypass de proxy de ambiente
(`lmstudio.ts` §6.2 do código) deve ser mantido para destinos de intranet.

### 6.4 A declaração como atestação auditável

Toda declaração de zona é registrada: quem declarou, quando, para que URL, com que
fingerprint. `declaredZoneHistory` guarda a trilha. Isso é o que torna a zona defensável
numa auditoria — a alternativa (um campo mutável sem histórico) permitiria reescrever a
posteriori a classificação de sigilo sob a qual um conteúdo foi enviado.

### 6.5 Corroboração de rede (avisa, não bloqueia)

Ao lado da declaração, a UI mostra o que o endereço **de fato** é:

- `10.32.0.60` → "IP privado (RFC1918)"
- `203.0.113.9` → "IP público" + geolocalização aproximada, quando disponível offline

E **avisa** na divergência ("você declarou `institutional`, mas este é um IP público") sem
bloquear — a VPS institucional é o caso legítimo. O objetivo é tornar um erro de digitação
ou de julgamento **visível**, não presumir má-fé.

### 6.6 Segredos

Hoje os tokens ficam em claro em `~/.pleiades/settings.json` (limitação de MVP documentada
em `settings.ts`). Com N provedores isso escala mal, e esta feature é o gatilho natural para
migrar para o **`safeStorage` do Electron**. `apiKeyRef` guarda o ponteiro; o valor nunca
transita pelo renderer nem aparece em `AppSettings` (que expõe apenas
`providerKeysConfigured: Record<string, boolean>`, padrão já usado hoje).

### 6.7 Interação com F8 (prompt injection)

Sem mudança de regra. A checagem de conteúdo não confiável independe do destino da
inferência. Vale notar que um servidor OpenAI-compat sob controle de terceiros é uma
superfície de resposta não confiável como qualquer outra — o que já está coberto.

### 6.8 Execução com projeto: a ponte local (2026-08-06)

Sessão de projeto sempre roda pelo Pi (o projeto é a fronteira do harness), e o Pi não
conhece os provedores desta feature. Até esta data, `modelForPi` devolvia `null` para
`provider === 'openai_compatible'` e `piArgs` omitia `--model`: **o turno saía no modelo
padrão do Pi, sem aviso**. Em conversa avulsa havia degradação honesta (chat direto, sem
ferramentas); com projeto, não havia — e uma rotina F6, que é sempre de projeto, processaria
a pasta inteira no modelo errado.

A correção não podia ser registrar o provedor direto no `models.json` do Pi: a chave de API
sairia do cofre para um arquivo em texto puro e o Pi não valida o certificado fixado (§6.3),
matando as duas garantias desta feature. Em vez disso, generalizamos a **ponte local** que já
existia para o PLEIADES Server:

```
Pi → http://127.0.0.1:<porta>/oc/<providerId>/v1/chat/completions → OpenAiCompatClient → servidor
```

- O Pi recebe um provedor `pleiades-oc-<id>` apontando para loopback, com chave **fictícia**;
  a chave real nunca entra no `models.json`.
- Quem chama o servidor é `OpenAiCompatClient.chatCompletionRaw` — com o pino de certificado
  e o segredo do cofre. Encaminhamento **cru**: `tools`/`tool_calls` atravessam intactos
  (o `chatStream` os descartaria).
- Provedor não utilizável (removido, desabilitado, suspenso por certificado trocado) faz a
  ponte responder 503: o turno falha em vez de escorregar por um caminho não autorizado.

Quando o Pi pede streaming, a resposta é reconstruída como SSE a partir de uma completion
não-streaming. A reconstrução preserva texto, `reasoning_content`, `tool_calls` e
`finish_reason`; assim, o loop agêntico continua e executa a ferramenta indicada pelo modelo.
Vale igualmente para as duas rotas de ponte.

## 7. Disponibilidade: "só aparece se estiver ativo"

O comportamento pedido **já é o padrão do código**: `realBackend.ts:350` faz
`listModels().catch(() => [])`, e um provedor fora do ar simplesmente não contribui modelos.
Generaliza-se para N provedores:

- inventário = união dos `listModels()` de todos os provedores `enabled`, cada um com
  timeout curto e falha isolada (um provedor lento não trava a lista);
- probe de saúde (`GET /v1/models`) com TTL curto, revalidado no `refreshModels()`;
- provedor `enabled` mas inacessível aparece no painel de status como `degraded` com o
  motivo, **sem** contribuir modelos selecionáveis — mesmo padrão do LM Studio hoje
  (`realBackend.ts:1438`: `active | degraded | unconfigured`).

`SystemStatus` (`contracts/index.ts:876`) ganha um array de status por provedor; o campo
`lm_studio` existente é mantido durante a transição e depois absorvido.

## 8. UI

### 8.1 Configurações → Provedores de modelos

Lista de cards, um por provedor, com: rótulo, URL, **selo de zona** (matiz distinto por
zona), estado (`ativo` / `degradado` / `desabilitado`), contagem de modelos e botão
"Testar" (reaproveitando o padrão de `testLmStudioConnection`).

O formulário de adição pede rótulo, URL (host/IP e porta), zona, token opcional e runtime.
A escolha de zona é o momento pedagógico da feature: cada opção explica **o que ela
significa em termos de custódia**, não em termos de rede.

- **`machine`** — "Só esta máquina. O conteúdo não trafega em rede." (só habilitada para
  URLs de loopback)
- **`institutional`** — "Máquina sob controle institucional, fora do seu domínio físico. O
  conteúdo trafega na rede e repousa numa máquina que não é a sua."
- **`external`** — "Sem controle institucional. Pode estar em outro país, sob outra
  jurisdição."

### 8.2 Seletor de modelos e conversa

O `ModelSelector` agrupa por provedor e exibe o selo de zona junto ao modelo. Os rótulos de
rota em `util.ts:67` ganham a entrada `openai_compat`, e `PATH_IMPLICATION` descreve a
implicação **pela zona**, não pela rota.

Modelos cuja zona é barrada pelo perfil de sigilo efetivo (persona ∩ projeto ∩ central)
aparecem desabilitados com o motivo — comportamento atual, agora avaliado sobre zona.

### 8.3 `MODE_BY_PROVIDER` deixa de ser suficiente

`util.ts:85` mapeia `Record<ModelProvider, InferenceMode>`. Para `openai_compat` o modo
depende da **zona**, não do provedor, então vira uma função `modeFor(endpoint)`.

Isso expõe que `InferenceMode` é hoje um quase-duplicado do eixo de custódia. Consolidar os
dois é tentador, mas é migração de dado persistido em sessões e projetos — fica registrado
como questão em aberto (§11), fora do escopo desta feature.

## 9. Plano de implementação

**Fase 1 — contratos e governança (sem UI).** `TrustZone`, `openai_compat`,
`SECRECY_ALLOWED_ZONES`, `zoneOf`, campos novos em `ModelEndpoint`. Teste de
**equivalência**: para os 4 perfis × 4 rotas existentes, o resultado de
`effectiveAllowedPaths` antes e depois do refactor é idêntico (§4.2). Esse teste é o que
autoriza o resto.

**Fase 2 — cliente e configuração.** Generalizar `lmstudio.ts` em `openai-compat.ts`
(allowlist parametrizada por zona, `node:https`, pinagem de fingerprint); lista de
provedores em `settings.ts`; migração do LM Studio; `safeStorage`; `model_id` com
namespace. Verificar com um servidor real da intranet do usuário.

**Fase 3 — inventário e status.** União com falha isolada, probe com TTL, `SystemStatus`
por provedor, guard exaustivo no dispatch.

**Fase 4 — UI.** Cards de provedor, formulário com o texto pedagógico de zona, corroboração
de rede, selos no `ModelSelector`, `modeFor(endpoint)`.

**Fase 5 — auditoria.** `declaredZoneHistory`, suspensão por mudança de fingerprint,
registro da atestação na trilha existente.

## 10. Critérios de aceite

1. Um projeto `local_strict` **não** consegue selecionar nenhum modelo de provedor remoto,
   qualquer que seja a zona declarada.
2. Declarar `machine` numa URL fora do loopback é recusado na configuração, com mensagem
   clara.
3. Um provedor desabilitado, fora do ar ou com fingerprint alterado não contribui nenhum
   modelo selecionável.
4. Dois provedores servindo um modelo de mesmo nome são roteados corretamente, cada um para
   o seu servidor.
5. Nenhum token aparece em texto claro em `~/.pleiades/settings.json` nem em qualquer
   payload que chegue ao renderer.
6. O teste de equivalência da Fase 1 passa.
7. Uma instalação existente com LM Studio configurado continua funcionando após a
   atualização, sem intervenção do usuário.

## 11. Questões em aberto

1. **Consolidar `InferenceMode` com `TrustZone`?** São quase-duplicados (§8.3). Consolidar
   exige migrar sessões e projetos persistidos. Adiado.
2. **Renomear `pi_subscriptions_allowed`?** O nome já não descreve o valor (§4.4). Adiado
   até o desmembramento efetivo.
3. **A zona intermediária volta?** Só se a indistinção entre "PC na minha rede segmentada" e
   "servidor institucional noutro prédio" doer na prática (§3.1). É adição não-quebrante.
4. **Streaming pelas rotas institucionais.** `openai_compat` faz streaming nativo via SSE,
   enquanto `pleiades_server` e `openshift_ai` não têm streaming no MVP. Isso cria a
   assimetria de um destino institucional com streaming e outros dois sem — verificar se
   confunde o usuário na UI.
5. **Descoberta assistida.** Vale oferecer varredura de portas conhecidas
   (`:1234`, `:8000`, `:11434`) numa faixa de rede informada? Útil, mas é comportamento de
   varredura de rede a partir do app — precisa de decisão explícita antes de existir.

---

## 12. Notas de implementação — Fase 1 (2026-08-04)

### 12.1 O que foi feito

- `TrustZone`, `openai_compat` em `InferencePath`, `SECRECY_ALLOWED_ZONES`, `zoneOfPath`,
  `zoneOf`, `effectiveAllowedZones`, `isEndpointAllowed` — `packages/contracts/src/index.ts`.
- `ModelEndpoint` ganhou `trust_zone?` e `provider_id?`.
- `packages/contracts/src/secrecy-zones.test.ts` — 15 testes, incluindo a equivalência
  com a tabela pré-F16 reproduzida literalmente no arquivo.
- Gates migrados para decisão por endpoint: `ModelSelector.tsx`, `Conversation.tsx`,
  `AssistantsPanel.tsx`.
- `ZONE_LABEL` / `ZONE_IMPLICATION` em `renderer/util.ts` (o texto pedagógico do §8.1).

### 12.2 Decisões tomadas durante a implementação

1. **`provider_id` é `.optional()`, não `.nullable().default(null)`.** A convenção do schema
   é a segunda forma, que torna o campo obrigatório no tipo de saída e exigiria tocar os 8
   construtores de endpoint. Como o campo só existe para `openai_compat` — igual a
   `trust_zone` —, optional mantém o diff no escopo da feature.

2. **`ModelSelector.pick` passou a usar `m.inference_path` em vez de
   `inferencePathForProvider(m.provider)`.** Derivar rota do provedor deixa de funcionar
   quando `provider: 'local'` cobre tanto Ollama quanto OpenAI-compat em loopback — e o
   endpoint já carrega a rota correta.

3. **`Conversation.choose` deixou de aceitar o modelo corrente pela rota da sessão.** Agora
   resolve o endpoint (`models.find`) e checa a custódia dele; se o modelo sumiu do
   inventário, não há como atestar custódia e troca-se por um permitido (fail-closed).

4. **Os dois pontos do store seguem em `effectiveAllowedPaths`** (`json-store.ts:313`,
   `project-store/index.ts:276`). Eles não alcançam o inventário, então não resolvem a zona
   declarada de um provedor. Como `effectiveAllowedPaths` nunca devolve `openai_compat`, o
   efeito é fail-closed: persona apontando para provedor configurado cai para o local até a
   Fase 2 injetar o resolvedor de zona. **Pendência explícita da Fase 2.**

5. **`PATH_TRAITS` (`packages/core/src/index.ts:26`) ganhou a entrada obrigatória**, mas o
   campo `external` dele é indicativo — a custódia real vem de `zoneOf`. É código morto
   (exportado, nunca consumido); não vale investir.

### 12.3 Verificação

- `npx tsc -p apps/desktop/tsconfig.json --noEmit` limpo (o `include` cobre
  `../../packages/*/src`, então typecheca o monorepo inteiro).
- `npm test`: 23 arquivos, 280 testes, tudo passando.
- Preview web: sob o projeto `local_strict` "Operação Marola", os 6 modelos Ollama seguem
  selecionáveis e os de servidor/OpenShift/Pi aparecem bloqueados com o motivo correto; o
  bloqueio por política central de conteúdo continua distinto do de sigilo.

### 12.4 Achado fora do escopo

`npm run typecheck` na raiz está quebrado (`tsc -b` procura um `tsconfig.json` que nunca
existiu no git; só há `tsconfig.base.json`). Pré-existente, não é da F16.

---

## 13. Notas de implementação — Fase 2 (2026-08-04)

### 13.1 O que foi feito

- **`packages/core/src/openai-compat.ts`** — cliente genérico. `lmstudio.ts` segue intocado
  até a Fase 3 desligá-lo, para que a migração possa ser revertida sem perda.
- **`packages/project-store/src/settings.ts`** — `OpenAiProviderConfig[]`,
  `migrateLmStudioProvider`, `upsertProvider` (com trilha de zona), `saveProviders`,
  `removeProvider`, `newProviderId`, `deleteSettingsKeys`.
- **`apps/desktop/src/main/providerSecrets.ts`** — cofre com `safeStorage`.
- **`modeForZone`** nos contratos e **`modeForEndpoint`** em `renderer/util.ts` (§8.3);
  `ModelSelector` e `Conversation` passaram a usá-lo.
- **`openai_compatible`** em `ModelProvider`, com grupo próprio no `ModelSelector`.
- Testes: `openai-compat.test.ts` (20) e `provider-registry.test.ts` (16).

### 13.2 Dois bugs encontrados pelos testes

**1. Loopback IPv6 era classificado como remoto.** `URL.hostname` devolve IPv6 entre
colchetes (`[::1]`), então a comparação com a lista de loopback falhava. Efeito: um servidor
em `http://[::1]:1234` seria tratado como remoto e o usuário **não conseguiria declarar a
zona `machine`** para ele. Corrigido com `hostOf()`, que tira os colchetes.

**2. O timeout de requisição não funcionava em destino inalcançável — o mais sério.**
`req.setTimeout()` arma o ocioso do *socket*, que só passa a valer depois que a conexão TCP
se estabelece. Num destino que não responde ao connect (servidor de intranet desligado,
porta barrada por firewall, IP inexistente) a requisição fica pendurada até o timeout do
sistema operacional — cerca de **75 s no macOS** —, ignorando o prazo configurado.

Isso atinge o §7 em cheio: um provedor fora do ar travaria o inventário dos demais, e o
"só aparece se estiver ativo" viraria "o app congela até o SO desistir". E o cenário não é
exótico: é o modo de falha normal de um servidor de intranet.

Corrigido com `armDeadline()`, um `setTimeout` independente que destrói a requisição e é
cancelado quando a resposta chega. Em `chatStream` o prazo vale só até a resposta **começar**
— gerar tokens pode legitimamente levar minutos, conectar não.

O mesmo bug existe em `server.ts` (linhas 85 e 192), onde é um risco vivo, porque o PLEIADES
Server é remoto. Em `ollama.ts` e `lmstudio.ts` ele existe mas fica mascarado, já que
loopback recusa a conexão na hora. **Fora do escopo da F16** — registrado à parte.

### 13.3 Decisões tomadas durante a implementação

1. **Pinagem por CA própria, não por inspeção pós-handshake.** O certificado fixado entra
   como `ca: [pem]` com `rejectUnauthorized: true`, e `checkServerIdentity` compara o
   fingerprint. Assim a conexão morre **durante o handshake**, antes de qualquer byte de
   conteúdo do usuário ser escrito. A alternativa (`rejectUnauthorized: false` + conferir o
   certificado depois) deixaria uma janela em que dados já foram enviados. Por isso o
   registro guarda o **PEM**, não só o fingerprint — o fingerprint sozinho não serve de CA.

2. **`probeCertificate` só faz handshake TLS, nunca requisição HTTP.** É o único ponto com
   `rejectUnauthorized: false`, e é seguro porque nenhum token e nenhum conteúdo trafegam:
   serve exclusivamente para mostrar o fingerprint ao usuário confirmar fora de banda.

3. **`apiKeyRef` foi descartado.** O spec (§5.1) previa um ponteiro no registro; na prática o
   próprio `id` do provedor indexa o cofre. Um campo a menos e um caminho a menos para o
   registro e o cofre saírem de sincronia.

4. **`MODE_BY_PROVIDER` ganhou `openai_compatible: 'local_only'`** como piso conservador,
   mas quem decide é `modeForEndpoint`, que lê a zona. Manter a entrada evita que o mapa
   deixe de ser exaustivo — é ele que faz o compilador apontar mudanças futuras.

5. **`dataDir()` passou a honrar `PLEIADES_DATA_DIR`** (`json-store.ts`). Sem isso, testar a
   migração escreveria no `~/.pleiades` real do usuário. Segue a mesma convenção de env que
   `loadSettings` já usava.

6. **`lmstudio.ts` continua vivo e em uso.** A Fase 2 não desliga nada; quem passa a usar o
   cliente novo é a Fase 3, ao unificar o inventário. Isso mantém a migração reversível.

### 13.4 Verificação — e o que ainda falta

Feito: typecheck limpo; `npm test` com 25 arquivos e 316 testes passando; caminho HTTP
exercitado contra um servidor real em loopback (não mock), cobrindo SSE, header `Bearer`,
fallback de `/api/v0/models` para `/v1/models` e o namespace de ids.

**Falta a verificação de ponta contra um servidor real de intranet** — precisa de um
endpoint do usuário. O que só ela cobre:

- TLS com certificado interno: `probeCertificate`, fixação e recusa em caso de troca;
- comportamento real de `/v1/models` e `/v1/chat/completions` de um vLLM/llama.cpp (os
  testes usam um servidor que imita o protocolo);
- latência e timeouts sob a rede real.

---

## 14. Notas de implementação — Fase 3 (2026-08-04)

### 14.1 O que foi feito

- **`apps/desktop/src/main/providerRegistry.ts`** — junta configuração, cofre e cliente; é a
  fonte única do inventário e do estado dos provedores. Inclui suspensão/reativação (§6.3).
- **`realBackend.ts`** — `lmstudio` deu lugar ao registro: inventário unificado com falha
  isolada, `clientForModel` por dono do modelo, rota `openai_compat` no ramo de streaming,
  `providers` no `SystemStatus`, e `saveLmStudioConfig`/`testLmStudioConnection` reescritos
  sobre o registro (a UI atual segue funcionando sem alteração).
- **`ProviderStatus`** nos contratos; `SystemStatus.providers`. O campo `lm_studio` virou
  derivado do provedor migrado e está marcado como `@deprecated`.
- **Guard exaustivo** em `destinationLabel` + `assertNever`: uma rota nova no enum agora
  quebra a compilação em vez de cair em silêncio num texto genérico.
- **`vitest.config.ts`** ganhou os aliases de subcaminho que faltavam, espelhando o
  `apps/desktop/tsconfig.json` — sem eles nenhum teste do main resolvia os pacotes.
- Testes: `providerRegistry.test.ts` (14).

### 14.2 Um bug encontrado pelo teste de tempo

O teste "provedor pendurado não atrasa o inventário" falhou com **12 s** para um teto de 6 s.
Causa: `listModels` tenta `/api/v0/models` e cai para `/v1/models`, e cada requisição
recebia o prazo cheio — um servidor que aceita a conexão e nunca responde custava **o dobro
do teto**. Corrigido tratando `timeoutMs` como orçamento **total do provedor**, com o
restante recalculado antes da segunda tentativa.

Vale registrar o padrão: prazo por requisição não é prazo por operação quando há cadeia de
fallback.

### 14.3 Verificação

- `npm test`: 26 arquivos, 330 testes. Typecheck limpo.
- Falha isolada exercitada contra **servidores reais**: um saudável e um "buraco negro" que
  aceita a conexão e nunca responde — o inventário devolve os modelos do saudável dentro do
  orçamento.
- Preview web sem regressão (governança de sigilo com o mesmo resultado da Fase 1).
- Fiação do main verificada de ponta a ponta com o `electron` mockado: `createRealBackend()`
  sobe, a migração roda (o `settings.json` ganha `openAiProviders` e perde `lmStudioUrl`),
  `listModels()` e `getSystemStatus()` respondem, e o provedor migrado aparece com
  `trust_zone: machine`, `is_loopback: true`, `zone_valid: true`.

### 14.4 Efeito colateral desse smoke test — e por que ele não ficou no repositório

Rodar `createRealBackend()` fora do app chama `ensureToolsExtension()` e afins, que escrevem
em `piConfigDir()` — e esse caminho usa `homedir()` direto, **sem** honrar
`PLEIADES_DATA_DIR`. Na prática o teste regravou `~/.pleiades/pi-home/agent/models.json` do
usuário (conteúdo legítimo, regerado a partir do Ollama da máquina; é arquivo derivado que o
app reescreve a cada início). `auth.json`, `tool-registries` e `tool-approvals` não foram
tocados.

O teste foi **removido** por isso. Para ele voltar em definitivo, `piConfigDir()` precisa
honrar um override, como `dataDir()` passou a fazer. Fica registrado como pendência.

---

## 15. Notas de implementação — Fase 4 (2026-08-04)

### 15.1 O que foi feito

- **`ProvidersSection.tsx`** — lista de cards + formulário. A escolha de zona explica cada
  opção em termos de **custódia**, não de rede, e a corroboração aparece ao lado.
- **Contratos** — `OpenAiProviderView` (config sem segredo), `OpenAiProviderInput`,
  `CertificateInfo`, `describeHost` e `zoneCorroborationWarning`. Seis métodos novos no
  `PleiadesClient`; nenhum token cruza o IPC.
- **`realBackend` + mock** — CRUD completo; o mock ganhou dois provedores de exemplo
  deliberadamente contrastantes (loopback `machine` e remoto `institutional`) para o preview
  exercitar a UI de zona.
- **`ModelSelector`** — grupo próprio para servidores configurados e **selo de custódia** nos
  modelos que vêm deles (nas rotas fixas o selo seria redundante com o rótulo da rota).
- **CSS** — `.zone-machine/-institutional/-external` reaproveitam as matizes já estabelecidas
  (verde "não sai daqui", azul "interno", terracota "fora"), e como `.pill` lê `--path`, o
  componente de pílula funciona sem alteração.

### 15.2 O caminho do LM Studio foi absorvido, não duplicado

O spec (§8.3) previa que o campo `lm_studio` do `SystemStatus` fosse absorvido por
`providers` nesta fase. Feito, e junto com ele saiu todo o caminho singleton, que teria
ficado morto e confuso:

- `LmStudioConfigForm` (UI), `saveLmStudioConfig`/`testLmStudioConnection` (cliente, IPC,
  `realBackend`, mock), `AppSettings.lmStudioUrl`/`lmStudioTokenConfigured` e
  `SystemStatus.lm_studio`;
- a linha fixa "LM Studio" do painel lateral e do estado do nodo virou **uma linha por
  provedor configurado**; o item de detecção do onboarding virou o agregado
  "Provedores configurados — N/M ativo(s)".

Sobrevivem só `HarnessSettings.lmStudioUrl`/`lmStudioApiKey`, marcados `@deprecated` e lidos
exclusivamente pela migração.

**Pendência:** `packages/core/src/lmstudio.ts` (241 linhas) ficou sem nenhuma referência —
`openai-compat.ts` o generaliza por completo. Não foi removido por ser arquivo pré-existente;
a remoção depende de decisão do usuário.

### 15.3 Verificação na UI (preview web)

O que foi exercitado no app rodando, não só em teste:

1. **Recusa dura de `machine` fora do loopback** — com `https://203.0.113.9:8000` a opção
   "Só esta máquina" aparece desabilitada, com o motivo; ao trocar para
   `http://127.0.0.1:8000` ela reabilita sozinha.
2. **Corroboração nos dois sentidos** — `institutional` + IP público avisa
   ("...mas este é um endereço público"); `external` + loopback avisa o inverso; nenhum dos
   dois bloqueia.
3. **Governança de ponta a ponta, o teste decisivo.** Os MESMOS dois modelos servidos pelo
   provedor "Laboratório · vLLM" (`openai_compat`, zona `institutional`):
   - no projeto **`local_strict`** → bloqueados, "bloqueado pelo perfil de sigilo do projeto";
   - no projeto **`institutional_internal`** → **selecionáveis**, com o selo
     "Institucional interno" — e, na mesma tela, os provedores externos do Pi aparecem
     bloqueados.

   Mecanismo idêntico, custódia diferente, decisão diferente. É a razão de existir do modelo
   de dois eixos, observada na interface.
4. Painel lateral e "Estado do nodo" listam um item por provedor, com estado e motivo.

### 15.4 Um defeito de estilo corrigido na verificação

Título e descrição de cada opção de zona apareciam colados numa linha só: `.zc-title` e
`.zc-desc` são `<span>` (inline) e o CSS pressupunha bloco. Só apareceu ao olhar a tela —
nenhum teste pegaria isso.

---

## 16. Notas de implementação — Fase 5 (2026-08-04)

### 16.1 O buraco que a Fase 5 fechou

Ao entrar na fase, `probeCertificate` e `inspectProviderCertificate` já existiam no
backend — **e nada os chamava**. Consequência: nenhum fingerprint era fixado na prática,
e por isso a invariante "certificado mudou → suspende" (§6.2, invariante 6) **nunca podia
disparar**. A pinagem estava implementada e inalcançável.

### 16.2 O que foi feito

- **Passo de certificado no formulário** (URL `https:`): "Verificar certificado" lê o que o
  servidor apresenta, exibe fingerprint/assunto/emissor/validade e fixa ao salvar. Salvar sem
  passar por este passo preserva o que já estava fixado.
- **Reativação deixou de ser um clique de "ignore".** Um provedor suspenso não volta direto:
  o app relê o certificado ATUAL, mostra lado a lado com o fingerprint que estava fixado, e
  avisa com enquadramento honesto — *"pode ser uma renovação legítima — ou outra máquina
  respondendo por este endereço"*. Só então o botão "Conferi — fixar este certificado e
  reativar" aparece. O fingerprint é o único campo que o usuário consegue conferir fora de
  banda; assunto e emissor são contexto, não prova.
- **Falha de certificado no meio do chat agora suspende na hora** (`reportModelFailure`).
  Antes, a troca só era detectada no próximo probe do inventário — e o turno seguinte ainda
  sairia por um servidor não confirmado.
- **Trilha de auditoria com evento próprio.** Os eventos deixaram de cair em
  `settings.update` junto com preferências de UI: agora são `provider.create`,
  `provider.update`, `provider.declare`, `provider.pin`, `provider.suspend`,
  `provider.resume`, `provider.remove`, `provider.migrate`.
- Testes: 10 novos em `providerRegistry.test.ts` (total 350 no projeto).

### 16.3 A decisão de severidade

**Ampliar a custódia** (`machine → institutional → external`) entra na trilha como
`warning`; rebaixar entra como `notice`. A assimetria é deliberada: ampliar é o movimento que
passa a expor conteúdo a um destino menos controlado, e é ele que alguém revisando a trilha
depois precisa encontrar rápido. Rebaixar é conservador por definição.

### 16.4 Verificação

- `npm test`: 26 arquivos, 350 testes. Typecheck limpo.
- Trilha coberta por teste: criação, ampliação (warning + "AMPLIADA"), rebaixamento, edição
  sem mudança de zona, fixação de certificado, suspensão/reativação e migração.
- Suspensão vinda do chat coberta por teste, **inclusive o negativo**: erro comum de rede
  (timeout) NÃO suspende — só troca de certificado suspende.
- No preview: o fluxo de reconfirmação mostra o certificado atual, o fingerprint fixado antes
  e o aviso de divergência, exigindo confirmação explícita. O mock ganhou um terceiro provedor
  em estado suspenso para que esse caminho fique exercitável no preview.

### 16.5 `lmstudio.ts` removido

Sem nenhuma referência desde a Fase 4 (`openai-compat.ts` o generaliza por completo), removido
com os aliases correspondentes em `tsconfig.json`, `electron.vite.config.ts` e
`vitest.config.ts`. Decisão do usuário em 2026-08-04.

### 16.6 O que a F16 ainda não tem

**A verificação contra um servidor real de intranet (§13.4) segue pendente** e é a única
coisa que separa a feature de "pronta". Especificamente não exercitados contra um servidor de
verdade: handshake TLS com certificado interno (o preview usa um certificado simulado), o
comportamento real de `/v1/models` e `/v1/chat/completions` de um vLLM, e a detecção de troca
de certificado ponta a ponta.
