# Especificação — Pi embutido no PLEIADES Harness

**Status:** Implementada e **canônica** — esta é a única cópia da spec desde 2026-07-25
(a de `docs/embedded-pi-spec.md` era uma duplicata defasada e virou um redirecionamento).
O Pi embutido está em produção: resolução determinística em `main/piRuntime.ts`, diretório
de configuração isolado via `PI_CODING_AGENT_DIR`, login OAuth no terminal embutido
(`main/piLoginTerminal.ts`), atualização em `main/piUpdater.ts` e execução agêntica sob
`--print --mode json --session-dir`.
**Data:** 2026-06-28 (status revisado em 2026-07-25)
**Escopo:** `pleiades-harness` (app Electron desktop)
**Documentos relacionados:** `docs/desktop-harness-requirements-v3b.md`, código atual em `apps/desktop/src/main/piHarness.ts`

---

## 1. Pergunta central — é possível?

**Sim, é totalmente viável.** O `pi` que o harness usa hoje é o pacote npm
[`@earendil-works/pi-coding-agent`](https://www.npmjs.com/package/@earendil-works/pi-coding-agent),
um CLI **100% Node/ESM** cujo binário (`pi`) é apenas um atalho para `dist/cli.js`.
Não há dependência de Python, nem de toolchain nativa de compilação no momento da
execução (as poucas dependências nativas — `photon-node` (WASM), `undici` — já vêm
pré-compiladas no pacote).

Confirmação no ambiente atual:

```
which pi  → ~/.nvm/versions/node/v22.20.0/bin/pi
pi --version → 0.80.10
realpath → .../@earendil-works/pi-coding-agent/dist/cli.js
package.json: { "type": "module", "bin": { "pi": "dist/cli.js" }, "main": "./dist/index.js" }
```

Como o Electron **já embute um runtime Node completo**, o app pode executar o
`dist/cli.js` do Pi diretamente, sem nenhum `pi` global no `PATH` e sem o usuário
precisar instalar Node ou rodar `npm i -g`. Isso elimina a dependência frágil de hoje
(busca o binário em diretórios do nvm / Homebrew — ver `piHarness.ts:645-688`).

### ⚠️ Restrição crítica de runtime (verificada na implementação)

O Pi 0.80.x declara `engines.node >= 22.19.0` e, na prática, **falha em Node 20** com
`TypeError: webidl.util.markAsUncloneable is not a function` (undici 8.x usa APIs de
Node 22+). O Electron 31 (usado na v0) embute **Node 20.18** → o Pi embutido **não roda**.

**Solução adotada:** bump do Electron para **43.3.0** (embute **Node 24.18.1**). Mapa de
versões verificado no runtime empacotado:

| Electron | Node embutido |
|---|---|
| 31 (v0) | 20.18.0 ❌ |
| 36 | 22.19.0 ✅ (mínimo) |
| 38 | 22.22.0 ✅ |
| **43.3 (adotado)** | **24.18.1 ✅** |

Validação: `ELECTRON_RUN_AS_NODE=1 electron <pi>/dist/cli.js --version` → `0.80.10` sob
Electron 43.3; o mesmo comando falha sob Electron 31.

### O que muda conceitualmente

| Hoje (v0) | Proposta (embutido) |
|---|---|
| `pi` precisa estar instalado no SO/PATH do usuário | Pi vem dentro do app; nada a instalar |
| Resolução por heurística de PATH (nvm, brew, win) | Caminho determinístico dentro do bundle |
| Versão do Pi = o que o usuário tiver | Versão do Pi = a que o app foi testado/fixado |
| `spawn('pi', …)` usando Node do sistema | `spawn(electronExe, [cli.js, …], { ELECTRON_RUN_AS_NODE: 1 })` |

---

## 2. Estratégias de embutimento (escolher uma)

### Opção A — Bundle do pacote npm + Node do Electron *(recomendada)*

Adicionar `@earendil-works/pi-coding-agent` como **dependência de produção** do app
desktop e empacotá-lo como recurso. Em runtime, executar:

```
spawn(process.execPath, [piCliJsPath, ...args], {
  env: { ...env, ELECTRON_RUN_AS_NODE: '1' }
})
```

`ELECTRON_RUN_AS_NODE=1` faz o executável do Electron se comportar como `node` puro,
rodando o `cli.js`. Sem Node do sistema, sem `pi` no PATH.

- **Prós:** cross-platform “de graça” (um único artefato JS roda em mac/win/linux);
  atualizar o Pi = bump de versão no `package.json`; mantém toda a interface de CLI/JSON
  que `piHarness.ts` já fala.
- **Contras:** precisa garantir que `node_modules` do Pi **não** seja “asar-empacotado”
  de forma a quebrar caminhos de WASM/assets (resolver com `asarUnpack` — ver §5);
  tamanho (~170 MB com `node_modules`, ver §7).

### Opção B — Binário standalone compilado (bun)

O próprio repositório do Pi tem um alvo `build:binary` que usa
`bun build --compile` para gerar um único executável `dist/pi` por plataforma.
Poderíamos baixar/empacotar esse binário por SO.

- **Prós:** menor superfície (um executável, sem `node_modules`), startup rápido.
- **Contras:** precisa de **um binário por plataforma/arquitetura** (darwin-arm64,
  darwin-x64, win-x64, linux-x64); o app vira multi-artefato; depende do upstream
  publicar/permitir esses binários; assinatura/notarização no macOS de um binário
  de terceiros é mais trabalhosa.

### Opção C — Sidecar Node empacotado

Empacotar um Node runtime próprio (ex.: via `pkg`/`nexe`/`node-sea`) + o `cli.js`.
Redundante com a Opção A, já que o Electron já traz Node. **Não recomendada.**

> **Decisão recomendada:** **Opção A.** Mantém a arquitetura subprocess+JSON atual,
> é cross-platform com um só artefato e a migração do código existente é mínima.

---

## 2.5. Isolamento de skills/plugins (independência da máquina)

Definir `PI_CODING_AGENT_DIR` isola tools/prompts/sessions/themes/extensions/**skills** do
Pi (todos derivam de `getAgentDir()` em `dist/config.js`; o Pi lê skills de usuário só de
`agentDir/skills` e `cwd/.pi/skills` — **nunca** do `~/.agents/skills` global da máquina).

Porém o *harness* tinha sua própria descoberta de skills que **vazava** estado da máquina:
`json-store.ts` varria `~/.agents/skills` (global) e instalava em `~/.pleiades/skills`,
que **não** é onde o Pi embarcado lê. Corrigido (implementado):

- `embeddedPiSkillsDir()` = `~/.pleiades/pi-home/agent/skills` (= `PI_CODING_AGENT_DIR/skills`).
  O harness instala/lista/remove skills **aí** — mesmo lugar que o Pi carrega.
- `listSkillPackages()` varre **apenas** o dir isolado → nada da máquina aparece nem roda.
- Importação explícita (decisão do usuário): `listImportableSkills()` mostra o que existe em
  `~/.agents/skills` e `importSkill(name)` copia para o dir isolado. UI: botão
  “Importar da máquina…” em `SkillsPanel` (`Panels.tsx`). A cópia grava
  `~/.agents/skills/<nome>` como origem, então reimportar depois (quando o instalador da
  skill regrava lá) é o botão **Atualizar** do card — o isolamento continua igual, porque
  a reimportação é a mesma decisão explícita, repetida.
- Verificado por teste de FS com `HOME` temporário: skill global não vaza para a lista
  instalada; aparece como importável; após importar, vai para o dir isolado.

Camadas tocadas: `contracts` (`ImportableSkill`, 2 métodos), `json-store.ts`, store
in-memory (`index.ts`), `realBackend.ts`, `shared/backend.ts` (mock), `main/index.ts`
(allowlist IPC), `client.ts`, `store.tsx`, `Panels.tsx`.

## 2.6. Login em provedores/subscrições (planejado — “Ambos”)

Achados sobre a superfície de auth do Pi 0.80.x:

- **Chaves de API (B1 — IMPLEMENTADO)** gravadas no `auth.json` isolado no formato
  `{ "<provider>": { "type": "api_key", "key": "…" } }`. `piRuntime.ts` agora expõe
  `setProviderKey(providerId, key)` / `isProviderKeyConfigured` / `configuredProviderKeys`;
  `setOpenRouterKey` virou um wrapper. A lista curada de provedores está em `contracts`
  (`PROVIDER_KEY_OPTIONS`, ids validados contra a tabela `env-api-keys` do pi-ai:
  anthropic, openai, google, openrouter, xai, groq, mistral, deepseek, together,
  fireworks, cerebras). UI: seção “Provedores de IA — chaves de API” em `Panels.tsx`
  (`ProviderKeysSection`/`ProviderKeyRow`), uma linha por provedor (write-only, status
  “configurada/ não configurada”, botão Remover). `AppSettings` ganhou
  `providerKeysConfigured: Record<string,boolean>`. IPC: `setProviderKey`. Verificado no
  preview web: salvar a chave do Anthropic marca só aquela linha como configurada.
- **OAuth / subscrições (B2 inicial — IMPLEMENTADO: terminal embarcado).** O Pi não expõe
  `pi login` não-interativo; o `/login` OAuth só existe no TUI (raw mode). Solução inicial:
  rodar o Pi embarcado **interativamente dentro de um PTY** e exibi-lo num terminal xterm.js
  embutido no Pleiades. O usuário digita `/login`, escolhe assinatura/provedor, o navegador
  do SO abre para OAuth e o Pi grava o token no `auth.json` isolado (`PI_CODING_AGENT_DIR`).
  - Main: `piLoginTerminal.ts` (node-pty) + IPC `pleiades:pty-*`; reusa `resolvePiRuntime()`.
  - Preload: bridge `pleiades.pty` (start/input/resize/kill/onData/onExit).
  - Renderer: `LoginTerminal.tsx` (xterm.js + addon-fit), aberto por “Abrir terminal de
    login” em Settings (só no shell Electron, via `isElectron`).
  - **node-pty** é nativo mas usa prebuilds N-API (estável entre Node/Electron — não precisa
    rebuild). Empacotamento: `asarUnpack` de node-pty + hook `afterPack.cjs` que restaura o
    bit de execução do `spawn-helper` (npm às vezes o remove → `posix_spawnp failed`).
  - De-risk verificado: `ELECTRON_RUN_AS_NODE=1 electron cli.js` num PTY mostra a TUI e o
    `/login` exibe o seletor (“Use a subscription / Use an API key”) usando o dir isolado.
  - Automação completa (sem terminal) continua como entrega futura (driblar `--mode rpc` ou
    capturar o token programaticamente).

---

## 3. Resolução do caminho do Pi (núcleo da mudança)

Hoje, `piHarness.ts` descobre o Pi com `piCandidates()` + `augmentedPath()`
(`piHarness.ts:645-706`). Substituir por uma resolução determinística com fallback.

Novo módulo: `apps/desktop/src/main/piRuntime.ts`

```ts
import { app } from 'electron';
import { join } from 'node:path';
import { existsSync } from 'node:fs';

export interface PiRuntime {
  /** Executável a chamar (process.execPath do Electron no modo embutido). */
  command: string;
  /** Args fixos antes dos args do Pi (o caminho do cli.js). */
  prefixArgs: string[];
  /** Variáveis de ambiente a injetar (ELECTRON_RUN_AS_NODE, etc.). */
  env: NodeJS.ProcessEnv;
  /** Origem resolvida, para diagnóstico/UI. */
  source: 'embedded' | 'system';
}

