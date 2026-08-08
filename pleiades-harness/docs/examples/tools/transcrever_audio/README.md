# transcrever_audio — ferramenta de exemplo (F7)

Transcreve áudio ou vídeo do workspace produzindo **legenda com marcação de tempo**
(SRT, VTT, JSON ou texto puro). O modelo Whisper roda **localmente**: nenhum áudio sai
da máquina, e depois do primeiro uso a ferramenta funciona offline.

Instalação: view "Skills & Ferramentas" → aba Ferramentas → "Instalar ferramenta…" →
pasta local → apontar para este diretório.

## Requisitos

| Item | macOS (Apple Silicon) | Windows / Linux |
|---|---|---|
| ffmpeg | `brew install ffmpeg` | `winget install Gyan.FFmpeg` / `apt install ffmpeg` |
| backend | `pip install mlx-whisper` (GPU via Metal) | `pip install faster-whisper` (CUDA se houver NVIDIA; senão CPU) |

A escolha do backend é automática: Apple Silicon usa `mlx-whisper`, o resto usa
`faster-whisper`. Os dois consomem o mesmo modelo e devolvem segmentos com `start`/`end`;
a formatação de SRT/VTT é feita pela própria ferramenta, para que a legenda saia idêntica
em qualquer plataforma.

O backend **precisa estar instalado no mesmo Python que o harness executa**. Se estiver
faltando, a ferramenta devolve um erro com o caminho do interpretador usado
(`python_usado`) para você instalar no lugar certo — ela nunca falha em silêncio.

> **Windows ainda não roda.** O manifesto declara `python3`, e o motor invoca esse nome;
> a instalação padrão do python.org cria `python.exe` e `py.exe`, não `python3.exe`. O
> suporte é uma correção pendente no harness, registrada no `TODOS.md` da raiz, e afeta
> todas as ferramentas Python de exemplo — não só esta. Na plataforma Windows a mensagem
> de erro explica exatamente isso.

O modelo (~1,6 GB no `turbo`) é baixado uma vez para o cache do HuggingFace. Como o
manifesto declara `network: false`, o primeiro download deve ser feito fora do harness;
se o cache estiver vazio a ferramenta devolve o comando exato para popular.

## Parâmetros

- `arquivo` (obrigatório) — caminho relativo ao workspace. Qualquer formato que o ffmpeg
  leia: mp3, m4a, wav, ogg, opus, mp4, mov, mkv.
- `idioma` — padrão `pt`. Use `auto` só quando o idioma for mesmo desconhecido; fixar o
  idioma é mais preciso.
- `formato` — `srt` (padrão), `vtt`, `json` (segmentos brutos) ou `txt` (sem tempos).
- `granularidade` — `segmento` (uma legenda por frase, padrão) ou `palavra` (uma legenda
  por palavra: karaokê, ou localizar um termo exato na gravação).
- `modelo` — `turbo` (padrão, large-v3-turbo) ou `large-v3` (mais preciso em áudio
  ruidoso, sotaque forte, números e siglas; bem mais lento).
- `destino` — pasta de saída; padrão é a pasta do arquivo de entrada.
- `initial_prompt` — nomes próprios, jargão e siglas da gravação, como pista de grafia.

O `initial_prompt` faz diferença real. No áudio de teste, sem ele o modelo escreve
"Playades"; com `initial_prompt: "PLEIADES"`, escreve **PLEIADES**.

## Retorno

```json
{
  "arquivo": "audio/entrevista.srt",
  "formato": "srt",
  "granularidade": "segmento",
  "backend": "mlx-whisper",
  "modelo": "mlx-community/whisper-large-v3-turbo",
  "idioma_detectado": "pt",
  "n_segmentos": 2,
  "duracao_audio_s": 9.04,
  "tempo_processamento_s": 1.8,
  "trecho_inicial": "Bom dia! Esta é uma gravação de teste..."
}
```

O `trecho_inicial` deixa o modelo comentar a transcrição sem precisar reler o arquivo
gerado; `backend` e `tempo_processamento_s` permitem avisar o usuário sobre a
performance da máquina dele.

## Desempenho

Gravação longa demora, e o quanto depende muito da máquina — o `timeout` do manifesto é
de 1 hora justamente por isso. Num MacBook Pro M4 Max, `turbo` transcreve cerca de uma
hora de áudio em poucos minutos. Numa máquina Windows sem GPU NVIDIA, `faster-whisper`
em CPU fica perto de tempo real. Vale avisar o usuário antes de começar.

`granularidade: palavra` deixa a transcrição mais lenta e produz muito mais cues.
