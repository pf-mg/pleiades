# Spike F13 Fase 0 — host de applets ("sala de vidro")

**Status:** implementado — aguardando validação manual no desktop (roteiro no §3)
**Data:** 2026-07-13
**Spec:** `feature-f13-applets-governados.md` §6 (host), §14 Fase 0

## 1. O que o spike implementa

| Peça | Arquivo | O que prova |
|---|---|---|
| Protocolo `pleiades-applet://` | `src/main/appletProtocol.ts` (puro) + `src/main/appletHost.ts` | serve **só** arquivos da pasta do applet registrado; traversal/absoluto/encoding → 404; CSP injetada em todo HTML |
| Webview sandboxed | `appletHost.ts` → `openAppletWindow` | `sandbox: true`, `contextIsolation: true`, sem Node, session própria por applet (`applet:<id>`, in-memory) que **cancela qualquer request** fora do protocolo; navegação e `window.open` negados |
| Preload do bridge | `src/preload/applet.ts` | "burro de propósito": só serializa `context.get()` por IPC; validação toda no main; método desconhecido → erro estruturado (`METHOD_NOT_FOUND`); sender que não é applet → `PERMISSION_DENIED` |
| Tema herdado | `appletHost.ts` (`THEME_VARS`) | host injeta `:root { --pleiades-* }` + `data-theme` conforme tema do SO |
| Applet de teste | `resources/applets/spike-teste/applet/index.html` | roda as checagens (a)–(d) da Fase 0 sozinho e mostra PASS/FAIL na tela |

Testes unitários do boundary: `src/main/appletProtocol.test.ts` (rodam no `npm test`).

Fora do spike (Fases 1+): manifesto `applet` no `tool.json`, galeria/launcher, workspace.*,
`infer`, `tools.run`, `storage`, gates e auditoria.

## 2. Como abrir o applet de teste

Duas formas, no app desktop (`apps/desktop`):

1. **Variável de ambiente** — abre sozinho ao iniciar:
   ```bash
   PLEIADES_APPLET_SPIKE=1 npm run dev
   ```
2. **Console do DevTools** da janela principal (View → Toggle Developer Tools):
   ```js
   await window.pleiades.openAppletSpike()
   ```

## 3. Roteiro de validação manual (critérios da Fase 0)

Abrindo o applet de teste, a própria página executa e exibe as checagens. Validar:

- [ ] Janela "Applet — spike-teste (spike F13)" abre e renderiza com fundo/cores do tema
      (claro ou escuro conforme o SO).
- [ ] Todas as linhas da tabela terminam em **PASS**, cobrindo:
  - (a) `require` e `process` indefinidos (Node inacessível);
  - (b) `fetch` externo, `fetch` loopback, XHR e WebSocket **bloqueados**;
  - (c) controle: `ok.svg` do próprio pacote **carrega**; path traversal
        (`../..`, `%2e%2e`) e `file://` **bloqueados**;
  - (d) tema herdado presente (`--pleiades-green` e `data-theme` não vazios);
  - (e) `context.get()` responde com `applet`, `project` stub, `theme`, `locale`,
        `capabilities` fechadas (`filesystem: 'none'`, `inference: false`, `tools: []`).
- [ ] O bloco `context.get()` mostra o JSON completo.
- [ ] Extra (DevTools **da janela do applet**): `window.pleiades.context` existe, mas
      `await window.pleiades.context.get.call(null)` funciona e qualquer outro método não
      existe; `fetch('pleiades-applet://spike-teste/../../x')` falha.

**Se alguma linha der FAIL**, anotar qual e me reportar — o resultado do spike confirma
ou ajusta o desenho do §6 da spec antes da Fase 1.

## 4. Decisões/observações do spike (a confirmar na validação)

- Esquema registrado como `standard` + `secure` e `supportsFetchAPI: false` — o `'self'`
  da CSP funciona e fetch para o próprio protocolo fica fora do contrato (applet carrega
  recursos via tags; dados virão pelo bridge nas próximas fases).
- O host da URL (`pleiades-applet://<applet_id>/…`) é o id do applet; ids devem ser
  lowercase (o hostname normaliza) — coerente com a regra `[a-z0-9_]+` da spec.
- Bloqueio de rede em **duas camadas** independentes: CSP (`connect-src 'none'`) e
  `webRequest.onBeforeRequest` da session (cancela tudo que não é o protocolo).