export function resolvePiRuntime(): PiRuntime {
  const embedded = embeddedPiCliPath();
  if (embedded) {
    return {
      command: process.execPath,
      prefixArgs: [embedded],
      env: { ELECTRON_RUN_AS_NODE: '1', PI_NO_UPDATE_CHECK: '1' },
      source: 'embedded',
    };
  }
  // Fallback opcional para o pi de sistema (comportamento legado).
  return { command: 'pi', prefixArgs: [], env: {}, source: 'system' };
}

function embeddedPiCliPath(): string | null {
  // Em produção empacotada, os recursos não-asar ficam em process.resourcesPath.
  const candidates = [
    join(process.resourcesPath ?? '', 'pi', 'dist', 'cli.js'),                 // prod (asarUnpack/extraResources)
    join(app.getAppPath(), 'node_modules', '@earendil-works', 'pi-coding-agent', 'dist', 'cli.js'),
    // dev (rodando do repo)
    join(app.getAppPath(), '..', '..', 'node_modules', '@earendil-works', 'pi-coding-agent', 'dist', 'cli.js'),
  ];
  return candidates.find((p) => p && existsSync(p)) ?? null;
}
```

### Alterações em `piHarness.ts`

1. **Construtor / estado:** receber/armazenar um `PiRuntime` em vez de `piCommand: string`.
2. **`available()`** (`piHarness.ts:53`): em modo embutido, *pular a varredura de PATH*.
   Validar chamando `--version` via `runPi(['--version'])`. Como o arquivo está no
   bundle, `available()` deve ser quase sempre `true`; manter o `--version` apenas como
   sanity-check (detecta runtime quebrado).
3. **`run()`** (`piHarness.ts:114`) e **`listProviderModels()`** (`piHarness.ts:82`):
   trocar `spawn(command, args, …)` / `run(command, [...])` por um helper único:

   ```ts
   private spawnPi(args: string[], opts: SpawnOpts) {
     const rt = this.runtime;
     return spawn(rt.command, [...rt.prefixArgs, ...args], {
       ...opts,
       env: { ...process.env, ...rt.env, ...opts.env },
     });
   }
   ```

4. **Remover** `piCandidates`, `executableNames`, `nodeManagerBinDirs`,
   `unixNvmBinDirs`, `windowsNodeBinDirs`, `platformBasePaths`, `augmentedPath`
   (`piHarness.ts:640-706`) — ou movê-los para um modo legado atrás de um flag.
   Atenção: `augmentedPath()` ainda é usado por `listOllamaChatModels()`
   (`piHarness.ts:419`) para achar o binário `ollama`; **manter** uma versão para o
   Ollama (Ollama continua sendo dependência externa do SO — ver §8).
5. **`commandLabel()`** (`piHarness.ts:74`): retornar algo como
   `Pi embutido v0.80.10` lendo a versão do `package.json` empacotado, melhorando a UI
   de status (`realBackend.ts:243`).

---

## 4. `configDir` e isolamento de estado

O Pi usa `~/.pi` (campo `piConfig.configDir: ".pi"` no `package.json` do Pi). O harness
já escreve `~/.pi/agent/models.json` em `ensureOllamaProvider()` (`piHarness.ts:383`).

Decisões necessárias:

- **Manter `~/.pi` global** (compatível com um eventual `pi` de sistema do usuário), **ou**
- **Isolar** o estado do Pi embutido em `~/.pleiades/pi-home/.pi`, exportando
  `PI_CONFIG_DIR` (ou equivalente — confirmar a env var suportada pelo Pi 0.80.x;
  caso não exista, definir `HOME`/`USERPROFILE` apontando para um diretório dedicado
  ao spawnar).

> **Recomendação:** isolar (`~/.pleiades/pi-home`). Evita que o app sobrescreva a
> config pessoal do usuário e torna a versão do Pi totalmente determinística. Ajustar
> `ensureOllamaProvider()` para escrever em `piConfigDir()/agent/models.json` em vez de
> `homedir()/.pi/...`. As sessões já são isoladas em `~/.pleiades/pi-sessions/<id>`
> (`piHarness.ts:353`) — manter.

Verificar (TODO de implementação) qual variável o Pi 0.80.x respeita para o config dir:
`pi --help` / `dist/cli.js --help` e a doc embarcada em `dist/docs`.

---

## 5. Empacotamento (packaging)

Hoje o app só roda `electron-vite build` (`apps/desktop/package.json:9`) — **não há**
`electron-builder`/`electron-forge` configurado. Para distribuir com o Pi embutido,
introduzir um empacotador. Recomenda-se **electron-builder**.

Pontos críticos de configuração:

1. **Não comprimir o Pi dentro do asar.** O Pi carrega assets em disco (WASM
   `photon_rs_bg.wasm`, templates HTML, temas `.json`, PNGs — ver `copy-binary-assets`
   no `package.json` do Pi) e usa `jiti`/`glob`/`proper-lockfile`, que se comportam mal
   dentro do asar. Usar:

   ```jsonc
   // electron-builder config
   {
     "asar": true,
     "asarUnpack": ["node_modules/@earendil-works/**"],
     // OU manter fora do app inteiramente:
     "extraResources": [
       { "from": "node_modules/@earendil-works/pi-coding-agent",
         "to": "pi", "filter": ["dist/**", "package.json"] }
     ]
   }
   ```

   `extraResources` (copiando só `dist/**` + `package.json`) é mais previsível e bate com
   o primeiro candidato de caminho em §3 (`process.resourcesPath/pi/dist/cli.js`).

2. **Reduzir tamanho:** publicar só `dist/**` do Pi e suas deps de runtime. As deps do
   Pi (`@earendil-works/pi-agent-core`, `pi-ai`, `pi-tui`, `undici`, etc.) precisam ir
   junto — confirmar se o `dist` é auto-contido (bundle) ou se depende de
   `node_modules`. Pelo `npm-shrinkwrap.json` presente, **depende de node_modules**;
   então `extraResources` deve incluir o `node_modules` do Pi (ou usar `asarUnpack` do
   pacote inteiro, que já arrasta as deps).

3. **macOS:** assinar e notarizar. Arquivos `.js`/`.wasm` dentro de `extraResources`
   herdam a assinatura do app; um binário bun (Opção B) exigiria assinatura separada.

4. **Build de dev:** em `npm run dev` (electron-vite), o Pi é resolvido via
   `node_modules` do monorepo (terceiro candidato em §3). Garantir que o pacote esteja
   instalado como dependência real (não só global).

---

### 5.1. Configuração efetivamente adotada (electron-builder 25)

Implementado em `apps/desktop/electron-builder.yml` + scripts `package` / `package:dir`.
Achados práticos:

- **Pi é auto-contido.** O `npm-shrinkwrap.json` do Pi faz seu `node_modules` ser
  instalado *nested* (≈86 pacotes, incluindo `undici` e o WASM do `photon-node`).
  Por isso copiamos o pacote **inteiro** via `extraResources` (`from:
  ../../node_modules/@earendil-works/pi-coding-agent`, `to: pi`), filtrando
  `*.map`, `examples/`, `docs/`, `README/CHANGELOG` → ~126 MB (de 172 MB).
- **`electronVersion` precisa ser fixado no YAML.** No monorepo o Electron fica hoisted
  na raiz do workspace e o electron-builder não consegue inferir a versão a partir de um
  range; sem `electronVersion: 43.3.0` o build falha com *“Cannot compute electron
  version”*.
- **`node-pty` no macOS 26:** o `spawn-helper` continua fora do ASAR e com `+x`, mas
  `posix_spawn` rejeita o executável quando o caminho contém `app.asar.unpacked`. O
  `afterPack.cjs` copia o helper para `Resources/node-pty-spawn-helper` e ajusta somente
  o `unixTerminal.js` empacotado para usar esse caminho. O módulo permanece na versão
  estável e o código-fonte instalado no workspace não é alterado.
- **O main bundle só requer `electron`** (electron-vite externaliza apenas isso; os
  pacotes `@pleiades/*` são embutidos via alias). Logo `files: [out/**, package.json]`
  basta — não é preciso arrastar `node_modules` do app para dentro do asar.
- **Validação em build real:** `release/.../PLEIADES LeIA Hub.app/Contents/Resources/pi/dist/cli.js`
  existe e `ELECTRON_RUN_AS_NODE=1 <app>/Contents/MacOS/PLEIADES\ LeIA\ Hub <cli.js> --version`
  → `0.80.10`. Confirma o candidato `process.resourcesPath/pi/dist/cli.js` do piRuntime.

## 6. Dependência no `package.json`

Em `apps/desktop/package.json`, adicionar:

```jsonc
"dependencies": {
  "@earendil-works/pi-coding-agent": "0.80.10"   // pinado (sem ^) p/ determinismo
}
```

- **Pinar a versão exata** (sem `^`) — a interface de CLI/JSON que `handlePiJsonLine`
  consome (`piHarness.ts:501-612`) é acoplada à versão; um bump deve ser deliberado e
  testado.
- `externalizeDepsPlugin()` (`electron.vite.config.ts`) já mantém deps fora do bundle do
  main — bom, pois não queremos que o Vite tente empacotar o Pi.
- Adicionar teste de fumaça no CI: após `npm ci`, rodar
  `electron … cli.js --version` via `ELECTRON_RUN_AS_NODE` e comparar com a versão
  pinada (detecta drift e bundle quebrado).

---

## 7. Impacto de tamanho

- Pacote do Pi instalado: **~172 MB** (sendo ~158 MB de `node_modules`).
- Mitigações:
  - `extraResources` filtrando para `dist/**` + deps de runtime efetivamente usadas.
  - Avaliar a Opção B (binário bun) se o tamanho do instalador for crítico — troca
    tamanho por complexidade multi-plataforma.
  - `npm prune --production` / `--omit=dev` no `node_modules` do Pi antes de empacotar.
- Documentar o tamanho final esperado do instalador após a primeira build real.

---

## 8. Fora de escopo desta mudança (mas relacionado)

- **Ollama continua externo.** `ensureOllamaProvider()` e `listOllamaChatModels()`
  (`piHarness.ts:374-429`) dependem do binário `ollama` no PATH do SO. Embutir o Pi
  **não** embute modelos locais. Manter a lógica de PATH **apenas** para o Ollama
  (preservar `augmentedPath()` restrito a esse uso). Embutir/baixar Ollama é um épico
  separado.
- **Provedores autenticados do Pi** (`pi_authenticated_provider`,
  ex.: `openai-codex/*`) seguem exigindo credenciais/login do Pi. Definir onde essas
  credenciais ficam (no `PI_CONFIG_DIR` isolado de §4) e como o usuário faz login
  (provável `pi` em modo interativo — pode exigir expor um fluxo de auth na UI).
- **Auto-update do Pi:** desabilitar qualquer auto-update do Pi (env
  `PI_NO_UPDATE_CHECK=1` em §3) — a versão é gerenciada pelo app, não pelo Pi.

---

## 9. Plano de implementação (passo a passo)

1. **Dependência:** adicionar `@earendil-works/pi-coding-agent@0.80.10` em
   `apps/desktop/package.json`; `npm install`; verificar resolução no monorepo.
2. **`piRuntime.ts`:** novo módulo com `resolvePiRuntime()` + `embeddedPiCliPath()` (§3).
3. **Refatorar `piHarness.ts`:**
   - injetar `PiRuntime` no construtor (vindo de `realBackend.ts:49`);
   - substituir `spawn`/`run` por `spawnPi()` helper;
   - simplificar `available()` para modo embutido;
   - atualizar `commandLabel()` para reportar versão embutida;
   - remover/legar a varredura de PATH do Pi; preservar `augmentedPath()` só p/ Ollama.
4. **Config dir isolado (§4):** introduzir `piConfigDir()`; injetar env ao spawnar;
   migrar `ensureOllamaProvider()` para escrever lá. Confirmar a env var correta no
   Pi 0.80.x.
5. **Packaging (§5):** adicionar `electron-builder` (+ config `extraResources`/`asarUnpack`);
   script `dist` no `package.json`; ajustar candidatos de caminho conforme o layout real.
6. **Status/UX (`realBackend.ts:228-256`):** quando `source==='embedded'`, mostrar
   “Pi embutido vX.Y.Z” em vez de “Pi não encontrado no PATH”. O estado `unavailable`
   passa a indicar runtime quebrado, não ausência de instalação.
7. **Testes:**
   - smoke `--version` via Electron Node (CI, §6);
   - `--list-models` retorna tabela parseável (`parsePiModelTable`, `piHarness.ts:436`);
   - turno agêntico end-to-end num projeto temporário, validando os eventos JSON
     (`handlePiJsonLine`) em build empacotada (não só em dev).
8. **Docs/onboarding:** atualizar README do harness — remover instrução de instalar `pi`;
   manter apenas Ollama como pré-requisito externo (até §8 evoluir).

---

## 10. Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Assets/WASM do Pi não carregam dentro do asar | `extraResources` (fora do asar) + teste em build empacotada |
| Versão do Pi muda o formato de eventos JSON | Versão **pinada** + testes de parsing + bump deliberado |
| `ELECTRON_RUN_AS_NODE` não disponível/bloqueado | Fallback Opção B (binário bun) ou sidecar Node |
| Tamanho do instalador | Filtrar `dist/**`, `--omit=dev`, avaliar Opção B |
| Credenciais de provedores do Pi | Isolar em `PI_CONFIG_DIR`; definir fluxo de login na UI (épico à parte) |
| Notarização macOS de arquivos de terceiros | `extraResources` herda assinatura do app; validar no pipeline de release |

---

## 11. Resumo executivo

Embutir o Pi é viável e de baixo risco arquitetural porque o Pi já é um CLI Node ESM e
o Electron já carrega um runtime Node. A mudança central é trocar a **descoberta do `pi`
no PATH** por um **caminho determinístico dentro do bundle**, executado via
`ELECTRON_RUN_AS_NODE`. O grosso do trabalho está em **packaging** (não comprimir assets
do Pi no asar) e em **isolar o config dir**. Toda a camada de tradução de eventos
(`piHarness.ts`) permanece praticamente intacta, pois a interface CLI/JSON do Pi não
muda — apenas *como* o processo é iniciado.
