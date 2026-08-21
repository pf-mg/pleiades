# Features do PLEIADES Harness — mapa, estado e ordem de implementação

**Status:** índice vivo — reconciliado em 2026-08-05
**Data:** 2026-07-03 (revisão de conteúdo: 2026-08-05)
**Escopo:** `pleiades-harness` (app Electron desktop)
**Base da reconciliação:** cabeçalhos das specs + a auditoria de código de 2026-07-25
registrada em [`TODOS.md`](../../TODOS.md). **Não é uma nova auditoria de código** — onde a
spec e o código divergirem, vale o código.
**Documentos relacionados:** [`TODOS.md`](../../TODOS.md) (prioridades),
`docs/desktop-harness-requirements-v3b.md` (requisitos canônicos), `docs/embedded-pi-spec.md`

---

## Contexto

Este documento nasceu em 2026-07-03 como o plano de **oito funcionalidades corporativas**
(F1–F8), derivadas da análise do curso "IA aplicada à Criminalística" (aulas 07 — Engenharia
de Prompts, 09 — Onde rodar minha IA, 13 — Aplicações Avançadas) cruzada com a arquitetura do
harness. O fio condutor era: a **fundação de governança** já existia (perfis de sigilo,
caminhos de inferência, permission gates, auditoria, Pi embutido); faltava a **camada de
aplicações** que gera valor visível.

Aquele plano foi cumprido, e a numeração cresceu para além dele. Hoje o documento é o **mapa
das features** — o que existe, em que estado e como as peças se encaixam.

**Divisão de trabalho com o `TODOS.md`**, para os dois não divergirem de novo:

| Este documento | `TODOS.md` |
|---|---|
| O que cada feature é, e como se relacionam | O que fazer a seguir, e em que ordem |
| Estado grosso (entregue / parcial / proposta) | Estado fino, com evidência `arquivo:linha` |
| Muda quando nasce ou muda uma feature | Muda a cada auditoria e a cada entrega |

Prioridade (P0–P3) é assunto do `TODOS.md`; este mapa não a repete.

## Estado atual

