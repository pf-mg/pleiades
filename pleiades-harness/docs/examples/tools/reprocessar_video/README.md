# reprocessar_video — ferramenta de exemplo (F7)

Reprocessa vídeos do workspace usando o `HandBrakeCLI`, seguindo o protocolo
subprocess stdin JSON do motor de ferramentas do harness
(`feature-f7-ferramentas.md`, §2). Recursos:

- **Formato:** mp4 ou mkv (H.264/x264) e webm (VP9, mais lento);
- **Resolução:** limita a 1080p/720p/480p preservando a proporção, ou mantém a original;
- **Crop:** recorte de bordas em pixels (topo/base/esquerda/direita); sem o parâmetro,
  o autocrop do HandBrake é desativado para saída previsível;
- **Trim:** corta início e fim via `inicio_segundos`/`fim_segundos`;
- **Qualidade:** alta/media/baixa (mapeada para o fator RF/CQ adequado a cada encoder).

Usa timeout de 1 h (`timeout_seconds: 3600`) — reencode de vídeos longos é demorado.

## Instalação

View "Skills & Ferramentas" → aba Ferramentas → "Instalar ferramenta…" →
pasta local → apontar para este diretório.

## Requisitos

- `python3` e `HandBrakeCLI` no PATH (`brew install handbrake` — a fórmula instala
  só a CLI, sem o app gráfico).

## Parâmetros

| Parâmetro         | Padrão                        | Descrição |
|-------------------|-------------------------------|-----------|
| `entrada`         | (obrigatório)                 | Vídeo de origem, relativo ao workspace |
| `saida`           | `<entrada>_reprocessado.<fmt>`| Arquivo de saída, relativo ao workspace |
| `formato`         | `mp4`                         | `mp4`, `mkv` ou `webm` |
| `resolucao`       | `manter`                      | `manter`, `1080p`, `720p` ou `480p` |
| `qualidade`       | `media`                       | `alta`, `media` ou `baixa` |
| `crop`            | sem recorte                   | `{topo, base, esquerda, direita}` em pixels |
| `inicio_segundos` | `0`                           | Trim: descarta antes deste instante |
| `fim_segundos`    | até o final                   | Trim: descarta depois deste instante |

## Teste manual (fora do harness)

```sh
echo '{"arguments":{"entrada":"video.mp4","resolucao":"480p","inicio_segundos":2,"fim_segundos":10},"workspace_root":"/tmp/ws"}' | python3 run.py
```
