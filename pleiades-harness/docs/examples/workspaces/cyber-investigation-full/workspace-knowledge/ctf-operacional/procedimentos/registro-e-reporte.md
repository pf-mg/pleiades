---
type: pop
title: "POP 15 — Registro e reporte"
description: "Converte tentativas e achados em relatório conciso, reproduzível e separado por observação, inferência e limitação."
tags: [relatório, finding, reprodutibilidade, confiança]
timestamp: 2026-08-09T00:00:00Z
---

# POP 15 — Registro e reporte

## Estrutura do finding

```text
ID e título:
Pergunta respondida:
Artefatos e hashes:
Observações:
Hipótese testada:
Procedimento e versões:
Resultado:
Validação independente:
Conclusão e confiança:
Limitações:
Arquivos derivados:
```

## Escala de confiança

- **Alta:** estrutura inequívoca e validação independente ou reversa.
- **Média:** múltiplos sinais coerentes, mas falta uma confirmação.
- **Baixa:** pista isolada ou interpretação visual/subjetiva.

## Regras

- Use linguagem de observação para bytes e eventos; reserve “indica” e “sugere” para inferência.
- Inclua tentativas refutadas relevantes e o motivo do descarte.
- Não exponha segredos além do necessário; em ambiente real, masque credenciais e dados pessoais.
- Formate a flag somente depois de validar o conteúdo subjacente.
- Cite as páginas da base efetivamente usadas e os arquivos do caso que sustentam o achado.

Confira o [checklist de encerramento](../guias/checklists.md) antes de concluir.