| # | Feature | Estado | O que falta | Fonte |
|---|---------|--------|-------------|-------|
| F1 | **Personas** (interlocutores restritos) | Entregue (fases 1–3) | — | [feature-f1-personas.md](feature-f1-personas.md) |
| F2 | **Biblioteca de prompts** | Parcial (fases 1+2) | Deep link `pleiades://template/…` e assistente CAPTEI/CO-STAR | [feature-f2-biblioteca-de-prompts.md](feature-f2-biblioteca-de-prompts.md) |
| F3 | **Conhecimento local (OKF)** | Parcial (consumo + MVP “Salvar aprendizado”) | Wikis globais, linter, embeddings e ingestão ampla; decisões em aberto | [feature-f3-conhecimento-local-okf.md](feature-f3-conhecimento-local-okf.md), [feature-f3-fase2-salvar-na-wiki.md](feature-f3-fase2-salvar-na-wiki.md) |
| F4 | **Análise de dados** (arquivos → SQL → tabelas/gráficos) | Parcial (fases 1–3) | E2E do loop agêntico com modelo real e DuckDB na build empacotada | [feature-f4-analise-de-dados.md](feature-f4-analise-de-dados.md) |
| F5 | **Resumo de transição** e medidor de contexto | Entregue (MVP, fases 1–3) | — | [feature-f5-resumo-de-transicao.md](feature-f5-resumo-de-transicao.md) |
| F6 | **Rotinas em batch** | Parcial (fases 0+1) | Recorrência (condicionada a demanda); notificações e relatório semanal | [feature-f6-automacoes.md](feature-f6-automacoes.md) |
| F7 | **Ferramentas** (function calling governado) | Parcial (fases 0–3) | Biblioteca distribuída (fase 4); resolver `python3` no Windows | [feature-f7-ferramentas.md](feature-f7-ferramentas.md) |
| F8 | **Prompt injection** | Parcial (fase 1, ativa por padrão) | Atualizar a spec ao estado real; cobrir novas superfícies conforme F3/F12 | [feature-f8-prompt-injection.md](feature-f8-prompt-injection.md) |
| F9 | **Export/import de recursos** (persona, prompt, skill, ferramenta) | Entregue (fases 1–4) | — | [feature-f9-exportacao-importacao-de-recursos.md](feature-f9-exportacao-importacao-de-recursos.md) |
| F10 | **Registro de recursos do time** | Proposta — desbloqueada pela F9 | Detalhar unidade de time, limite de payload e versionamento; implementar | [feature-f10-registro-de-recursos.md](feature-f10-registro-de-recursos.md) |
| F11 | **Colar imagem da área de transferência** | Entregue (fases 1–4) | — | [feature-f11-colar-imagem-clipboard.md](feature-f11-colar-imagem-clipboard.md) |
| F12 | **Importação de CLIs como ferramentas** | Parcial (fase 0 — spike Obsidian) | Contratos/executor sem shell, gestão, gates; decisões de contrato antes | [feature-f12-importacao-de-clis.md](feature-f12-importacao-de-clis.md) |
| F13 | **Applets governados** | Parcial (fases 0–3) | Validação manual do host; distribuição (fase 4) e débitos do §17 | [feature-f13-applets-governados.md](feature-f13-applets-governados.md) |
| F14 | **Visualizador de arquivos** (imagens, PDF, Office) | Reservada — sem spec | Escrever a spec; a superfície de applet da F13 §13 é a base | — (reserva em [feature-f13-applets-governados.md](feature-f13-applets-governados.md) §13) |
| F15 | **Applet "Neuron Skills"** | Parcial (fase 0 — exemplo vivo) | Gmail incremental e tradução/exportação; decidir OAuth/cofre | [feature-f15-applet-neuron-skills.md](feature-f15-applet-neuron-skills.md) |
| F16 | **Provedores OpenAI-compat** com zona de confiança | Entregue (fases 1–5) | Verificação contra servidor real de intranet (depende de endpoint do usuário) | [feature-f16-provedores-openai-compat.md](feature-f16-provedores-openai-compat.md) |
| F17 | **Export/import de projeto** (o caso inteiro) | Entregue (fases 0–3) | Oferta de `.gitignore` ao importar em repo; fase 4 opcional (hash na auditoria) | [feature-f17-exportacao-importacao-de-projeto.md](feature-f17-exportacao-importacao-de-projeto.md) |
| F18 | **Atualizações de recursos** (runtime Pi, skills) | Parcial (fases 0–1) | Fase 2: `updateToolPackage` preservando config e segredos; decidir cache do relatório entre sessões | [feature-f18-atualizacoes.md](feature-f18-atualizacoes.md) |
| F19 | **Workspaces** (isolamento de ambiente) | Entregue (Fase 0 e Fases 1a–1e) | Fase 2 (§13): mover projeto entre Workspaces, wiki de nível Workspace, conversas avulsas de Workspace arquivado | [feature-f19-workspaces.md](feature-f19-workspaces.md), [workspaces-and-packs.md](workspaces-and-packs.md) (arquitetura), [cyber-workspace.md](cyber-workspace.md) (caso de uso) |

A **F14 está reservada** ao visualizador de arquivos e ainda não tem documento — o buraco na
numeração é deliberado, não um extravio. A reserva está registrada na F13 §13 e repetida no
cabeçalho de F15 e F16.

## Os quatro eixos

A numeração é cronológica, não temática. Tematicamente as features se organizam assim:

**Eixo 1 — camada de aplicações (F1–F8).** O plano original: tornar o harness valioso para
*um* usuário. A ordem planejada em 2026-07-03 era F2 → F1 → F5 → F7 → F4 → F6 → F3 → F8, e foi
seguida na prática — F3 e F6 é que ficaram pela metade, por decisão (as fases restantes
dependem de demanda real ou de decisões em aberto), não por dívida acidental.

**Eixo 2 — colaboração em time (F9, F10).** Tornar esse valor compartilhável entre colegas
sem exigir o modelo pesado de usuários/times no servidor, deliberadamente adiado até haver
demanda real. F9 empacota recursos num arquivo; F10 os transporta por um registro.

**Eixo 3 — portabilidade do caso entre máquinas (F17 + `.pleiades/meta/`).** Onde a F9
empacota *recursos*, a F17 empacota o *caso inteiro*: configurações, instruções, conversas,
auditoria e metadados F3/F4/F6, opcionalmente com os arquivos do workspace. É o mecanismo de
**snapshot manual**; o irmão de **sync contínuo** é a proposta
[`analise-metadados-no-projeto.md`](analise-metadados-no-projeto.md), ainda em decisão. As
duas compartilham a mesma fundação (subgrafo do projeto serializado, uma sessão por arquivo,
auditoria com escopo de projeto) e não competem entre si.

**Eixo 4 — superfície e capacidades (F11–F16).** Features que nasceram fora do plano
corporativo, cada uma respondendo a uma necessidade concreta de uso: entrada multimodal
(F11), transformar CLIs existentes em ferramentas governadas (F12), dar face visual às
ferramentas (F13, F15) e alcançar servidores de inferência que o usuário já tem (F16).

