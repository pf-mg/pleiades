# F18 — Atualizações de recursos (runtime Pi e skills)

**Status:** Fase 1 implementada em 2026-08-08. Notas de implementação e divergências da
proposta no §15. Fase 2 (`updateToolPackage`) segue aberta.
**Data:** 2026-08-08
**Ordem de implementação:** consome F7 (ferramentas), F8 (gate de prompt injection) e a
atualização de skill instalada já entregue (`updateSkillPackage`).
**Requisitos relacionados:** RF-015 (origem de skills/ferramentas)
**Documentos relacionados:** `features-overview.md`, `feature-f7-ferramentas.md`,
`feature-f8-prompt-injection.md`, `feature-f9-exportacao-importacao-de-recursos.md`
(pacotes, que **não** são atualizáveis — ver §9), `embedded-pi-spec.md` (runtime Pi)

> O número F18 já havia sido consumido informalmente pelo branch
> `f18-atualizar-skill-instalada`, que entregou `updateSkillPackage` sem documento. Este
> documento adota o número e trata aquela entrega como fase 0.

---

## 1. Motivação

- **As atualizações estão espalhadas e nenhuma delas é descobrível.** O runtime Pi se
  atualiza em Configurações → Sistema (`SettingsPanel.tsx`, `PiRuntimeUpdateSection`); as
  skills, botão a botão, no painel Skills & Ferramentas (`Panels.tsx`, `SkillCard`). Quem
  não sabe que os dois lugares existem não atualiza nada.
- **Não existe "verificar".** Só existe "atualizar". Para o Pi há checagem barata
  (`checkPiUpdate` consulta o registro npm), mas para skill a única forma de saber se algo
  mudou é `updateSkillPackage` materializar a origem inteira em staging e comparar o hash —
  ou seja, descobrir que *nada* mudou custa um clone Git completo. Não dá para construir
  "verificar tudo" sobre isso.
