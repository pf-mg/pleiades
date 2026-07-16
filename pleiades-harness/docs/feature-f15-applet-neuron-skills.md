# F15 — Applet "Neuron Skills" (newsletter The Neuron via Gmail, sobre F13 + F7)

**Status:** Fase 0 implementada em 2026-07-16 como exemplo vivo em
`docs/examples/applets/neuron_skills/` (pacote de duas faces: tool `neuron_sync` no modo
`.eml` + applet de navegação/tradução/exportação); fases 1+ (Gmail/OAuth) aguardam as
decisões dos §5–§6
**Data:** 2026-07-16
**Origem:** Porte do projeto `neuron-skills-browser` (Python/FastAPI + SQLite,
`C:\Users\arnaldo.agsj\Python\neuron-skills-browser`) para um pacote governado do harness
**Numeração:** F14 está reservada ao visualizador de arquivos (`feature-f13-applets-governados.md` §13)
**Requisitos relacionados:** RF-012 (ferramentas locais), RF-013 (gates), RF-016 (templates), RF-019 (auditoria)
**Documentos relacionados:** `feature-f13-applets-governados.md`, `feature-f7-ferramentas.md`,
`feature-f2-biblioteca-de-prompts.md`, `feature-f8-prompt-injection.md`,
`feature-f12-importacao-de-clis.md`, `feature-f3-conhecimento-local-okf.md`

---

## 1. O que o harness já suporta — e o que falta

O caso de uso: ler as mensagens do Gmail da newsletter **The Neuron**, extrair a seção
"AI Skill of the Day" (dicas de prompts), navegar o acervo, traduzir PT-BR e reaproveitar
os prompts na Biblioteca (F2).

Com a F13 (applets governados) e a F7 Fase 3 (gates de rede, config com secrets), a
plataforma **já prevê por desenho** quase tudo o que o caso pede — mas com uma divisão
de trabalho obrigatória, dada a invariante "applet sem rede, sem exceção" (F13 §3.3, §8.2.3):

> Se um fluxo exigir dado externo, ele entra via ferramenta F7/F12 com `network: true` e
> gate próprio — **o applet chama a ferramenta, não a rede**.

Ou seja, o Neuron Skills é o primeiro caso real do padrão **"um pacote, duas faces"**
(F13 §3.1):

| Peça | Face | Base existente | Estado |
|---|---|---|---|
| Sync Gmail (OAuth + REST + parser) | **tool** (`neuron_sync`), subprocess com `network: true` | F7 Fases 0–3 (gate de rede ✔, config/secrets ✔ — ex. vivo `send_email`) | implementado |
| UI lista/detalhe do acervo | **applet** (HTML na sala de vidro) | F13 Fases 0–3 ✔ (host, manifesto, galeria/launcher) | implementado |
| Disparo do sync pela UI | bridge `pleiades.tools.run('neuron_sync')` | F13 §7.4 ✔ (a própria face tool entra pela habilitação como unidade, §16.2) | implementado |
| Acervo persistido | arquivos do workspace (tool grava; applet lê) | `workspace_read/write` + gates ✔ | pronto |
| Tradução EN→PT-BR | bridge `pleiades.infer` (sempre rota local no MVP — F13 §17.1) | F13 §7.3 ✔ | implementado (basta ao caso) |
| Prompt → Biblioteca F2 | **lacuna**: o bridge v1 não tem API de templates | F2 import JSON existe | ver §6 e §10.1 |
| Autorização OAuth interativa | **lacuna**: fluxo loopback com navegador não se encaixa limpo numa tool headless | — | ver §5 e §10.2 |

**Conclusão** *(atualizada em 2026-07-16 após verificação do código)*: com as Fases 0–3
da F13 implementadas, **toda a infraestrutura de que este applet precisa já existe** —
host, galeria, `tools.run`, `infer` (rota local, suficiente para a tradução),
leitura/escrita gated de workspace. Esta feature é o primeiro pacote de duas faces de
verdade e depende apenas de duas decisões pontuais: onde vive o fluxo OAuth (§5) e como
um applet entrega um prompt à Biblioteca F2 (§6).

## 2. Motivação