## Sinergias entre as features

```
F2 Prompts ──────┐
                 ├──► F1 Personas ──► F6 Automações (persona/template como ação)
F7 Ferramentas ──┤
                 ├──► F4 Análise de dados (ferramentas SQL/schema)
                 └──► F3 Conhecimento OKF (ferramenta de busca; enriquecimento agêntico)

F5 Resumo de transição (independente; usa a infraestrutura de sessões existente)
F8 Prompt injection protege F3/F4/F11/F12 sempre que conteúdo não confiável entra no contexto
F16 Provedores OpenAI-compat alimenta qualquer feature que chame modelo (zona de confiança
    declarada entra no cálculo de sigilo, junto com projeto e persona)

F1/F2/F7 ──► F9 Export/import de recursos ──► F10 Registro do time (transporte via servidor)
                                          └──► F13 Fase 4 (distribuição de applets)
                                          └──► F17 Export/import de projeto (o caso inteiro;
                                               embute um bundle F9 dos recursos referenciados)

F7 Ferramentas ──► F13 Applets governados (mesmo pacote, face visual) ──► F15 (exemplo vivo)
                        ▲                                                └──► F14 (visualizador,
                        └── F4 (artefatos viram painel persistente)            applet sem bridge)
F12 CLIs ──► F7 (um CLI importado vira ferramenta governada como qualquer outra)
```

A sequência F2 → F1 → F3 forma, na prática, um **"LeIA Hub desktop governado"**: templates
parametrizados + personas restritas + conhecimento interno navegável — rodando local, offline
e com trilha de auditoria.

## Features fora da numeração F

Mudanças de produto com spec própria que não entraram na série F, por serem consolidações de
superfície existente e não capacidades novas:

| Documento | Estado |
|---|---|
| [feature-aba-recursos.md](feature-aba-recursos.md) — consolidação Skills + Tools e launcher de applets | Implementada (verificada em 2026-07-25) |
| [feature-conhecimento-config-projeto.md](feature-conhecimento-config-projeto.md) — conhecimento como configuração do projeto | Implementada (verificada em 2026-07-25) |
| [feature-git-integration.md](feature-git-integration.md) — integração Git | Parcial: fundação de escrita/commit entregue; remotes e push assistido pendentes |

Specs de ferramenta individual ([tool-imagem-converter-spec.md](tool-imagem-converter-spec.md),
[tool-pdf-transformar-spec.md](tool-pdf-transformar-spec.md)), spikes
(`spike-f4-duckdb.md`, `spike-f7-pi-extensions.md`, `spike-f13-applet-host.md`) e análises
(`analise-*.md`, `estudo-*.md`, `idea-*.md`, `pacotes-de-dominio-e-edicoes.md`,
`propostas-servidores-publicos.md`) não são features e não entram neste mapa — o `TODOS.md`
os referencia onde geram trabalho.

## Convenções comuns a todos os documentos

- **Cadeia de camadas** para qualquer novo recurso exposto à UI (padrão já usado no
  projeto, ver `embedded-pi-spec.md` §2.5): `contracts` → `json-store` →
  `realBackend.ts` → `main/index.ts` (allowlist IPC) → `preload` → `client.ts` →
  `store.tsx` → componentes React. O mock (`shared/backend.ts`) deve ser atualizado
  junto para manter o `preview:web` funcional.
- **Persistência MVP** em `~/.pleiades/store.json` (SQLite continua sendo o alvo
  posterior, como no restante do projeto — com a ressalva de que estado por projeto em pasta
  sincronizada deve permanecer em JSON/JSONL; ver `analise-metadados-no-projeto.md` §4.5).
- **Governança**: nenhuma feature amplia permissões implicitamente. Vale sempre o mais
  restritivo entre perfil do projeto, teto da persona, zona de confiança do provedor (F16) e
  política central.
- **Auditoria**: toda ação relevante gera `AuditEvent`.
- **Idioma**: UI em pt-BR, como o restante do app.

## Como manter este documento

Uma linha na tabela de estado por feature, sempre. Quando uma feature nascer, entra com
estado **Proposta**; quando fases forem entregues, muda para **Parcial** ou **Entregue** e a
coluna "O que falta" encolhe. Se a numeração pular, a razão fica registrada (como a F14).
O detalhe fino — evidência `arquivo:linha`, prioridade, decisões pendentes — mora no
`TODOS.md`, e é lá que a próxima auditoria de código escreve.