- Janela própria no spike (mais simples de validar); na Fase 1 o mesmo host passa a ser
  embutido na área principal com o chrome de confiança, conforme spec §10 + launcher.

## 5. Fase 1 — estado da implementação (2026-07-13)

Sobre o host validado do spike, a Fase 1 acrescentou:

- **Manifesto:** bloco `applet` no `tool.json` (`AppletManifest` em contracts), `execution`
  opcional quando há face applet, validações do §5 (pelo menos uma face; entry contido;
  `network: true` rejeitado em pacote só-applet; `uses_tools` `[a-z0-9_]+`; quotas em
  `APPLET_LIMITS`). Testes em `packages/contracts/src/tool-manifest.test.ts`.
- **Sessão de uso + bridge de leitura** (`appletHost.ts`): `openApplet`/`closeApplet` no
  `PleiadesClient`; bridge `context.get`, `workspace.list`, `workspace.read` (boundary +
  20 MB), `storage.get/set/keys` (quota do manifesto); capabilities fail-closed
  (inferência e tools fechadas até a Fase 2); auditoria de abertura/fechamento e de
  acessos negados.
- **UI:** launcher (ícone de grade) na barra da conversa quando o projeto tem ≥ 1 applet
  instalado; galeria em overlay com selos e estados esmaecidos; selo `applet` na aba
  Recursos; mock do `preview:web` com galeria demonstrativa.

Pendências deliberadas para as próximas fases: applet embutido na área principal com o
chrome de confiança (hoje abre em janela sandboxed, sem topmost), `workspace.write` com
diff, `infer` com gate, `tools.run`, verificação de hash ao abrir e applets do sistema
(painel de dados / formulário).

## 6. Fase 2 — estado da implementação (2026-07-13)

- **`workspace.write` gated:** nunca grava direto — gate do harness (diálogo modal na
  janela principal, fora do vidro) com estatística de diff; aprovação "uma vez" ou
  "neste arquivo até fechar o applet" (§16.3); boundary-checked; auditoria de gravação
  e de negativa.
- **`infer` governado:** exige bloco `inference` no manifesto; gate de primeira chamada
  da sessão de uso exibindo o propósito declarado; rate limit = menor entre manifesto e
  teto global; rota SEMPRE local (Ollama) no MVP — o applet nunca escolhe modelo/rota;
  auditoria por chamada (rota, modelo, tamanhos, duração).
- **`tools.run`:** interseção `uses_tools` ∩ pacotes habilitados (global + defaults do
  projeto), argumentos required validados, executor com a mesma semântica do shim F7
  (path_arguments boundary-checked, tokens resolvidos na pasta da tool, ambiente
  mínimo, args via stdin, timeout do manifesto); gates da própria tool valem — escrita
  a cada chamada, rede com grant por sessão de uso.

Desvio deliberado (registrado): os gates da Fase 2 usam diálogo nativo do harness em
vez dos cards da conversa — o invariante §8.2.5 (gate fora da webview, em chrome do
app) vale; a unificação visual com a UI de gates da conversa e o diff completo
linha a linha ficam para a Fase 3, junto com o contador de inferência na barra do
applet e o ponto colorido de rota.

## 7. Fase 3 — estado da implementação (2026-07-13)

- **Hash ao abrir (A7):** `openApplet` recomputa o SHA-256 do pacote
  (`hashPackageDir`, o mesmo da instalação F7 Fase 3); divergência → applet não abre,
  erro acionável ("reinstale o pacote") e evento `applet_hash_mismatch` (warning).
- **Selos:** view Skills & Ferramentas mostra `applet` (e `applet (só visual)` para
  pacote sem face tool), além do selo na aba Recursos.
- **Trilha de atividade filtrável:** painel Atividade ganhou escopo "Tudo | Applets"
  (eventos `applet_*`) + filtro de texto livre.
- **Validação por método do bridge:** tabela zod pura (`BRIDGE_ARG_SCHEMAS` em
  `appletProtocol.ts`) aplicada ANTES de qualquer recurso; método fora da tabela →
  `METHOD_NOT_FOUND` (com `hasOwnProperty`, imune a `__proto__`); testes cobrindo
  todos os métodos + `diffStat`.

Fica para depois (registrado): gates unificados com os cards da conversa + diff
completo linha a linha; contador de inferência/ponto de rota num chrome de confiança
próprio (hoje a janela usa o título); applets do sistema (painel de dados F4,
formulário JSON) — Fase 4 junto com export/import F9 e registro F10.
