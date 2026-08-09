---
name: evidence-intake
description: Intake seguro e reprodutível de evidência digital antes de qualquer análise.
version: 1.0.0
---

# Evidence intake

Use ao receber um novo arquivo ou conjunto de evidências.

1. Registre origem declarada, coletor, horário, caminho e restrições conhecidas.
2. Não abra em software associado nem execute a amostra.
3. Rode `cyber_evidence_triage` e fixe o SHA-256 como identidade operacional.
4. Compare extensão e assinatura; registre divergências como observação.
5. Preserve o original em `evidence/`; derivados vão para `derived/`.
6. Grave comandos/ferramentas, versões e resultados em `tool-runs/`.
7. Liste lacunas de cadeia de custódia sem preenchê-las por suposição.
