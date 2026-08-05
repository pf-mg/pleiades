# PLEIADES — inventário de tarefas e especificações em aberto

Atualizado em 2026-07-25. Esta revisão é uma **auditoria do código** contra o inventário
documental anterior (2026-07-22), não apenas uma releitura dos Markdown. Itens que as
specs declaravam pendentes mas que já estão implementados foram movidos para a seção
[Entregue e verificado no código](#entregue-e-verificado-no-código), com a evidência
(arquivo:linha) que justifica a mudança de estado.

Onde a spec e o código divergem, **vale o código** — e o item que resta é atualizar a
spec, não reimplementar.

*Adição posterior à auditoria: **F17 — Exportação/importação de projeto** (spec escrita em
2026-08-05), em P2.*

## Como usar

- **P0**: fechar antes de considerar a Community Preview pronta.
- **P1**: próximo ciclo de produto; especificação suficientemente definida.
- **P2**: importante, mas depende de P1, detalhamento ou evidência de uso.
- **P3**: aposta futura; não iniciar sem o gatilho indicado.
- Itens sob **Decisões necessárias** não estão prontos para implementação integral.

## P0 — fechar validação e consistência da base atual

- [ ] **Validar F4 em ambiente real e build empacotada.** Único item de F4 em aberto: o
  E2E do loop agêntico com modelo real (`executar_sql` → artefato), o binding DuckDB e a
  extensão `excel` na build empacotada — inclusive o erro acionável em máquina offline — e
  o comportamento com modelo pequeno. O código está pronto (`analysisEngine.ts`,
  `resources/data-tools/*.mjs`, `@duckdb/node-api` já em `asarUnpack`); falta a execução do
  roteiro. Fonte: [`feature-f4-analise-de-dados.md`](pleiades-harness/docs/feature-f4-analise-de-dados.md) §9.
- [ ] **Concluir a validação manual do host de applets.** O roteiro do §3 do spike segue
  com todas as caixas desmarcadas: tema, isolamento de Node, bloqueio de rede,
  traversal/`file://`, recursos próprios e `context.get()`. Registrar PASS/FAIL no
  documento. Fonte: [`spike-f13-applet-host.md`](pleiades-harness/docs/spike-f13-applet-host.md).
- [x] **Reconciliar a documentação-base do Harness com o estado implementado.**
  *(Fechado em 2026-07-25.)* A v3b passou a declarar-se **canônica**; v1, v2 e v3 estão
  marcadas como históricas; o memorando de runtime passou de `para decisão` para
  **decidido — Opção B (Node/TS + Electron)**. Fontes:
  [`desktop-harness-requirements-v3b.md`](docs/desktop-harness-requirements-v3b.md)
  e [`desktop-harness-runtime-decision.md`](docs/desktop-harness-runtime-decision.md).
- [x] **Eliminar a duplicidade da spec do Pi embutido.** *(Fechado em 2026-07-25.)* A cópia
  em `docs/` era um subconjunto estrito da outra (0 linhas exclusivas, 97 linhas a menos) e
  virou um redirecionamento; a de `pleiades-harness/docs/` é a canônica e registra a
  implementação. Fontes: [`docs/embedded-pi-spec.md`](docs/embedded-pi-spec.md) e
  [`pleiades-harness/docs/embedded-pi-spec.md`](pleiades-harness/docs/embedded-pi-spec.md).
- [ ] **Fechar os remanescentes do Harness MVP.** Restam três, não quatro: validar
  empacotamento/instaladores nas plataformas piloto (mac/win/linux já declarados no
  `electron-builder.yml`), definir o contrato real do OpenShift AI quando disponível e
  avançar o sandbox de SO. *(A tradução de eventos estruturados/RPC do Pi está entregue, e
  a tabela de status do [`pleiades-harness/README.md`](pleiades-harness/README.md) já foi
  corrigida em 2026-07-25.)*

## P1 — especificações prontas ou continuações diretas

- [x] **F9 — Pacote de recursos (bundle), Fases 2–4.** *(Entregue em 2026-07-25.)*
  Exportação e importação de um kit misto (assistentes + prompts + skills + ferramentas)
  como pasta ou `.zip`, com preview, resolução de conflito por item (pular/substituir/
  duplicar), "aplicar a todos" e auditoria agregada. Zip implementado sobre `node:zlib`,
  sem dependência nova. **Destrava F10 e a Fase 4 do F13.** Notas e divergências no §11 da
  spec. Fonte:
  [`feature-f9-exportacao-importacao-de-recursos.md`](pleiades-harness/docs/feature-f9-exportacao-importacao-de-recursos.md).
- [ ] **F2 — Fases 3 e 4.** Fases 1+2 entregues. Falta o deep link
  `pleiades://template/<id>?campo=valor` (registro de protocolo no Electron, `open-url` /
  `second-instance`, nunca envia automaticamente) e o assistente de criação
  CAPTEI/CO-STAR por meta-prompting. Fonte:
  [`feature-f2-biblioteca-de-prompts.md`](pleiades-harness/docs/feature-f2-biblioteca-de-prompts.md) §6–§7.
- [ ] **F7 — Resolver `python3` no Windows (portabilidade das ferramentas Python).** Todos
  os manifestos de exemplo declaram `"binaries": ["python3"]` e executam
  `command: ["python3", "run.py"]`. No Windows esse nome só existe na instalação da
  Microsoft Store; o instalador do python.org cria `python.exe` e `py.exe`. O diagnóstico
  em [`tool-requirements.ts:21`](pleiades-harness/packages/project-store/src/tool-requirements.ts)
  já cobre as extensões `.exe/.cmd/.bat` e os App Execution Aliases, mas a **execução**
  falha do mesmo jeito. Escopo: resolver o interpretador por plataforma no spawn (aceitar
  `python3` → `python` → `py -3`), ou permitir comando por plataforma no manifesto —
  e acrescentar `ffmpeg` ao `INSTALL_HINTS`, hoje sem entrada (cai na dica genérica).
  Afeta **todas** as ferramentas Python de exemplo, não uma em particular; levantado ao
  implementar `transcrever_audio`, que documenta a limitação no README e falha com
  mensagem explícita no Windows.
- [ ] **F7 — Ferramentas, Fase 4 (biblioteca).** Existem 12 ferramentas de exemplo em
  `pleiades-harness/docs/examples/tools/`, mas nenhuma é **distribuída** com o app: falta
  decidir a composição da primeira onda e como ela chega ao usuário (embarcada,
  instalável, via bundle F9). Incluir a ferramenta `imagem_converter` — conversão de
  imagens em lote, spec pronta e **não implementada** (o `gerar_imagem` existente é outra
  coisa: texto→imagem via OpenRouter). Fontes:
  [`feature-f7-ferramentas.md`](pleiades-harness/docs/feature-f7-ferramentas.md) e
  [`tool-imagem-converter-spec.md`](pleiades-harness/docs/tool-imagem-converter-spec.md).
- [ ] **F13 — Applets governados, Fases 4–5 e débitos da Fase 3.** Distribuição por
  F9/F10/DomainPack, guia "como escrever um applet" e exemplo vivo; depois, criação
  assistida por IA. Débitos registrados no §17 da própria spec: `infer` resolve sempre
  rota local (rotas institucionais/Pi dependem de expor a política RF-017 como serviço
  único no main), gate de escrita mostra o *stat* do diff e não o diff completo, applets
  de sistema não entregues (só o `spike-teste` embarca) e não há UI para editar
  `project.default_tool_ids` — hoje só editando `~/.pleiades/store.json`. Fonte:
  [`feature-f13-applets-governados.md`](pleiades-harness/docs/feature-f13-applets-governados.md).
- [ ] **F8 — Prompt injection, além da Fase 1.** A Fase 1 está entregue e ativa por
  padrão. Reavaliar a spec para registrar o estado real e decidir o que vem depois
  (cobertura de novas superfícies conforme F3/F12 avancem, calibragem das heurísticas com
  uso real). Fonte: [`feature-f8-prompt-injection.md`](pleiades-harness/docs/feature-f8-prompt-injection.md).

## P2 — próximas capacidades, após detalhamento ou dependências

- [ ] **F3 — Conhecimento local OKF, Fases 2+.** A Fase 1 (consumo de wiki de projeto)
  está entregue. Faltam: ingestão/enriquecimento ("Salvar na wiki" a partir da conversa),
  wikis globais e composição, linter/qualidade e a fase opcional de embeddings. Antes da
  implementação ampla, fechar as decisões de distribuição, vocabulário pericial, extração
  de PDF, escala, licença do visualizador e integração `llm-wiki-okf`. Fonte:
  [`feature-f3-conhecimento-local-okf.md`](pleiades-harness/docs/feature-f3-conhecimento-local-okf.md).
- [ ] **F6 — Rotinas, Fases 2 e 3.** Fases 0 e 1 confirmadas por auditoria de código
  (disparo imediato, agendamento pontual `kind: 'at'`, política de `run_on_next_launch`,
  stop/resume). Fase 2 (recorrência) segue condicionada a demanda real. Fase 3 — qualidade
  de vida — está inteiramente aberta: **não há uma única chamada a `Notification` no
  processo main**, e o relatório semanal não existe. Fonte:
  [`feature-f6-automacoes.md`](pleiades-harness/docs/feature-f6-automacoes.md) §8.
- [ ] **F10 — Registro de recursos do time.** **Desbloqueado** — o formato de payload que
  faltava é o `ResourceBundleManifest` da F9, agora implementado. Detalhar unidade de
  time, posição da UI, limite de payload e versionamento; então implementar servidor,
  cliente, UI e despublicação. Fonte:
  [`feature-f10-registro-de-recursos.md`](pleiades-harness/docs/feature-f10-registro-de-recursos.md).
- [ ] **F12 — Importação de CLIs, Fases 1–4.** Fase 0 (spike Obsidian read-only)
  entregue; não há nenhum contrato de importação de CLI no código. Contratos/executor sem
  shell, gestão, gates e compartilhamento; fechar antes as decisões do contrato público,
  UI, descoberta por help, readiness de GUI, isolamento, limites e raízes externas. Fonte:
  [`feature-f12-importacao-de-clis.md`](pleiades-harness/docs/feature-f12-importacao-de-clis.md).
- [ ] **F15 — Neuron Skills, Fases 1–3.** Fase 0 entregue como exemplo vivo (pacote de
  duas faces com `neuron_sync` no modo `.eml`). Decidir OAuth/cofre, exportação para F2,
  abertura de URL, representação Markdown e workspace do acervo; depois implementar Gmail
  incremental e a tradução/exportação. Fonte:
  [`feature-f15-applet-neuron-skills.md`](pleiades-harness/docs/feature-f15-applet-neuron-skills.md).
- [ ] **F17 — Exportação/importação de projeto, Fases 1–3.** *(Fase 0 entregue em
  2026-08-05.)* Leva um caso inteiro entre instalações — configurações, instruções, conversas,
  auditoria, metadados F3/F4/F6 e, opcionalmente, os arquivos do workspace — reaproveitando o
  formato de manifesto, o zip e a UI de conflito da F9, com um bundle F9 embutido para os
  recursos globais que as sessões referenciam. Atende o caso da pasta avulsa (`~/Downloads`);
  **não** substitui o `.pleiades/meta/` para pastas sincronizadas (§1 da spec). Segue em P2
  porque a decisão do `meta/` (seção seguinte) define o tamanho da Fase 1. Restam: escrita e
  leitura do pacote, bundle F9 embutido, reimportação com conflito por sessão, modo com
  arquivos. **Pendência herdada da Fase 0:** três eventos ainda sem escopo por limitação de
  assinatura — `permission.grant`/`deny` e `patch.apply` só recebem `requestId`/`proposalId`,
  e os callbacks `setAppletAudit`/`setDeepLinkAudit` têm três parâmetros; a Fase 1 precisa
  desses eventos no pacote (§14 da spec). Fonte:
  [`feature-f17-exportacao-importacao-de-projeto.md`](pleiades-harness/docs/feature-f17-exportacao-importacao-de-projeto.md).
- [ ] **Consertar `npm run typecheck` do harness.** O script é `tsc -b`, que procura
  `pleiades-harness/tsconfig.json` — arquivo que não existe e nunca esteve no Git (só
  `tsconfig.base.json` e `apps/desktop/tsconfig.json`). Ou seja, o comando de typecheck do
  projeto falha antes de verificar qualquer coisa. O que de fato cobre a árvore inteira,
  incluindo `packages/*/src`, é `npx tsc -p apps/desktop/tsconfig.json --noEmit`. Corrigir o
  script ou criar o solution file na raiz. Escopo pequeno; achado durante a F17 Fase 0.
- [ ] **Integração Git — escrita remota.** A fundação de escrita está entregue
  (`gitInit`, `gitCommit`, `changedFiles`, `hasChanges`). Restam: remotes com credencial
  efêmera e push assistido. A política institucional de commit automático continua sem ser
  fixada na especificação canônica. Fonte:
  [`feature-git-integration.md`](pleiades-harness/docs/feature-git-integration.md).
- [ ] **Publicar a documentação no GitHub Pages.** O site já é gerado por MkDocs Material
  a partir de `docs/diataxis/` (`npm run docs:build` → `dist-docs/`), e o build é portátil
  — `use_directory_urls: false`, links relativos, nenhum caminho absoluto — então **serve
  no GitHub Pages sem alteração**. Falta só o workflow do Actions: instalar
  `requirements-docs.txt`, rodar `docs:build` e publicar `dist-docs/`. Escopo pequeno.
  *Dependência real, e é a razão de estar em P2:* decidir se esta documentação deve ser
  **pública**. Hoje o repositório não é (`github.com/agnoldo/pleiades-v0` devolve 404 sem
  autenticação) e as páginas descrevem superfície de produto,
  contratos internos e caminhos de inferência; publicar é decisão de produto, não de
  infraestrutura. Alternativa se a resposta for não: Pages privado (requer plano pago) ou
  hospedagem interna. Os alvos local e ajuda embutida no Electron já estão entregues.
  Fonte: [`pleiades-harness/README.md`](pleiades-harness/README.md) §Documentation e
  [`pleiades-harness/mkdocs.yml`](pleiades-harness/mkdocs.yml).

## Decisões necessárias — não iniciar integralmente

- [ ] **Metadados dentro do projeto (`.pleiades/meta/`).** Decidir nome, sessões avulsas,
  retenção da auditoria e restrição por política institucional antes das fases 0–3.
  **Acoplado à F17** (P2): as duas resolvem faces distintas da portabilidade — sync contínuo
  aqui, snapshot manual lá — compartilham a Fase 0 e usariam o mesmo layout de arquivos (uma
  sessão por arquivo + `audit.jsonl`). A ordem entre elas é a questão §13.5 da spec da F17.
  Fonte:
  [`analise-metadados-no-projeto.md`](pleiades-harness/docs/analise-metadados-no-projeto.md).
- [ ] **Pacotes de domínio e edições.** Detalhar extensibilidade de UI, dependências,
  atomicidade de atualização, aceitação parcial de políticas, canais de release e primeira
  demonstração. Fonte:
  [`pacotes-de-dominio-e-edicoes.md`](pleiades-harness/docs/pacotes-de-dominio-e-edicoes.md).
- [ ] **Propostas para servidores públicos.** Selecionar um recorte pequeno por impacto,
  risco, dados disponíveis e patrocinador; o documento atual é brainstorm, não backlog
  comprometido. Fonte:
  [`propostas-servidores-publicos.md`](pleiades-harness/docs/propostas-servidores-publicos.md).
- [ ] **Autoresearch governado.** Reavaliar como demonstração somente após F6/F7/F13 e F8;
  definir orçamento, isolamento, rollback e dataset não sensível. Fonte:
  [`idea-autoresearch-governado.md`](pleiades-harness/docs/idea-autoresearch-governado.md).
- [ ] **Questões institucionais do desktop.** Obter o contrato de autenticação/API do
  OpenShift AI, classificar provedores/subscrições Pi permitidos e fixar o padrão de
  commits automáticos. Fonte:
  [`desktop-harness-requirements-v3b.md`](docs/desktop-harness-requirements-v3b.md).

## P3 — itens estratégicos explicitamente adiados

- [ ] **Auto-update progressivo após a Community Preview.** Atualização assinada, canais
  Preview/Stable, rollout em ondas e rollback. **Gatilho:** base Preview real, instaladores
  assinados e pipeline de release estável.
- [ ] **Worker isolado para lotes normativos grandes.** Subprocesso recuperável para o
  `NormativeWorkflowService`. **Gatilho:** orçamento de memória/latência excedido em testes
  de 30/300 pares ou em uso real.
- [ ] **Publicação separada do PLEIADES Grid.** Repositório próprio, OpenAPI versionado,
  implantação e compatibilidade com o Harness. **Gatilho:** demanda institucional e parceiro
  operador após a Preview do Harness.

## Entregue e verificado no código

Itens que o inventário de 2026-07-22 listava como pendentes e que a auditoria de
2026-07-25 encontrou implementados. Onde a spec ainda diz o contrário, **a spec é que
precisa ser atualizada**.

| Item (estado anterior) | Evidência |
|---|---|
| **Consolidar a UI de projeto** (era P1) | `ContextPanel.tsx:24` — `type Tab = 'arquivos' \| 'git' \| 'dados' \| 'recursos'`; `EditProjectModal.tsx:122` — `KnowledgeSection` movida para a configuração do projeto; `Conversation.tsx:519` — `AppletGalleryOverlay` como launcher. Ambas as specs (`feature-aba-recursos.md`, `feature-conhecimento-config-projeto.md`) estão cumpridas. |
| **F8 Fase 1** (era P1) | `main/promptInjectionGuard.ts` + `promptInjectionGuard.test.ts`; `realBackend.ts:655` `preflightAttachments`; bloqueio/aviso com `AuditEvent` (`realBackend.ts:690,698`); `promptInjectionMode` em settings com default `block_high` e obrigatório em `local_strict`; controle na UI em `Panels.tsx:1500`. |
| **F1 Fases 1–3** (era P1) | Contrato `Persona` com `secrecy_ceiling`, `enabled_skill_ids`/`enabled_tool_ids` e personas `origin: 'system'` (`contracts/src/index.ts:938`); `AssistantsPanel.tsx` (711 linhas); CRUD completo no `PleiadesClient`. |
| **F2 Fases 1+2** (era P1) | `PromptTemplate` + `TemplateForm.tsx` + `PromptsPanel.tsx`; `markTemplateUsed`, "Salvar como template" da conversa, export/import JSON. |
| **F9 Fase 1** (era P2) | `PERSONA_EXPORT_FORMAT`, `serializePersonas`/`parsePersonasExport` (`contracts/src/index.ts:978`) com testes; botões de export/import em `AssistantsPanel.tsx:68,75`; `importPersonas` no cliente. |
| **F6 Fases 0 e 1** (auditoria pedida em P2) | `Routine`/`BatchRun`/`BatchSchedule` nos contratos; agendamento pontual e recuperação em `realBackend.ts:1080-1102`; `startBatchRun`/`stopBatchRun`/`resumeBatchRun` no cliente. |
| **Eventos estruturados/RPC do Pi** (era P0) | `piHarness.ts:529` — `pi --print --mode json --session-dir <dir>`, com parsing linha a linha e tradução em `packages/harness-adapter`. O README ainda marca isto como "⏳ Phase 3". |
| **Variável do diretório de configuração do Pi** (era P0) | `PI_CODING_AGENT_DIR`, usada no spawn isolado (`piUpdater.ts:105`, `piHarness.ts:624`). |
| **Git — fundação de escrita/commit** (era P2) | `project-store/src/git.ts:141` `commit()`, `initRepo`, `changedFiles`, `hasChanges`; expostos como `gitInit`/`gitCommit` no `PleiadesClient`. |
| **F3 Fase 1 — consumo de wiki OKF** (era P2) | `KnowledgeBundle` + `buildOkfNavigationInstructions` nos contratos; `registerKnowledgeBundle` em `realBackend.ts:2055`; ferramentas `obsidian_buscar_notas`, `obsidian_ler_nota`, `obsidian_links_pendentes` e `validar_wiki_okf` em `docs/examples/tools/`. |
| **F12 Fase 0** (era P2) | Spike Obsidian read-only, registrado no §14A da spec. |
| **F15 Fase 0** (era P2) | `docs/examples/applets/neuron_skills/` — pacote de duas faces (tool `neuron_sync` modo `.eml` + applet). |

## Fora do inventário ativo

- F5 (resumo de transição), F11 (colar imagem) e `pdf_transformar` estão implementados e
  sem fase obrigatória pendente. Somam-se a eles, entregues após a revisão anterior: o
  gerador de anexo de método (`project-store/src/method-annex.ts`), a renderização de
  fórmulas matemáticas e o applet navegador de arquivos.
- Os Markdown em `pleiades-harness/docs/examples/` são exemplos/conteúdo de domínio; não
  foram interpretados como especificações de produto, exceto quando uma spec ativa os
  referencia como entrega.
- `ROADMAP.md` descreve a visão histórica ampla; itens acionáveis foram representados
  acima pelas especificações mais recentes, evitando duplicação.

## Dívida documental — corrigida em 2026-07-25

Nenhum destes mudou o código; todos faziam o repositório mentir sobre si mesmo. Os
cabeçalhos de status foram reescritos para refletir o estado auditado:

- `feature-f8-prompt-injection.md` — de "aprovada para implementação posterior" para
  **Fase 1 implementada e ativa por padrão**.
- `feature-f1-personas.md` — de "pronta para implementação" para **Fases 1–3
  implementadas**.
- `feature-f2-biblioteca-de-prompts.md` — de "pronta para implementação" para **Fases 1+2
  implementadas; Fases 3 e 4 pendentes**.
- `feature-aba-recursos.md` e `feature-conhecimento-config-projeto.md` — de "pronta para
  implementação" para **implementadas**.
- `pleiades-harness/README.md` — RPC do Pi deixou de aparecer como "⏳ Phase 3".
- `docs/desktop-harness-requirements-v3b.md` — de rascunho para **canônica**; v1/v2/v3
  marcadas como históricas; `desktop-harness-runtime-decision.md` de "para decisão" para
  **decidido (Opção B)**.
- `docs/embedded-pi-spec.md` — duplicata defasada convertida em redirecionamento para a
  cópia canônica em `pleiades-harness/docs/`.