- O `neuron-skills-browser` já provou o valor (indexar os "AI Skill of the Day" e
  reaproveitar os prompts), mas vive fora do harness: sem governança, sem auditoria,
  com tradutor externo e com importação manual para catálogo.
- Dentro do harness o ciclo fecha: **sincronizar (tool com gate de rede) → navegar
  (applet) → traduzir (rota local) → salvar na Biblioteca (F2) → usar na conversa** —
  com a checagem de prompt injection (F8) protegendo conteúdo vindo de e-mail.
- Para a plataforma, é o applet-piloto ideal da F13: exercita `tools.run`, `infer`,
  leitura de workspace e o padrão tool-com-rede — tudo num caso de baixo risco
  (conteúdo público de newsletter, escopo Gmail somente leitura).

## 3. Escopo

### Objetivos

1. **Pacote `neuron_skills`** (formato F13 §5): face tool `neuron_sync` + face applet
   de navegação, `permissions: { filesystem: workspace_write, network: true }`
   (rede é da face tool; o manifesto F13 rejeita `network: true` sem `execution`).
2. **Face tool `neuron_sync`** (subprocess Node/TS, sem dependência de Python):
   - config F7: `gmail_query` (default `from:theneuron@newsletter.theneurondaily.com`),
     `oauth_client_id`, `oauth_client_secret` (**secret** — cofre do main),
     `refresh_token` (**secret**, gravado após a autorização);
   - sync incremental com cursor `after:` persistido no acervo; parâmetro `full`;
   - Gmail REST puro (`messages.list`/`messages.get`), extração do maior corpo
     `text/html` (porte de `gmail_client.py#_extract_html`);
   - parser da seção (porte 1:1 de `neuron_skills/parser.py` para TS/cheerio):
     título, resumo, corpo texto, prompt (maior bloco `pre/code`), primeiro link;
     falha de parse → item registrado com título = assunto e `parse_status: failed`;
   - grava o acervo em arquivos do workspace (§4); saída JSON com contadores
     (listados/gravados/falhas/pulados).
3. **Modo fixtures `.eml`**: parâmetro `eml_dir` da tool importa e-mails exportados —
   uso e calibração do parser **sem OAuth e sem rede** (reaproveita
   `tests/fixtures/*.eml` do projeto Python nos testes vitest).
4. **Face applet** (HTML único + bridge):
   - lista (data + título + selos `novo`/`importado`/`falha`) e painel de leitura,
     busca por texto; leitura do acervo via `workspace.list/read`;
   - ações: **Sincronizar** (`tools.run('neuron_sync')` — o gate de rede da tool
     aparece no chrome do harness), **Copiar prompt**, **Traduzir PT-BR**
     (`infer`, resultado gravado de volta no acervo via `workspace.write` gated),
     **Salvar na Biblioteca** (§6), **Abrir no Gmail** (§10.3);
   - preferências (idioma de exibição, ordenação) em `pleiades.storage` (quota default).
5. **Tradução EN→PT-BR sob demanda** via `pleiades.infer`: prompt fixo do pacote,
   rota resolvida pela política do projeto (local por padrão; projeto `local_strict`
   nunca traduz por rota remota — invariante F13 §7.3). Gerada uma vez, persistida.
6. **Auditoria**: herdada de F7/F13 — sync (tool call com gate de rede), traduções
   (inferência com rota/modelo), escritas no acervo (diffs aprovados).

### Não objetivos

- Sync automático/agendado (o disparo é do usuário; se houver demanda, Rotinas F6 podem
  disparar a tool no futuro — fora do MVP).
- Envio ou modificação de e-mails (escopo OAuth `gmail.readonly`, e nada além).
- Renderizar o HTML do e-mail (só texto extraído — CSP do host já bloquearia recursos
  remotos, mas nem dentro do pacote o HTML bruto é exibido).
- Busca semântica; tradução em lote.
- Generalizar "conector de e-mail" (IMAP, outras newsletters) — só se surgir 2º caso.

## 4. Acervo no workspace (não no storage do applet)

O storage chave/valor do applet tem teto de 1 MB e é para preferências (F13 §7.5 é
explícito: "dado do usuário vive em arquivo do workspace"). O acervo vive num projeto
dedicado (ex.: "Newsletter The Neuron"), como arquivos visíveis e versionáveis:

