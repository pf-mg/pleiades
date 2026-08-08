# validar_identificadores — ferramenta F7 (onda A')

Primeira ferramenta proposta em `propostas-servidores-publicos.md` §3.1: validação
determinística de dígitos verificadores de identificadores brasileiros. Puro cálculo —
não lê arquivo, não usa rede, não escreve nada (`filesystem: none`, a ferramenta de
menor risco possível do catálogo).

Tipos suportados (`tipo`, padrão `auto`):

| Tipo | Identificador | Regra |
|---|---|---|
| `cpf` | CPF (11 dígitos) | módulo 11, pesos 10..2 / 11..2 |
| `cnpj` | CNPJ numérico e **alfanumérico** (IN RFB 2.229/2024) | módulo 11, valor = ASCII−48 |
| `pis` | PIS/PASEP/NIT | módulo 11, pesos 3,2,9..2 |
| `titulo` | Título de eleitor | módulo 11 + código de UF (01–28), com exceção SP/MG |
| `renavam` | RENAVAM (9–11 dígitos; antigos completados com zeros) | módulo 11 sobre base invertida |
| `nfe` | Chave de acesso NF-e/NFC-e/CT-e (44 dígitos) | módulo 11 + UF IBGE + mês; decompõe UF/emissão/modelo |
| `cnj` | Numeração única de processos (Res. CNJ 65/2008) | módulo 97 (ISO 7064); decompõe ano/segmento/tribunal |

No modo `auto`, o tipo é detectado pelo comprimento/estrutura; 11 dígitos (ambíguo entre
CPF, PIS e RENAVAM) testa os três e reporta os que validam. A pontuação usual
(`.`, `-`, `/`, espaços) é removida antes da validação.

Saída: `{ model_text, artifact }` — resumo (até 50 linhas) para o modelo e artefato
`data_table` completo (`valor`, `valor_limpo`, `tipo`, `valido`, `detalhe`) para a UI/F4.
Limite: 10.000 valores por chamada.

Instalação: view "Skills & Ferramentas" → aba Ferramentas → "Instalar ferramenta…" →
pasta local → apontar para este diretório.

Requisitos: `node` no PATH. Testes: `npx vitest run docs/examples/tools/validar_identificadores`.
