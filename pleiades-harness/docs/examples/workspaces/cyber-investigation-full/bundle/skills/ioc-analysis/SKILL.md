---
name: ioc-analysis
description: Extração, normalização e análise offline de indicadores com minimização de exposição.
version: 1.0.0
---

# IOC analysis

Use `cyber_ioc` para extração e defang. Preserve valor observado e normalizado. Classifique
IOC por tipo, fonte e contexto; deduplicação não apaga ocorrências. Nesta versão, não faça
enriquecimento externo. Se ele for necessário, primeiro enumere quais indicadores sairiam,
o provedor, a finalidade e o risco de exposição, e solicite aprovação explícita.