```
neuron-skills/
├── index.json          # cursor de sync, parse_version, lista {id, data, título, status}
└── skills/
    └── 2026-07-10-debug-your-prompt.json   # um por e-mail: campos do SkillRecord
                                            # (EN + PT quando traduzido, HTML bruto para re-parse)
```

Vantagens: o acervo entra de graça no Git do projeto, nas menções `@`, na análise F4 e
— se convertido a markdown — no conhecimento F3. A tool grava com `workspace_write`
(gate de diff na primeira aprovação, escopo arquivo+applet+sessão conforme F13 §16.3).

## 5. Autorização Gmail (a lacuna real nº 1)

O OAuth desktop do Google exige navegador + redirect para loopback — não cabe limpo num
subprocess headless disparado por tool call. Alternativas para o detalhamento:

- **(a) Autorização dentro da própria tool (proposta):** a tool, ao rodar sem
  `refresh_token` configurado, executa o fluxo loopback ela mesma (abre o navegador
  padrão via URL impressa/`shell.openExternal` mediado, escuta `127.0.0.1:<porta
  aleatória>`, troca o código e **devolve o refresh token ao harness** pela saída
  estruturada, que o grava como secret da config). Prós: zero conceito novo. Contras:
  tool com `network: true` ganhando um passo interativo — o gate de rede já cobre o
  aviso, mas a UX do "navegador abriu do nada" precisa de mensagem clara no applet.
- **(b) Passo de configuração assistida no harness:** a UI de config da tool (F7) ganha
  um tipo de campo `oauth2_google` que o main resolve (navegador + loopback) antes de
  gravar o secret. Prós: UX limpa, reutilizável (Drive, Calendar…). Contras: feature de
  plataforma nova — só vale se houver 2º consumidor à vista.
- **(c) MVP manual:** o usuário roda o utilitário Python existente uma vez
  (`python -m neuron_skills`) e cola o `refresh_token` na config da tool. Prós: custo
  zero. Contras: degrau de setup alto; mantém dependência do projeto antigo.

Proposta: **(a)** no MVP, com (b) registrada como evolução de plataforma.
`credentials.json` (client OAuth) → campos de config normais; token → secret no cofre.

**Teste da Fase 1 com a implementação de referência:** o projeto Python
(`C:\Users\arnaldo.agsj\Python\neuron-skills-browser`) roda em produção contra o Gmail
real e já possui `credentials.json` (client OAuth desktop) e `token.json` autorizado com
escopo `gmail.readonly`. Isso permite validar o sync do harness de ponta a ponta **antes**
de implementar o fluxo interativo de autorização: copiar `client_id`/`client_secret` e o
`refresh_token` do `token.json` para a config da tool (secrets no cofre) e comparar o
resultado do sync com o `data/skills.db` de referência — o mesmo gabarito usado na
calibração do parser da Fase 0. O `gmail_client.py` desse projeto é também o desenho de
referência do fluxo loopback da opção (a): `access_type=offline`, `prompt=consent`,
porta aleatória em `127.0.0.1`, fallback console e renovação com tratamento de
`RefreshError`.

## 6. Prompt → Biblioteca F2 (a lacuna real nº 2)

O bridge v1 (F13 §7) não expõe templates. Opções:

- **(a) Exportar arquivo de importação F2 (proposta MVP):** o applet grava (write gated)
  um JSON no formato `pleiades-prompt-templates` (F2 §export) em `neuron-skills/exports/`
  e instrui o usuário a importá-lo na view Prompts (2 cliques). Zero mudança no bridge.
- **(b) Método novo `pleiades.templates.save`:** ergonomia ideal (1 clique), mas amplia
  a superfície do bridge — exigiria gate próprio ("Applet quer criar template X") e
  decisão de plataforma na F13. Registrar como candidato à Fase 2+ do bridge.

Template criado (em qualquer opção): `origin: 'imported'`, `area: 'The Neuron'`,
tags `['newsletter', 'prompt']`, corpo = prompt extraído, descrição = resumo.
Vale a F8: conteúdo de e-mail é não confiável — o selo de origem e a checagem de
injection se aplicam quando o template entrar em contexto.

## 7. Governança e segurança

