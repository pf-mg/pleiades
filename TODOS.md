# PLEIADES TODOs

Itens estratégicos explicitamente adiados pela revisão `/plan-ceo-review` de 2026-07-19.

## P2 — Auto-update progressivo após a Community Preview

**What:** implementar atualização automática assinada, com canais Preview/Stable, rollout em ondas e rollback.

**Why:** a Community Preview usará verificação de versão e instalação manual. Uma base instalada real precisará receber correções de segurança sem depender de download manual.

**Pros:** correções mais rápidas, rollout pausável e experiência melhor.

**Cons:** feed seguro, assinatura, compatibilidade de estado, rollback e suporte operacional.

**Context:** começar somente depois que a coorte de design partners validar builds, persistência e processo de release. D26 escolheu atualização manual para a primeira Preview.

**Effort:** L humano → M com assistência técnica.

**Depends on / blocked by:** instaladores assinados, canais de release, métricas de falha e validação em máquinas limpas.

**Trigger:** base Preview real e pipeline de releases estável.

## P3 — Worker isolado para lotes normativos grandes

**What:** mover a execução pesada do workflow normativo para worker/subprocesso recuperável quando a carga justificar.

**Why:** o MVP terá `NormativeWorkflowService` no processo main com fila persistente. Centenas de pares podem pressionar memória ou afetar a UI.

**Pros:** isolamento de crash, cancelamento forte e recursos separados do Electron.

**Cons:** protocolo interno, lifecycle, logs e empacotamento mais complexos.

**Context:** não implementar por especulação. Medir primeiro memória, latência e estabilidade com 30 e 300 pares.

**Effort:** L humano → M com assistência técnica.

**Depends on / blocked by:** métricas do workflow, testes de carga e evidência de travamento ou latência.

**Trigger:** orçamento de memória/latência excedido em teste ou uso real.

## P2 — Publicação separada do PLEIADES Grid

**What:** preparar repositório público próprio para Server, Node, OpenAPI versionado, implantação e testes de compatibilidade com o Harness.

**Why:** Grid e Harness são produtos independentes, com usuários e ciclos distintos. O Harness será publicado primeiro.

**Pros:** preserva a visão de inferência distribuída governada e oferece rota institucional aberta ao Harness.

**Cons:** exige hardening de rede, identidade, instalação, observabilidade e suporte maiores que o app desktop.

**Context:** o Grid não deve disputar atenção com a Community Preview. A fonte do contrato Harness ↔ Grid será OpenAPI versionado no repositório Grid.

**Effort:** XL humano → L com assistência técnica.

**Depends on / blocked by:** Harness Preview, contrato OpenAPI, validação jurídica e pelo menos um design partner institucional.

**Trigger:** demanda institucional concreta por inferência distribuída ou parceiro capaz de operar a infraestrutura.
