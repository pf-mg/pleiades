---
type: pop
title: "POP 05 — CyberChef offline e headless"
description: "Constrói, descobre, executa e registra receitas CyberChef reproduzíveis pelo applet ou pela ferramenta cyberchef_offline."
tags: [cyberchef, offline, headless, receita, pi]
timestamp: 2026-08-09T00:00:00Z
---

# POP 05 — CyberChef offline e headless

## Escolha da interface

- Use o **applet visual** para explorar operações, inspecionar etapas e montar uma receita.
- Use `cyberchef_offline` pelo Pi para execução determinística, repetição e registro estruturado.

Ambas devem operar offline. Operações de rede permanecem bloqueadas.

## Descobrir antes de chamar

Quando houver dúvida sobre o nome ou disponibilidade de uma operação, solicite o catálogo:

```json
{"action":"catalog","query":"Base64","limit":20}
```

Só use operações retornadas. Não invente nomes nem argumentos.

## Receita mínima

```json
{
  "input": "NDI=",
  "input_encoding": "utf8",
  "output_encoding": "utf8",
  "recipe": [
    { "op": "From Base64", "args": [] }
  ]
}
```

`recipe` deve ser preferencialmente um array JSON real. A entrada transformada fica em
`input`, nunca dentro dos argumentos da operação.

## Cadeia reproduzível

1. Consulte o catálogo quando necessário.
2. Comece com uma etapa e confira a saída.
3. Acrescente etapas somente quando a anterior estiver validada.
4. Guarde a receita canônica devolvida, versão do runtime, backend usado e `network_used`.
5. Registre truncamento. Uma saída truncada não é evidência completa.

## Falhas comuns

- `recipe: must be array`: o cliente enviou texto no lugar do array; corrija a chamada.
- operação não suportada: consulte `catalog`; o fallback portátil tem catálogo menor.
- saída ilegível: verifique encoding, representação de chave/IV e ordem das etapas.
- dois artefatos visuais de gráfico: resultado da ferramenta foi classificado como tabela;
  confirme que o envelope declara conteúdo textual, não `rows` ou spec Vega-Lite.

Relacione a receita ao [registro de evidência](../fundamentos/evidencia-e-registro.md).