- **O usuário não tem resposta para "estou atualizado?".** Hoje a resposta exige abrir duas
  telas e clicar em N botões, cada um com uma confirmação destrutiva ("a pasta instalada
  será substituída"). O custo de perguntar é alto demais para a pergunta ser feita.
- **O que não atualiza precisa ser dito em voz alta.** Ferramentas não têm caminho de
  atualização nenhum, e o contorno óbvio — remover e reinstalar — apaga configuração e
  segredos silenciosamente (§9). Hoje isso não está escrito em lugar algum.

## 2. Escopo

### Objetivos

1. Uma **checagem barata**, sem baixar pacote, que responda "há atualização?" para o runtime
   Pi e para cada skill instalada, por tipo de origem (pasta, Git, npm).
2. Uma **aba "Atualizações"** em Configurações que agregue o estado de tudo num lugar só, com
   ação por item e ação em lote.
3. **Registrar o commit Git** na instalação/atualização de skill — hoje a origem gravada é
   só `{kind, location}`, o que torna impossível verificar uma origem Git sem cloná-la.
4. Declarar explicitamente, na interface e na documentação, **o que não é atualizável** e o
   que fazer no lugar: ferramentas, pacotes de recursos e o próprio app.

### Não objetivos (nesta feature)

- **Atualização de ferramentas.** Não existe `updateToolPackage` no contrato, e criá-lo é
  trabalho de mesma ordem que esta feature inteira (staging, troca em dois passos,
  preservação de config e segredos). Fica para uma fase 2, e até lá a aba diz isso na cara.
- **Atualização do app.** Não há infraestrutura de distribuição. A aba mostra a versão
  instalada e uma frase; **não** haverá botão que não faz nada.
- **Atualização de pacotes de recursos (F9).** Um bundle é arquivo de transporte, sem origem
  remota para consultar — não há o que verificar. A relação "este item veio do bundle X"
  também não é rastreada.
- **Verificação automática em segundo plano / notificações.** A checagem é sob demanda. Um
  poller silencioso que faz `ls-remote` em N repositórios é decisão de rede e de privacidade
  que esta fase não toma.
- **Downgrade ou fixação de versão de skill.** O Pi já tem reversão
  (`revertPiUpdate`); skill não terá nesta fase.

## 3. Contratos (zod/TS, em `packages/contracts`)

Junto de `SkillUpdateResult` e `PiRuntimeUpdateInfo`:

```ts
/**
 * `pinned` e `no_source` não são erro: são estados normais e permanentes de uma origem.
 * Separá-los de `check_failed` é o que evita a aba mostrar uma lista de falsos problemas.
 */
export type ResourceUpdateStatus =
  | 'update_available'
  | 'up_to_date'
  | 'pinned'         // origem npm fixada numa versão exata
  | 'no_source'      // instalada antes da gravação de origem, ou vinda de bundle (F9)
  | 'check_failed';  // rede fora, pasta de origem sumida, git sem commit registrado

export interface ResourceUpdateEntry {
  kind: 'pi_runtime' | 'skill';
  /** 'pi' para o runtime; skill_package_id para skills. */
  id: string;
  name: string;
  installed_version: string;
  /** Versão/rótulo disponível na origem; null quando a checagem não determinou. */
  available_version: string | null;
  status: ResourceUpdateStatus;
  /** Origem consultada — a UI mostra de onde a atualização viria. */
  source?: SkillInstallSource;
  /** Motivo legível de pinned/no_source/check_failed. Sempre acionável. */
  detail?: string;
}

export interface ResourceUpdatesReport {
  checked_at: string;
  entries: ResourceUpdateEntry[];
}
```

Um campo novo, opcional, em `SkillInstallSource`:

```ts
export const SkillInstallSource = z.object({
  kind: z.enum(['folder', 'git', 'npm']),
  location: z.string(),
  /**
   * F18 — commit materializado na instalação (só `kind: 'git'`). Sem ele, verificar uma
   * origem Git exigiria cloná-la. Opcional: instalações anteriores a esta feature não têm,
   * e passam a ter na primeira atualização.
   */
  commit: z.string().optional(),
});
```

Uma operação nova na interface do cliente:

```ts
/** Checagem barata de atualizações (F18). Nunca lança: falha de item vira `detail`. */
checkResourceUpdates(): Promise<ResourceUpdatesReport>;
```

**Não há operação de aplicar em lote.** O lote é um laço no renderer sobre
`applyPiUpdate` e `updateSkillPackage`, que já existem. Motivo: um lote no backend teria de
decidir sozinho o que fazer quando a F8 reprova um item, e o `PromptInjectionScanResult` é
por pacote — no renderer cada resultado de scan fica preso à linha que o gerou, e o usuário
pode interromper a fila.

## 4. Checagem barata, por tipo de origem

Novo módulo `apps/desktop/src/main/resourceUpdates.ts`, com a mesma disciplina do
`piUpdater.ts`: **nunca lança**, falha de item vira `detail`, timeout por item, concorrência
limitada (4 simultâneas).

| Origem | Como verifica | Custo |
| --- | --- | --- |
| Runtime Pi | reusa `checkPiUpdate()` | 1 GET ao registro npm |
| skill `folder` | `hashPackageDir(<origem>)` comparado ao `hash` gravado | disco local |
| skill `npm` | GET `registry.npmjs.org/<nome>/latest` comparado a `pkg.version` | 1 GET |
| skill `git` | `git ls-remote <url> <ref\|HEAD>` comparado ao `commit` gravado | metadados |

Detalhes que decidem a qualidade da tela:

- **`folder`:** o `hash` gravado em `skillOverrides[id].hash` é o hash do conteúdo
  materializado, e a cópia de pasta é byte a byte — comparar com `hashPackageDir` da origem
  é exato, não heurístico. Origem que sumiu → `check_failed` com o caminho no `detail`.
- **`npm`:** `location` pode vir como `nome` ou `nome@spec`. Spec de versão exata →
  `pinned` ("origem fixada em 2.1.0"), que é estado final, não problema. Caminho da rede
  espelha o `piUpdater` (fetch direto ao registro com `AbortSignal.timeout`), e não
  `npm view` — sem subprocesso.
- **`git`:** sem `commit` gravado → `check_failed` com texto acionável ("origem Git sem
  commit registrado; atualize uma vez para habilitar a verificação"). O `ref` sai de
  `parseGitLocation`, que já entende `#subpath` e URLs de árvore da web.
- **Sem `source`:** `no_source`. Não é erro e não deve parecer erro — é o estado de toda
  skill instalada antes da gravação de origem e de toda skill vinda de bundle (F9), onde a
  pasta de origem era temporária.

## 5. Registro do commit Git

`materializeInstallSource` (`json-store.ts`) passa a devolver `{ commit?: string }`:
`git rev-parse HEAD` no clone, antes do `rm -rf .git`, nos dois ramos (com e sem subpath).
Chamadores: `installSkillPackage` e `updateSkillPackage` gravam em
`skillOverrides[id].source.commit`; os caminhos de ferramenta ignoram o retorno.

Consequência a comunicar na UI: instalações existentes só se tornam verificáveis depois de
uma atualização manual. A linha diz isso; não some da lista.

## 6. Cadeia de camadas

Conforme a convenção do `features-overview.md`, na ordem:

1. `packages/contracts/src/index.ts` — §3
2. `apps/desktop/src/main/resourceUpdates.ts` — §4 (novo)
3. `apps/desktop/src/main/realBackend.ts` — junto dos ops do Pi
4. `apps/desktop/src/main/index.ts` — allowlist IPC (esquecer aqui só falha em runtime)
5. `apps/desktop/src/shared/backend.ts` — mock, para o `preview:web` continuar navegável
6. `apps/desktop/src/renderer/client.ts`

A UI chama `getClient()` diretamente, como `PiRuntimeUpdateSection` já faz — a checagem é
estado efêmero de uma tela, não pertence ao `store.tsx`.

## 7. UI

**Nova seção "Atualizações"** em Configurações, entre "Privacidade" e "Sistema"
(`SettingsSection`). `PiRuntimeUpdateSection` **muda de lugar**: sai de "Sistema" e passa a
morar aqui. Uma casa só, não duas.

Aproveitar a mudança para corrigir a tag "Atualizações automáticas" no card *Ambiente* de
"Sistema": ela afirma hoje uma capacidade que não existe.

Layout:

- Cabeçalho com **"Verificar tudo"** e **"Atualizar todas (N)"**, N = itens em
  `update_available`.
- Uma linha por recurso: nome, `instalada → disponível`, selo de estado e botão próprio.
- Os estados que não são "atualizável" aparecem com selo neutro e o `detail` como texto de
  apoio — `pinned`, `no_source` e `check_failed` não usam cor de erro exceto falha de rede.
- **Skill sem origem não abre formulário aqui.** A linha mostra o estado e um link "abrir em
  Skills", onde o formulário de origem já existe (`SkillCard`). Duplicar aquele fluxo em
  dois lugares é o tipo de código que diverge em três meses.

A confirmação destrutiva por item continua sendo a do `SkillCard` (a pasta instalada é
substituída; edições locais se perdem; estado e vínculos são preservados).

## 8. O lote

- **Sequencial, skills primeiro e o Pi por último.** Atualizar o Pi invalida o runtime
  resolvido e repovoa o inventário de modelos; deixá-lo no fim evita que a troca pegue a
  fila no meio.
- **Cinco desfechos visíveis por item**, nunca só uma barra de progresso: atualizada
  `X → Y`; já estava atualizada; reprovada pela F8; sem origem; falhou (com a mensagem).
- **Uma falha não interrompe a fila.** Resumo no fim, agregando os desfechos.
- **Cancelar age entre itens**, nunca no meio de um: a troca de pasta do
  `updateSkillPackage` é atômica e não deve ser interrompida.

## 9. O que não atualiza — e o que fazer no lugar

Card ao fim da aba, com o mesmo texto na documentação de referência:

- **Ferramentas (F7) não têm atualização.** Não existe `updateToolPackage`, e
  `installToolPackage` recusa instalar por cima de uma instalação existente. O contorno
  aparente — remover e reinstalar — **não é inocente**: `removeToolPackage` apaga
  `toolOverrides[id]`, que carrega os valores de configuração, e o `realBackend` chama
  `deleteToolSecrets(toolId)`. Uma ferramenta configurada (o `send_email` é o caso vivo)
  perde valores e segredos, e o usuário só descobre no próximo uso. A UI precisa dizer isso
  antes, não depois.
- **Pacotes de recursos (F9)** são arquivo de transporte, sem origem remota. Para receber
  uma versão nova de um kit, importe o bundle novo — a resolução de conflito da F9 é o
  caminho, e ela já existe.
- **O app** não tem canal de distribuição. Mostrar versão instalada e a frase; sem botão.

## 10. Governança e segurança

- **O gate da F8 continua valendo por item.** Todo `updateSkillPackage` disparado pelo lote
  passa pelo mesmo `gatePackageManifest` da instalação — texto novo entrando no contexto do
  modelo é texto novo, esteja ele sozinho ou numa fila de dez. Reprovar deixa a versão antiga
  intacta.
- **Auditoria:** os eventos `skill.update` e `pi.update` já existem e são emitidos pelos ops
  reusados — o lote os herda, sem evento agregado novo.
- **A checagem não audita.** É leitura, não muda estado, e auditar cada verificação encheria
  a trilha de ruído. A convenção de "toda ação relevante gera `AuditEvent`" vale para o que
  altera o sistema.
- **A checagem faz rede** para origens `npm` e `git`: só metadados públicos (versão
  publicada, sha do ref), nunca conteúdo de pacote, nunca credencial. É sob demanda, por
  clique — nada verifica em segundo plano.

## 11. Plano de implementação

Ordem de execução: **§3 → §5 → §4 → §6 → §7 → §8 → §9**. O registro do commit (§5) vem antes
da checagem (§4) porque a verificação de origem Git depende do campo existir.

1. Contratos do §3, incluindo `commit` opcional em `SkillInstallSource`.
2. `materializeInstallSource` devolvendo o commit; gravação nos dois chamadores de skill.
3. `resourceUpdates.ts` com as quatro checagens, dependências injetáveis.
4. Fiação das seis camadas do §6, mock incluído.
5. Seção "Atualizações" com lista e ação por item; `PiRuntimeUpdateSection` mudando de casa;
   correção da tag enganosa em "Sistema".
6. Lote sequencial do §8.
7. Textos do §9 na UI e na documentação.

## 12. Critérios de aceite

- Com uma skill de pasta cuja origem foi editada, uma de npm desatualizada e o Pi em dia,
  "Verificar tudo" devolve exatamente dois `update_available` **sem baixar nenhum pacote**.
- Skill instalada de Git antes desta feature aparece como `check_failed` com o texto sobre
  commit não registrado; depois de uma atualização manual, a verificação seguinte funciona.
- Skill de npm com versão exata na origem aparece como `pinned`, com selo neutro, e não
  entra na contagem de "Atualizar todas".
- Skill sem origem gravada aparece como `no_source` com link para o painel Skills; a aba
  nunca pede a origem.
- Registro npm inacessível: a linha do item vira `check_failed` com a mensagem de rede e **as
  demais linhas continuam verificando** — o relatório não é tudo-ou-nada.
- "Atualizar todas" com um item reprovado pela F8: os outros são atualizados, o reprovado
  mantém a versão antiga e aparece no resumo com o motivo.
- O runtime Pi é o último item aplicado do lote.
- A aba declara, em texto visível, que ferramentas e pacotes não são atualizáveis, e o aviso
  de perda de configuração/segredos aparece junto da menção a ferramentas.
- `preview:web` (mock) navega a aba com dados simulados percorrendo os estados possíveis —
  um por skill instalada, em ciclo (o mock tem menos skills que estados, então a ordem do
  ciclo é por importância: disponível, em dia, não verificada, sem origem, fixada).

## 13. Cobertura de teste prevista

`apps/desktop/src/main/resourceUpdates.test.ts` (o vitest da raiz já inclui
`apps/desktop/src/**/*.test.ts`), com executores de rede e de `git` injetados: pasta
igual/divergente/ausente; npm fixado/atrasado/em dia/registro fora do ar; git sem commit
gravado/igual/divergente; skill sem `source`; e um item falhando sem derrubar o relatório.
Em `packages/project-store/src/skill-update.test.ts`, um caso novo para o commit gravado na
atualização a partir de Git.

## 14. Questões em aberto

1. **Verificação automática ao abrir a aba?** A proposta é não: verificar é rede, e abrir
   Configurações não deveria disparar N requisições. Um botão explícito na primeira visita,
   e cache do último relatório com o `checked_at` visível, parece o certo — mas se na prática
   ninguém clicar, vira verificação automática só ao entrar na aba (nunca em background).
2. **Cache do relatório entre sessões?** `checked_at` sugere persistir. A fase 1 mantém em
   memória; persistir em `~/.pleiades/store.json` é trivial depois, se o dado se mostrar útil
   fora da tela.
3. **Fase 2 — `updateToolPackage`.** O desenho é conhecido (espelhar `updateSkillPackage`:
   origem gravada em `toolOverrides`, staging, troca em dois passos, gate da F8) e o requisito
   duro é **preservar `config` e os segredos do cofre** através da troca. Isso, e não o
   staging, é o trabalho de verdade.

## 15. Notas de implementação (2026-08-08)

### Onde ficou o quê

- **Contratos** (`packages/contracts/src/index.ts`): `ResourceUpdateStatus`,
  `ResourceUpdateEntry`, `ResourceUpdatesReport`, `checkResourceUpdates()` e o campo opcional
  `commit` em `SkillInstallSource`, conforme o §3.
- **Checagem** (`apps/desktop/src/main/resourceUpdates.ts`): as quatro verificações do §4 com
  `UpdateCheckDeps` injetável — rede e `git` entram por parâmetro, e é isso que torna o módulo
  testável sem tocar em nada externo. A concorrência reusa o `runWithConcurrency` da F6, em vez
  de um pool novo.
- **Commit do Git** (`json-store.ts`): `materializeInstallSource` passou a devolver
  `{ commit?: string }`, capturado por `headCommit()` no clone antes do `rm -rf .git`.
- **UI** (`SettingsPanel.tsx`): seção `atualizacoes`; o antigo `PiRuntimeUpdateSection` deixou
  de existir como card separado (ver divergência 1).

### Divergências da proposta

1. **O runtime Pi virou uma linha da lista, não um card à parte.** A proposta dizia apenas que
   `PiRuntimeUpdateSection` "muda de lugar"; mantê-lo como card *e* incluir o Pi no relatório
   mostraria o mesmo recurso duas vezes na mesma tela. O card foi absorvido: a linha do Pi
   carrega a origem (`embutido no app` / `atualização instalada`) e o botão Reverter, que são
   os únicos extras que ele tem sobre uma skill.
2. **Duas consultas ao registro npm por clique em "Verificar tudo".** `activeSource` e
   `previousVersion` — de que o Reverter depende — só existem em `PiRuntimeUpdateInfo`, então a
   aba chama `checkResourceUpdates()` e `checkPiUpdate()` em paralelo. Um GET a mais, contra
   carregar campos específicos do Pi para dentro de um contrato genérico de linha.
3. **A verificação deixou de ser automática também para o Pi.** Antes, abrir Configurações →
   Sistema disparava `checkPiUpdate()` no mount. Agora nada verifica sozinho (§14, questão 1):
   é o preço coerente de a checagem ter passado de 1 requisição para N.
4. **Versão do app via `define` do Vite.** Não havia nenhuma via para o renderer saber a versão
   do app; `__APP_VERSION__` é injetado nos dois configs (`electron.vite.config.ts` e
   `vite.web.config.ts`) a partir do `package.json`.
5. **Trocar de origem apaga o commit gravado.** `updateSkillPackage` reescreve `source` inteiro
   em vez de mesclar: manter o commit de um repositório que não é mais a origem faria a
   verificação seguinte comparar uma pasta local contra o sha de outro lugar.
6. **A checagem de pasta verifica existência antes do hash.** `hashPackageDir` de pasta ausente
   devolve o hash do vazio em vez de lançar — sem o `statSync`, uma origem apagada apareceria
   como "atualização disponível", e atualizar a partir dela destruiria a instalação boa. É o
   falso positivo mais caro do conjunto e tem teste próprio.

### Cobertura de teste

`apps/desktop/src/main/resourceUpdates.test.ts` (22 casos): as quatro origens, os cinco
estados, `parseNpmSpec` com escopo, a pasta apagada da divergência 6, e o relatório —
ordem (Pi primeiro), item que falha sem derrubar os outros e falha do próprio Pi sem derrubar
as skills. Em `packages/project-store/src/git-subpath.test.ts`, dois casos novos para o commit
gravado: ele acompanha a atualização, e some quando a origem deixa de ser Git.

### O que ficou de fora da fase 1

Ferramentas e pacotes seguem sem atualização, agora declarado na própria aba e na explicação
`recursos-skills-ferramentas-applets.md`. O app mostra a versão instalada, sem botão.
