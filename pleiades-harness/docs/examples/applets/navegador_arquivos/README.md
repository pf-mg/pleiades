# Navegador de arquivos — applet de exemplo (F13)

Exemplo mínimo de **applet governado**: um pacote de ferramenta com só a face visual
(sem `execution`), que navega pelos arquivos do workspace e mostra o conteúdo dos
arquivos de texto. Serve como documentação viva de "como escrever um applet".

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
| Permissão mínima necessária (`workspace_read`; sem rede, sem escrita) | `tool.json` → `permissions` |
| Contexto e capabilities (`window.pleiades.context.get()`) | `applet/index.html`, boot |
| Listagem e leitura do workspace pelo bridge (`workspace.list/read`) | árvore + painel de conteúdo |
| Storage próprio com quota (`storage.get/set`) — lembra o último arquivo aberto | `abrir()` |
| Tema herdado: variáveis `--pleiades-*` com fallback | bloco `<style>` |
| Renderização segura: `textContent` sempre, nunca `innerHTML` | todo o script |
| Erros estruturados do bridge (`err.code`, ex.: `OUT_OF_WORKSPACE`) | `catch` de `abrir()` |

## Regras da sala de vidro (o que o applet NÃO consegue)

- Rede nenhuma: `fetch`/XHR/WebSocket morrem na CSP e na session.
- Node nenhum: `require`/`process` não existem.
- Disco nenhum: só `workspace.list/read` via bridge, dentro do workspace do projeto,
  com auditoria; `filesystem: none` no manifesto desligaria até isso.
- Escrita, inferência e `tools.run` exigem as fases seguintes da F13 (com gates).

Spec completa: `docs/feature-f13-applets-governados.md`.
