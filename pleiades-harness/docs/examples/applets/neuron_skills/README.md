# Neuron Skills — applet de exemplo (F15, Fase 0)

Pacote governado de **duas faces** (F13 §3.1) que importa os "AI Skill of the Day" da
newsletter [The Neuron](https://www.theneurondaily.com/) e transforma os prompts em
material reutilizável. Porte do projeto Python `neuron-skills-browser` para dentro do
harness — ver `docs/feature-f15-applet-neuron-skills.md`.

- **Face tool `neuron_sync`** (`run.mjs`, Node puro, sem dependências): grava o acervo
  em `neuron-skills/` no workspace a partir de duas fontes possíveis. **Sem rede** —
  o sync direto via Gmail API é a Fase 1 da F15 (OAuth, questão §5).
  - `banco_sqlite`: um `skills.db` do neuron-skills-browser copiado para o workspace —
    importa o **acervo completo de uma vez**, com as traduções PT-BR já geradas lá
    (requer Node 22.5+, módulo `node:sqlite`);
  - `pasta_eml`: pasta com `.eml` exportados do Gmail — o parser extrai a seção da
    newsletter (título, resumo, corpo, prompt, link). E-mails que o banco já trouxe
    são deduplicados por data+título.
- **Face applet** (`applet/index.html`): navega o acervo (lista/detalhe + busca),
  dispara o sync via `tools.run`, copia o prompt, traduz EN→PT-BR via `infer`
  (rota do projeto; gravação com gate) e exporta o prompt como JSON no formato de
  importação da Biblioteca de prompts (F2).

## Como usar

1. Instale o pacote por pasta (aba **Recursos** → instalar ferramenta → esta pasta) e
   deixe-o habilitado em Skills & Ferramentas — pacote de duas faces é habilitado como
   unidade (F13 §16.2), então o applet já pode chamar a própria `neuron_sync`.
2. Traga a fonte para o workspace do projeto:
   - **caminho rápido** — copie o `skills.db` do neuron-skills-browser (ex.:
     `data/skills.db`) para o workspace e use esse caminho no campo de fonte; ou
   - exporte e-mails no Gmail (⋮ → **Baixar mensagem**) e salve os `.eml` numa pasta
     do workspace (ex.: `eml/`).
3. Abra o applet (launcher de applets do projeto), informe a fonte e clique
   **Sincronizar** (o campo aceita pasta de `.eml` ou caminho de `.db`).
4. Para levar um prompt à Biblioteca: **Exportar p/ Biblioteca** gera
   `neuron-skills/exports/<id>.pleiades-prompts.json`; importe-o na view **Prompts**.

## Acervo no workspace

```
neuron-skills/
├── index.json                  # cursor/estado + lista (data, título, status de parse)
├── skills/<data>-<slug>.json   # um por e-mail (EN + PT-BR quando traduzido)
└── exports/*.pleiades-prompts.json  # gerados pelo botão "Exportar p/ Biblioteca"
```

Dado do usuário vive em arquivo do workspace (visível, versionável, com gate de
escrita) — o storage chave/valor do applet guarda só preferências (F13 §7.5).

## Parser

Porte simplificado de `neuron_skills/parser.py` (BeautifulSoup → heurísticas por
blocos de texto + regex nos trechos HTML). Calibrado contra e-mails reais com paridade
de título/resumo/prompt no conjunto de referência. A newsletter muda de layout com o
tempo: se um e-mail novo falhar (`parse_status: failed`, título = assunto), ajuste as
heurísticas em `run.mjs` (marcadores de seção/fim, extração de título/prompt) — mesmo
fluxo de calibração do projeto original.

## Segurança

- E-mail é conteúdo **não confiável** (F8): o applet renderiza tudo via `textContent`
  e o HTML bruto nunca é exibido; a tool não acessa rede (`network: false`).
- Escritas (acervo, traduções, exports) passam pelo gate de escrita do harness;
  a tradução usa a inferência governada (gate na 1ª chamada, rota local).
- Templates exportados carregam `origin: 'imported'` — o selo da F2 se aplica.
