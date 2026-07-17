# Autoresearch governado — pacote de duas faces (ideia registrada)

**Status:** ideia registrada em 2026-07-13 — caso-piloto candidato da F13 Fase 2
**Inspiração:** [karpathy/autoresearch](https://github.com/karpathy/autoresearch) — um
agente edita `train.py`, treina por 5 minutos fixos, compara `val_bpb`, mantém ou
descarta, e repete autonomamente (~100 experimentos por noite)
**Dependências:** F7 (ferramentas), F13 Fase 2 (`tools.run` no bridge, escrita com
diff), F6 (Rotinas) para o loop autônomo; GPU compatível no host
**Documentos relacionados:** `feature-f13-applets-governados.md`,
`feature-f7-ferramentas.md`, `feature-f6-automacoes.md`

## 1. A tese

O README do autoresearch manda rodar o agente com **"disable all permissions"** —
autonomia por confiança total, zero trilha. A versão PLEIADES inverte o trade-off: o
**mesmo loop**, mas cada edição de `train.py` passa pelo diff aprovável (ou por
aprovação pré-concedida por arquivo+sessão, F13 §16.3), cada execução fica na
auditoria, e a autonomia noturna acontece *dentro do perímetro do projeto*.
"Autoresearch governado" é um demo forte da tese central do produto: autonomia
com governança não é oxímoro.

## 2. Decomposição nos mecanismos existentes

| Papel no autoresearch | Mecanismo PLEIADES |
|---|---|
| Loop editar → treinar → avaliar → manter/descartar | Pi (conversa) ou **Rotina F6** para o modo noturno |
| `program.md` (instruções do "org de pesquisa") | Instruções do projeto / skill — já é o modelo mental da F2/F7 |
| `uv run train.py` (experimento de 5 min) | **Ferramenta F7** `rodar_experimento` (subprocess; os 5 min cabem no teto de 600 s do manifesto) |
| Log de experimentos + curva de progresso | **Applet F13** "Painel de experimentos" (leitura do workspace + `tools.run` na Fase 2) |
| Edição de `train.py` pelo agente | Fluxo de escrita com diff já existente (Pi/F7 Fase 3) |

## 3. O pacote `autoresearch_governado` (duas faces)

### Face tool — `rodar_experimento`

```jsonc
{
  "name": "rodar_experimento",
  "title": "Rodar experimento de treino",
  "description": "Executa train.py com orçamento fixo de tempo e registra o resultado em experiments.jsonl.",
  "parameters": { "type": "object", "properties": {
    "nota": { "type": "string", "description": "hipótese sendo testada (vai para o log)" }
  } },
  "execution": {
    "kind": "subprocess",
    "command": ["uv", "run", "train.py"],
    "timeout_seconds": 420,          // 5 min de treino + margem de compilação
    "output": "json"                  // {run_id, val_bpb, tokens, duração, diff_resumo}
  },
  "permissions": { "filesystem": "workspace_write", "network": false, "runs_external_binary": true },
  "requirements": { "binaries": ["uv", "nvidia-smi"] },
  "applet": { /* face visual abaixo */ }
}
```

O wrapper de execução (script do pacote) é responsável por: rodar o treino, apenas
**anexar** uma linha ao `experiments.jsonl` e nunca tocar em outros arquivos.

### Face applet — Painel de experimentos

- **Fase 1 (já possível):** lê `experiments.jsonl` via `workspace.read` (botão
  "Atualizar"), plota a curva de `val_bpb` × experimento (SVG local, sem libs
  externas), lista experimentos com nota/hipótese, melhor resultado em destaque,
  status mantido/descartado.
- **Fase 2:** botão "Rodar experimento" via `tools.run('rodar_experimento')` — o gate
  da própria tool vale (o applet não lava permissão); contador de execuções da sessão
  na barra do harness.
- `uses_tools: ["rodar_experimento"]`; storage próprio para preferências do gráfico.

### Formato do log — `experiments.jsonl` (uma linha por experimento)

```jsonc
{ "run_id": "exp_0042", "timestamp": "…", "val_bpb": 1.234, "baseline_bpb": 1.251,
  "kept": true, "nota": "troquei gelu por relu²", "diff_stat": "train.py +7 -3",
  "commit": "abc123", "duration_s": 300 }
```

Dado do usuário em arquivo do workspace (visível, versionável, F13 §7.5) — o applet
só lê; quem escreve é a tool. Com git do projeto ativo, cada experimento mantido pode
virar um commit — o histórico de pesquisa fica navegável de graça.

## 4. O loop noturno (Rotina F6)

Rotina "pesquisa noturna": prompt que instrui o Pi a (1) ler `experiments.jsonl` e o
`program.md` do projeto; (2) propor UMA mudança em `train.py`; (3) aplicar via diff
(pré-aprovado por arquivo+sessão ou perfil `trusted_workspace`); (4) chamar
`rodar_experimento`; (5) manter/reverter conforme `val_bpb`; repetir até o horário
limite. Cada iteração inteira fica na auditoria.

## 5. Riscos e decisões em aberto

1. **Hardware:** baseline exige GPU NVIDIA; forks existem para macOS/AMD/Windows e o
   README dá o guia de calibração para máquinas pequenas (TinyStories, `DEPTH` 4,
   `vocab_size` menor). Decidir o alvo mínimo antes de empacotar.
2. **Fadiga × autonomia:** aprovação por diff a cada edição inviabiliza o modo
   noturno; a pré-aprovação por arquivo+sessão (F13 §16.3) ou o perfil de permissão
   do projeto precisam cobrir esse caso — bom teste de estresse para o desenho.
3. **Timeout:** 420 s cobre treino + compilação? Validar; o teto do manifesto é 3600 s.
4. **Escopo do wrapper:** o subprocess herda `workspace_write` — o wrapper deve ser
   auditável e minimalista (treina, loga, sai). O diff de `train.py` é do agente, não
   da tool.

## 6. Próximo passo

Quando a F13 Fase 2 entregar `tools.run` no bridge: montar o pacote em
`docs/examples/applets/` (ou repositório próprio), começando pela face applet
somente-leitura sobre um `experiments.jsonl` de exemplo — funciona já com o bridge da
Fase 1 e vira o segundo applet de demonstração.
