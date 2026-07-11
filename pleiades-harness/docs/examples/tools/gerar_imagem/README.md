# gerar_imagem — geração de imagens via OpenRouter (Nano Banana 2)

Ferramenta F7 que gera uma imagem a partir de um prompt textual usando o modelo
**Nano Banana 2** (`google/gemini-3-pro-image-preview`) via OpenRouter, grava o PNG
em `generated/` no workspace do projeto e exibe a imagem na conversa (ImageCard).

## Requisitos

- **Chave do OpenRouter configurada em Ajustes.** O harness repassa a chave à
  ferramenta via env `PLEIADES_OPENROUTER_API_KEY` (nunca fica hardcoded aqui).
- `python3` no PATH (somente stdlib — sem dependências pip).

## Instalação

Instale a pasta desta ferramenta pela UI de ferramentas do harness (F7), como
qualquer pacote local, e habilite-a na conversa/persona desejada.

## Comportamento

1. Valida os argumentos (`prompt` obrigatório; `nome_arquivo` opcional).
2. Preflight implícito em uma única chamada: sem chave → mensagem pedindo
   configuração; falha de rede → offline; 401 → chave recusada; 402 → sem
   créditos; 404 → modelo indisponível. Todos retornam `model_text` explicativo
   (exit 0), para o modelo do turno responder ao usuário com contexto.
3. Sucesso: salva `generated/img-<timestamp>-<slug>.png` e retorna o envelope
   `{ model_text, artifact }` — o artefato `kind: "image"` vira um card na
   conversa com a imagem, botões de copiar/baixar e o prompt usado (transparência).

## Trocar o modelo

Edite a constante `MODEL` no topo de `run.py` (ex.:
`google/gemini-2.5-flash-image` para o Nano Banana 1). O restante é agnóstico ao
modelo, desde que o provedor retorne a imagem no formato de saída de imagens do
OpenRouter (`choices[0].message.images[].image_url.url` como data URL).
