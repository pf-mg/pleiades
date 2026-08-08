# baixar_video_youtube — ferramenta de exemplo (F7)

Baixa vídeos e playlists do YouTube para o workspace usando o binário `yt-dlp`,
seguindo o protocolo subprocess stdin JSON do motor de ferramentas do harness
(`feature-f7-ferramentas.md`, §2). Ilustra uma ferramenta que:

- executa um binário externo (`yt-dlp`) com progresso enviado a stderr;
- escreve arquivos no workspace (`filesystem: workspace_write`), validando que
  o destino não escapa do workspace;
- usa timeout longo (30 min) para downloads demorados;
- retorna resultado estruturado com a lista de arquivos baixados.

## Instalação

View "Skills & Ferramentas" → aba Ferramentas → "Instalar ferramenta…" →
pasta local → apontar para este diretório.

## Requisitos

- `python3` e `yt-dlp` no PATH (`brew install yt-dlp`);
- `ffmpeg` recomendado (mescla vídeo+áudio em alta qualidade) e obrigatório
  para `formato = audio` (`brew install ffmpeg`).

## Parâmetros

| Parâmetro   | Padrão      | Descrição |
|-------------|-------------|-----------|
| `url`       | (obrigatório) | URL de vídeo ou playlist do YouTube |
| `destino`   | `downloads` | Pasta relativa ao workspace (criada se não existir) |
| `formato`   | `video`     | `video` (mp4) ou `audio` (mp3, requer ffmpeg) |
| `qualidade` | `melhor`    | `melhor`, `1080p`, `720p` ou `480p` |
| `max_itens` | sem limite  | Em playlists, baixa apenas os N primeiros itens (máx. 50) |
| `legendas`  | `false`     | Baixa legendas pt/en como `.srt`, quando existirem |

Playlists são salvas em uma subpasta com o nome da playlist, com itens numerados.

## Teste manual (fora do harness)

```sh
echo '{"arguments":{"url":"https://youtu.be/VIDEO_ID","formato":"audio"},"workspace_root":"/tmp/ws"}' | python3 run.py
```
