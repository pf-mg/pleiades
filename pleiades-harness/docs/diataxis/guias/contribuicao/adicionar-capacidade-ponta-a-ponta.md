---
type: "How-to Guide"
title: "Adicionar uma capacidade ponta a ponta"
description: "Como percorrer a cadeia de camadas do PLEIADES Desktop ao expor uma capacidade nova na interface."
tags: ["how-to", "arquitetura", "ipc", "contratos"]
timestamp: "2026-08-03T00:00:00-03:00"
diataxis: "how-to"
audiencia: "contribuidor"
---

# Adicionar uma capacidade ponta a ponta

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Quero expor algo novo na UI. Que arquivos preciso tocar, e nesta ordem?*

## O que esta página deve conter

* a cadeia: `contracts` → `json-store` → `realBackend.ts` → `main/index.ts` (allowlist IPC) → `preload` → `client.ts` → `store.tsx` → componentes;
* manter o mock de `shared/backend.ts` em dia para não quebrar o `preview:web`;
* onde entram os gates e o `AuditEvent` — nenhuma capacidade nova é isenta;
* testes por camada e o que vale testar de verdade;
* quando a mudança exige spec em `docs/` antes do código.

## O que não pertence a esta página

* ensino de conceito — link para a [Explicação](../../explicacao/index.md);
* listagem exaustiva de campos ou opções — isso é [Referência](../../referencia/index.md);
* passos de instalação repetidos — link para o guia de instalação.

## Fontes no repositório

* `docs/features-overview.md` (seção *Convenções comuns*)
* `docs/embedded-pi-spec.md` §2.5
* `apps/desktop/src/shared/backend.ts`, `apps/desktop/src/main/index.ts`

## Critérios de pronto

* começa numa situação real e termina num resultado verificável;
* cabe em uma tela de leitura; se não couber, são dois guias;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — contribuicao](index.md)
