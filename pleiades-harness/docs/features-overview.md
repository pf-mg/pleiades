# Funcionalidades corporativas — visão geral e ordem de implementação

**Status:** Propostas para detalhamento
**Data:** 2026-07-03
**Escopo:** `pleiades-harness` (app Electron desktop)
**Documentos relacionados:** `docs/desktop-harness-requirements-v3b.md`, `docs/embedded-pi-spec.md`

---

## Contexto

Conjunto de oito funcionalidades para tornar o PLEIADES Harness mais atraente para o
trabalho corporativo, derivadas da análise do curso "IA aplicada à Criminalística"
(aulas 07 — Engenharia de Prompts, 09 — Onde rodar minha IA, 13 — Aplicações Avançadas)
cruzada com a arquitetura atual do harness.

O fio condutor: o harness já tem a **fundação de governança** que o trabalho corporativo
exige (perfis de sigilo, caminhos de inferência, permission gates, auditoria, Pi embutido).
O que falta é a **camada de aplicações** que gera valor visível — personas, prompts
reutilizáveis, conhecimento interno, análise de dados, automações. Estas propostas
constroem essa camada sobre os contratos existentes, sem retrabalho estrutural.

## Ordem de implementação combinada

| # | Feature | Documento | Impacto | Esforço | Dependências |
|---|---------|-----------|---------|---------|--------------|
| 1 | **F2 — Biblioteca de prompts** | [feature-f2-biblioteca-de-prompts.md](feature-f2-biblioteca-de-prompts.md) | Alto | Baixo | — |
| 2 | **F1 — Personas** | [feature-f1-personas.md](feature-f1-personas.md) | Muito alto | Médio | Sinergia com F2 |
| 3 | **F5 — Resumo de transição** | [feature-f5-resumo-de-transicao.md](feature-f5-resumo-de-transicao.md) | Médio | Muito baixo | — |
| 4 | **F7 — Ferramentas** | [feature-f7-ferramentas.md](feature-f7-ferramentas.md) | Alto | Médio | Spike na API de extensões do Pi |
| 5 | **F4 — Análise de dados** | [feature-f4-analise-de-dados.md](feature-f4-analise-de-dados.md) | Muito alto | Alto | F7 (ferramentas SQL) |
| 6 | **F6 — Automações** | [feature-f6-automacoes.md](feature-f6-automacoes.md) | Alto | Alto | F1, F2, F7 |
| 7 | **F3 — Conhecimento local (OKF)** | [feature-f3-conhecimento-local-okf.md](feature-f3-conhecimento-local-okf.md) | Muito alto | Alto | Repensado sobre o padrão OKF do Google |
| 8 | **F8 — Prompt injection** | [feature-f8-prompt-injection.md](feature-f8-prompt-injection.md) | Muito alto | Médio | F3/F4/F6/F7 se beneficiam da checagem |
| 9 | **F9 — Exportação/importação de recursos** | [feature-f9-exportacao-importacao-de-recursos.md](feature-f9-exportacao-importacao-de-recursos.md) | Alto | Baixo | Completa F1/F2/F7 |
| 10 | **F10 — Registro de recursos do time** | [feature-f10-registro-de-recursos.md](feature-f10-registro-de-recursos.md) | Alto | Médio | F9 (formato de payload) |
| 11 | **F13 — Applets governados** | [feature-f13-applets-governados.md](feature-f13-applets-governados.md) | Muito alto | Alto | F7 (pacote/gates), F4 (painel de dados); distribuição via F9/F10 |

F9 e F10 nasceram de um segundo eixo — **colaboração em time** — complementar à ordem 1–8 acima: F1–F8 tornam o
harness valioso para um usuário; F9–F10 tornam esse valor compartilhável entre colegas sem exigir o modelo pesado
de usuários/times no servidor (deliberadamente adiado até haver demanda real).

## Sinergias entre as features

```
F2 Prompts ──────┐
                 ├──► F1 Personas ──► F6 Automações (persona/template como ação)
F7 Ferramentas ──┤
                 ├──► F4 Análise de dados (ferramentas SQL/schema)
                 └──► F3 Conhecimento OKF (ferramenta de busca; enriquecimento agêntico)
F5 Resumo de transição (independente; usa infraestrutura de sessões existente)
F8 Prompt injection protege F3/F4/F6/F7 sempre que conteúdo não confiável entra no contexto
F1/F2/F7 ──► F9 Export/import (formato de recurso compartilhável) ──► F10 Registro do time (transporte via servidor)
F7 Ferramentas ──► F13 Applets governados (mesmo pacote, face visual) ◄── F4 (artefatos viram painel persistente)
```

A sequência F2 → F1 → F3 forma, na prática, um **"LeIA Hub desktop governado"**:
templates parametrizados + personas restritas + conhecimento interno navegável —
rodando local, offline e com trilha de auditoria.

## Convenções comuns a todos os documentos

- **Cadeia de camadas** para qualquer novo recurso exposto à UI (padrão já usado no
  projeto, ver `embedded-pi-spec.md` §2.5): `contracts` → `json-store` →
  `realBackend.ts` → `main/index.ts` (allowlist IPC) → `preload` → `client.ts` →
  `store.tsx` → componentes React. O mock (`shared/backend.ts`) deve ser atualizado
  junto para manter o `preview:web` funcional.
- **Persistência MVP** em `~/.pleiades/store.json` (SQLite continua sendo o alvo
  posterior, como no restante do projeto).
- **Governança**: nenhuma feature amplia permissões implicitamente. Vale sempre o mais
  restritivo entre perfil do projeto, teto da persona e política central.
- **Auditoria**: toda ação relevante gera `AuditEvent`.
- **Idioma**: UI em pt-BR, como o restante do app.