1. **Rede só na face tool**, com o gate de rede F7 Fase 3 exibindo o destino
   (`gmail.googleapis.com` + `accounts.google.com`); o applet em si permanece na sala
   de vidro sem rede (invariantes F13 §8.2 intactos).
2. **Direção do dado:** o sync traz conteúdo para a máquina. Saídas possíveis: tradução
   por rota não local (resolvida pela política do projeto — num projeto `local_strict`
   simplesmente não ocorre) e OAuth (troca de credenciais com o Google, declarada no gate).
3. **Escopo OAuth mínimo** (`gmail.readonly`), validado antes do primeiro sync; secrets
   no cofre do main (F7 config), nunca no workspace nem no acervo.
4. **Conteúdo externo é não confiável (F8):** vale para o texto exibido (applet
   renderiza via `textContent`, guia de estilo F13), para a tradução (`infer` trata
   resposta como dado) e para templates importados (`origin: 'imported'`).
5. **Auditoria** integral herdada: tool call de sync com contadores, inferências com
   rota/modelo, diffs de escrita aprovados, tudo com hash do pacote.

## 8. Plano de implementação (fases)

0. **Parser + fixtures (sem rede, sem OAuth, sem F13):** porte do parser para TS com
   testes vitest sobre os `.eml` reais; tool `neuron_sync` funcionando só no modo
   `eml_dir`, gravando o acervo no workspace. Já é útil via chat (o modelo pode chamar
   a tool) enquanto a F13 avança.
1. **Sync Gmail:** OAuth (decisão do §5) + REST + incremental + gate de rede. Ainda
   sem applet — sync disparável por tool call na conversa.
2. **Face applet (F13 Fases 1–3 já disponíveis):** lista/detalhe + `tools.run` +
   preferências em `storage`. Primeira validação real do bridge com pacote de 3ª
   parte (não embutido) — a própria face tool fica disponível pela habilitação do
   pacote como unidade (F13 §16.2/§17).
3. **Sinergias:** tradução via `infer` + exportação para a Biblioteca F2 (§6) +
   abrir no Gmail (§10.3) + selo "novo" desde o último sync.

## 9. Critérios de aceite

- Fixtures: importar os `.eml` do projeto Python → acervo no workspace com títulos e
  prompts idênticos aos extraídos pelo parser Python; e-mail sem a seção → item com
  `parse_status: failed` e título = assunto.
- Sync incremental: primeira execução popula o acervo; segunda sem novidades → 0
  gravados; `full` re-lê sem duplicar (upsert por `gmail_message_id`).
- Gate de rede aparece na primeira execução da tool na sessão, nomeando o destino;
  negar → nada acessa a rede.
- Config incompleta (sem client OAuth) → tool fora do registro do turno com mensagem
  acionável (comportamento F7 `required`), sem crash.
- Applet: navegar acervo, copiar prompt; traduzir em projeto com rota local → sem
  saída de dado; em projeto `local_strict` a tradução jamais usa rota remota.
- Exportar skill → JSON aceito pela importação da view Prompts, template com
  `origin: 'imported'` e área "The Neuron".
- Auditoria registra sync, traduções e escritas com identidade e hash do pacote.

## 10. Questões em aberto (para o detalhamento)

1. **Bridge de templates (§6b):** propor `pleiades.templates.save` à F13 agora ou
   viver com a exportação em arquivo? Proposta: arquivo no MVP; reavaliar com uso.
2. **OAuth (§5):** confirmar a opção (a) e definir a mecânica de devolver o refresh
   token da tool para o cofre (canal estruturado na saída da tool vs. gravação direta
   pelo shim).
3. **Abrir no Gmail:** o bridge não tem "abrir URL externa" (deliberado, F13 §7.6).
   Opções: omitir no MVP (copiar link) ou método `pleiades.openExternal` com gate —
   decisão de plataforma, não deste pacote.
4. **Acervo como markdown F3:** gravar também um `.md` por skill para o acervo virar
   conhecimento navegável/enriquecível? Custo baixo, decidir com uso real.
5. **Nome do projeto-workspace padrão** do acervo e comportamento quando o applet abre
   num projeto sem acervo (criar estrutura? apontar para outro projeto?).
