# Spike de navegação da F3 (fase 0)

Mede navegação agêntica sobre uma wiki OKF real com Pi + modelo local, comparando três
braços de system prompt. A análise dos resultados está em
[`docs/feature-f3-conhecimento-local-okf.md`](../../docs/feature-f3-conhecimento-local-okf.md) §9.1 —
aqui ficam só o executor e os dados brutos.

| braço | system prompt | tokens |
|---|---|---|
| A | navegação só — texto anterior a 2026-08-07 (`git show 3e59882`), congelado no script | ~230 |
| B | A + disciplina de busca textual (§5.3) | ~390 |
| C | B + catálogo de frontmatter (§5.2.1) — **o que o produto injeta hoje** | ~4.140 |
| D | catálogo suprimido, aviso ANTERIOR ao conserto — congelado no script (§9.1.1) | ~450 |
| E | catálogo suprimido, SEM encorajar busca — **o que o produto injeta em wiki grande** (§9.1.5) | ~1.100 |

Os braços A e D são congelados de propósito: se chamassem as funções de produção,
deixariam de medir o que mediram no dia em que essas funções mudassem. C e E vêm da
produção viva — são sempre "o que o app injeta hoje".

## Rodar

Precisa de Ollama no ar com o modelo de `SPIKE_MODEL` e do Pi configurado em
`~/.pleiades/pi-home/agent` (a config isolada que o próprio app escreve — o script não
toca na `~/.pi` pessoal).

```bash
npx tsx scripts/spike-f3-navegacao/spike.mts
```

Variáveis: `SPIKE_BRACOS` (padrão `A,B,C`; D e E rodam à parte), `SPIKE_ONLY` (prefixo do id da pergunta), `SPIKE_TIMEOUT` (ms por turno,
padrão 600.000), `SPIKE_OUT`, `SPIKE_MODEL`.

Reescorar um JSON já gravado, sem rodar modelo nenhum:

```bash
npx tsx scripts/spike-f3-navegacao/spike.mts --resumo scripts/spike-f3-navegacao/resultados/2026-08-07.json
```

## Resultados guardados

`resultados/2026-08-07.json` — 15 turnos (3 braços × 5 perguntas), `qwen3.5:4b-mlx`, wiki
dos POPs (90 páginas) registrada como o projeto inteiro. Reproduz a tabela do §9.1:

```
braço | passos | segundos | tokens | conteúdo | fonte | formato | sem resposta
A     |   12.8 |       96 |   9418 |   5/5    |  4/4  |   5/5   |      0
B     |   13.8 |      147 |  15135 |   4/5    |  3/4  |   3/5   |      1
C     |    5.2 |       75 |  12830 |   5/5    |  4/4  |   4/5   |      0
```

`resultados/2026-08-07-braco-d.json` — 5 turnos do braço D (§9.1.1).
`resultados/2026-08-07-braco-e.json` — 5 turnos do braço E, pós-conserto (§9.1.2).
`resultados/2026-08-07-q6.json` — Q6 em A, C e E (§9.1.3).
`resultados/2026-08-07-regra-lacuna.json` — C e E em Q2/Q3/Q6 após a regra 5 (§9.1.4).

**Medição pendente:** o braço E mudou em §9.1.5 (deixou de encorajar busca) e ainda não foi
rodado nesse estado. Os JSONs de E são anteriores à mudança.

Os turnos da pergunta de ausência (`Q4`) vieram de uma segunda passada com teto de 600 s;
na primeira, um teto de 180 s matou os três braços e a pergunta ficou sem dado.

## Armadilhas que este script já paga (não as reintroduza)

1. **`stdio: ['ignore', ...]`.** Com o stdin como pipe aberto, o Pi espera entrada e nunca
   emite nada, mesmo em `--print`. Custou 12 turnos de timeout puro na primeira rodada.
2. **Teto por turno calibrado pela pergunta mais cara, não pela mais fácil.** A pergunta de
   ausência custa 3–5× as outras: provar que algo *não* está na base exige varrer a wiki
   inteira. Teto curto apaga justamente a classe que mais diferencia os braços.
3. **Normalização do caminho citado** (`resolve()`). O modelo cita `projeto/procedures/…`
   ou o caminho absoluto do diretório de trabalho; comparar a string crua com o gabarito
   reprova citação correta. Sem isso o baseline aparecia com 2/5 quando o real era 4/4.
4. **Mais de uma fonte aceitável por pergunta.** A enumeração do volume 10 é sustentada
   tanto por `procedures/vol-10/index.md` quanto por `volumes/vol-10-toxicologia-forense.md`.
5. **Formato de citação medido à parte do acerto.** O prompt pede crases e o modelo entrega
   link Markdown; medir só as crases zera a métrica por diferença de forma, não de conteúdo.
6. **O verificador de normas é piso, não teto.** Ele pega rótulo grosseiramente trocado e
   norma inexistente; não pega atributo errado grudado no rótulo certo (o braço C chamou
   duas leis ordinárias de "Lei Complementar" e passou limpo). Contagem baixa não é
   aprovação — §9.1.3.
7. **`exit: null` é turno morto, não resultado.** O executor marca TIMEOUT na saída; linha
   com `exit: null` não deve entrar em média nenhuma.
