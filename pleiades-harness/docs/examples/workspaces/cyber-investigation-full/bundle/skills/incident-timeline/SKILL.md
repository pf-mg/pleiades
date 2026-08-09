---
name: incident-timeline
description: Construção de timeline sem inventar timezone ou precisão ausente.
version: 1.0.0
---

# Incident timeline

Use `cyber_timeline` para normalizar fontes estruturadas. Mantenha timestamp observado, ISO
normalizado, fonte e linha. Não atribua timezone a um valor ingênuo; marque-o como desconhecido
ou informe o rótulo fornecido pelo caso. Diferencie horário do evento, ingestão e modificação.
Correlacione por janelas justificadas e preserve eventos contraditórios em vez de escolher um.
