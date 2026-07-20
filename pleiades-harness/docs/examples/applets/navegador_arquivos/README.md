# Navegador de arquivos — applet de exemplo (F13)

Exemplo de **applet governado**: um pacote de ferramenta com só a face visual
(sem `execution`), que navega pelos arquivos do workspace, mostra o conteúdo dos
arquivos de texto, **renderiza Markdown** (com toggle para a fonte), **exibe imagens
e vídeos, toca áudio** e grava **anotações por arquivo** — passando pelo gate de
escrita do harness. Serve como documentação viva de "como escrever um applet".

## Como instalar e abrir

1. No app desktop: **Skills & Ferramentas** (painel lateral) → aba **Ferramentas** →
   **Instalar ferramenta…** → aponte esta pasta (`docs/examples/applets/navegador_arquivos`).
2. Abra um projeto e ative o pacote na aba **Recursos** (seção Ferramentas) da conversa.
3. Clique no ícone de grade (**Applets do projeto**) na barra da conversa → card
   **Navegador de arquivos** → o applet abre na sala de vidro.

## O que este exemplo demonstra

| Conceito | Onde |
|---|---|
| Pacote só-applet (`execution` ausente, bloco `applet` presente) | `tool.json` |
| Permissões declaradas (`workspace_write`; sem rede) | `tool.json` → `permissions` |
| Contexto e capabilities (`window.pleiades.context.get()`) | `applet/index.html`, boot |
| Listagem e leitura do workspace pelo bridge (`workspace.list/read`) | árvore + painel de conteúdo |
| Leitura binária de mídia (`workspace.readBinary` → base64 → `blob:`) para `<img>`, `<video>` e `<audio>` locais | `abrir()` |
| Markdown renderizado com parser próprio que só cria nós DOM (zero `innerHTML`); imagens relativas do `.md` carregadas pelo bridge | `renderMarkdown()` / `mdInline()` |
| Realce de sintaxe próprio (JS/TS, Python, JSON, YAML, XML/HTML), também só com nós DOM | `highlightInto()` |
| PDF renderizado com pdf.js **embarcado no pacote** (`vendor/`, Apache-2.0) — o viewer nativo do Chromium não funciona em sessions particionadas do Electron, e a sala de vidro não tem rede para CDN | `renderPdf()` |
| Storage próprio com quota (`storage.get/set`) — lembra o último arquivo aberto | `abrir()` |
| **Escrita gated** (`workspace.write`): o gate abre FORA da janela do applet; negar → `PERMISSION_DENIED` e nada é gravado; "permitir neste arquivo até fechar" cobre as gravações seguintes | `salvarNota()` |
| Dado do usuário em arquivo do workspace (visível/versionável), não no storage | `anotacoes-do-navegador.md` |
| Tema herdado: variáveis `--pleiades-*` com fallback | bloco `<style>` |
| Renderização segura: `textContent` sempre, nunca `innerHTML` | todo o script |
| Erros estruturados do bridge (`err.code`, ex.: `OUT_OF_WORKSPACE`) | `catch` de `abrir()` |

## Regras da sala de vidro (o que o applet NÃO consegue)

- Rede nenhuma: `fetch`/XHR/WebSocket morrem na CSP e na session.
- Node nenhum: `require`/`process` não existem.
- Disco nenhum: só `workspace.list/read` via bridge, dentro do workspace do projeto,
  com auditoria; `filesystem: none` no manifesto desligaria até isso.
- Escrita só via `workspace.write`, que SEMPRE passa pelo gate do harness (Fase 2);
  inferência e `tools.run` exigem declaração no manifesto — este pacote não declara,
  então `capabilities` chegam fechadas e chamadas falham com `PERMISSION_DENIED`.

Spec completa: `docs/feature-f13-applets-governados.md`.
