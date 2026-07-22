# PLEIADES — inventário de tarefas e especificações em aberto

Atualizado em 2026-07-22 a partir dos arquivos Markdown do repositório. Este é um
inventário documental, não uma auditoria linha a linha do código. Estados declarados
como implementados nas próprias especificações não foram reabertos, salvo quando o
documento também registra validação ou fase pendente.

## Como usar

- **P0**: fechar antes de considerar a Community Preview pronta.
- **P1**: próximo ciclo de produto; especificação suficientemente definida.
- **P2**: importante, mas depende de P1, detalhamento ou evidência de uso.
- **P3**: aposta futura; não iniciar sem o gatilho indicado.
- Itens sob **Decisões necessárias** não estão prontos para implementação integral.

## P0 — fechar validação e consistência da base atual

- [ ] **Validar F4 em ambiente real e build empacotada.** Executar o E2E do loop
  agêntico com modelo real (`executar_sql` → artefato), testar o binding DuckDB e a
  extensão `excel` no pacote, inclusive o erro acionável em máquina offline. Validar
  também o comportamento com modelo pequeno. Fonte:
  [`feature-f4-analise-de-dados.md`](pleiades-harness/docs/feature-f4-analise-de-dados.md).
- [ ] **Concluir a validação manual do host de applets.** Rodar o checklist no desktop:
  tema, isolamento de Node, bloqueio de rede, traversal/`file://`, recursos próprios e
  `context.get()`. Registrar PASS/FAIL no documento. Fonte:
  [`spike-f13-applet-host.md`](pleiades-harness/docs/spike-f13-applet-host.md).
- [ ] **Reconciliar a documentação-base do Harness com o estado implementado.** A v3b
  ainda se declara rascunho, mantém React como questão aberta e o memorando de runtime
  continua “para decisão”, embora Node/TS + Electron + React já estejam adotados. Marcar
  v1/v2/v3 como históricas, declarar a v3b (ou sucessora) canônica e atualizar a
  definição de pronto. Fontes: [`desktop-harness-requirements-v3b.md`](docs/desktop-harness-requirements-v3b.md),
  [`desktop-harness-runtime-decision.md`](docs/desktop-harness-runtime-decision.md) e
  [`pleiades-harness/README.md`](pleiades-harness/README.md).
- [ ] **Reconciliar a especificação do Pi embutido.** Confirmar no código/build quais
  passos do plano já foram entregues, resolver/documentar a variável real do diretório
  de configuração do Pi 0.80.x, eliminar a duplicidade entre as duas cópias da spec e
  manter uma única referência canônica. Fontes: [`docs/embedded-pi-spec.md`](docs/embedded-pi-spec.md)
  e [`pleiades-harness/docs/embedded-pi-spec.md`](pleiades-harness/docs/embedded-pi-spec.md).
- [ ] **Fechar os remanescentes do Harness MVP.** Traduzir eventos estruturados/RPC do
  Pi, validar empacotamento/instaladores nas plataformas piloto, definir o contrato real
  do OpenShift AI quando disponível e avançar o sandbox de SO. Fonte:
  [`pleiades-harness/README.md`](pleiades-harness/README.md).

## P1 — especificações prontas ou continuações diretas

- [ ] **F2 — Biblioteca de prompts, Fases 1+2.** CRUD, formulário de uso, captura da
  conversa e export/import JSON. Depois: deep link (F3) e assistente CAPTEI/CO-STAR
  (F4). Fonte: [`feature-f2-biblioteca-de-prompts.md`](pleiades-harness/docs/feature-f2-biblioteca-de-prompts.md).
- [ ] **F1 — Personas, Fases 1–3.** Núcleo, integração Pi e governança por teto de
  sigilo; deixar export/import para a entrega seguinte ou absorvê-lo em F9. Fonte:
  [`feature-f1-personas.md`](pleiades-harness/docs/feature-f1-personas.md).
- [ ] **Consolidar a UI de projeto.** Implementar a aba única **Recursos**, launcher de
  applets e mover **Conhecimento** para a configuração do projeto, reduzindo o painel de
  contexto a Arquivos/Git/Dados/Recursos. Fontes:
  [`feature-aba-recursos.md`](pleiades-harness/docs/feature-aba-recursos.md) e
  [`feature-conhecimento-config-projeto.md`](pleiades-harness/docs/feature-conhecimento-config-projeto.md).
- [ ] **F8 — Proteção contra prompt injection, Fase 1.** Scanner heurístico, política
  efetiva, pré-flight em todos os caminhos de anexos/chat, bloqueio/aviso, auditoria e
  testes em português e inglês. Esta proteção deve anteceder ingestão ampla, applets
  gerados e automações mais autônomas. Fonte:
  [`feature-f8-prompt-injection.md`](pleiades-harness/docs/feature-f8-prompt-injection.md).
- [ ] **F7 — Ferramentas, Fase 4.** Entregar a biblioteca inicial de ferramentas de
  referência e decidir a composição da primeira onda; incluir a ferramenta
  `imagem_converter`, cuja especificação está pronta e não implementada. Fontes:
  [`feature-f7-ferramentas.md`](pleiades-harness/docs/feature-f7-ferramentas.md) e
  [`tool-imagem-converter-spec.md`](pleiades-harness/docs/tool-imagem-converter-spec.md).
- [ ] **F13 — Applets governados, Fases 4–5.** Distribuição por F9/F10/DomainPack,
  guia e exemplo vivo; depois, criação assistida por IA condicionada à F8. Incluir os
  débitos registrados da Fase 3: chrome de confiança, diff completo, gates unificados,
  contador/rota de inferência e applets de sistema. Fonte:
  [`feature-f13-applets-governados.md`](pleiades-harness/docs/feature-f13-applets-governados.md).

## P2 — próximas capacidades, após detalhamento ou dependências

- [ ] **F3 — Conhecimento local OKF.** Executar primeiro o spike OKF + vault Obsidian;
  depois consumo de wiki, ingestão/enriquecimento, wikis globais e qualidade. Antes da
  implementação ampla, fechar as decisões de distribuição, vocabulário pericial,
  extração de PDF, escala, licença do visualizador e integração `llm-wiki-okf`. Fonte:
  [`feature-f3-conhecimento-local-okf.md`](pleiades-harness/docs/feature-f3-conhecimento-local-okf.md).
- [ ] **F6 — Rotinas.** Confirmar por auditoria de código se a Fase 0 está completa (o
  documento só marca explicitamente a Fase 1), então decidir se uso real justifica
  recorrência; adicionar notificações e relatório semanal. Fonte:
  [`feature-f6-automacoes.md`](pleiades-harness/docs/feature-f6-automacoes.md).
- [ ] **F9 — Exportação/importação unificada.** Detalhar e implementar PersonaExport,
  bundle multi-recurso, conflitos e ZIP. Este item desbloqueia F10 e F13 Fase 4. Fonte:
  [`feature-f9-exportacao-importacao-de-recursos.md`](pleiades-harness/docs/feature-f9-exportacao-importacao-de-recursos.md).
- [ ] **F10 — Registro de recursos do time.** Após F9, detalhar unidade de time, posição
  da UI, limite de payload e versionamento; então implementar servidor, cliente, UI e
  despublicação. Fonte:
  [`feature-f10-registro-de-recursos.md`](pleiades-harness/docs/feature-f10-registro-de-recursos.md).
- [ ] **F12 — Importação de CLIs, Fases 1–4.** Contratos/executor sem shell, gestão,
  gates e compartilhamento; fechar antes as decisões do contrato público, UI,
  descoberta por help, readiness de GUI, isolamento, limites e raízes externas. Fonte:
  [`feature-f12-importacao-de-clis.md`](pleiades-harness/docs/feature-f12-importacao-de-clis.md).
- [ ] **F15 — Neuron Skills, Fases 1–3.** Decidir OAuth/cofre, exportação para F2,
  abertura de URL, representação Markdown e workspace do acervo; depois implementar
  Gmail incremental, applet e tradução/exportação. Fonte:
  [`feature-f15-applet-neuron-skills.md`](pleiades-harness/docs/feature-f15-applet-neuron-skills.md).
- [ ] **Integração Git.** Confirmar o que já existe além do status de leitura e executar
  fundação de escrita/commit, remotes com credencial efêmera e, posteriormente, push
  assistido. A política institucional de commit automático ainda precisa ser fixada na
  especificação canônica. Fonte:
  [`feature-git-integration.md`](pleiades-harness/docs/feature-git-integration.md).

## Decisões necessárias — não iniciar integralmente

- [ ] **Metadados dentro do projeto (`.pleiades/meta/`).** Decidir nome, sessões
  avulsas, retenção da auditoria e restrição por política institucional antes das fases
  0–3. Fonte: [`analise-metadados-no-projeto.md`](pleiades-harness/docs/analise-metadados-no-projeto.md).
- [ ] **Pacotes de domínio e edições.** Detalhar extensibilidade de UI, dependências,
  atomicidade de atualização, aceitação parcial de políticas, canais de release e
  primeira demonstração. Fonte:
  [`pacotes-de-dominio-e-edicoes.md`](pleiades-harness/docs/pacotes-de-dominio-e-edicoes.md).
- [ ] **Propostas para servidores públicos.** Selecionar um recorte pequeno por impacto,
  risco, dados disponíveis e patrocinador; o documento atual é brainstorm, não backlog
  comprometido. Fonte:
  [`propostas-servidores-publicos.md`](pleiades-harness/docs/propostas-servidores-publicos.md).
- [ ] **Autoresearch governado.** Reavaliar como demonstração somente após F6/F7/F13 e
  F8; definir orçamento, isolamento, rollback e dataset não sensível. Fonte:
  [`idea-autoresearch-governado.md`](pleiades-harness/docs/idea-autoresearch-governado.md).
- [ ] **Questões institucionais do desktop.** Obter o contrato de autenticação/API do
  OpenShift AI, classificar provedores/subscrições Pi permitidos e fixar o padrão de
  commits automáticos. Fonte:
  [`desktop-harness-requirements-v3b.md`](docs/desktop-harness-requirements-v3b.md).

## P3 — itens estratégicos explicitamente adiados

- [ ] **Auto-update progressivo após a Community Preview.** Atualização assinada,
  canais Preview/Stable, rollout em ondas e rollback. **Gatilho:** base Preview real,
  instaladores assinados e pipeline de release estável.
- [ ] **Worker isolado para lotes normativos grandes.** Subprocesso recuperável para o
  `NormativeWorkflowService`. **Gatilho:** orçamento de memória/latência excedido em
  testes de 30/300 pares ou em uso real.
- [ ] **Publicação separada do PLEIADES Grid.** Repositório próprio, OpenAPI versionado,
  implantação e compatibilidade com o Harness. **Gatilho:** demanda institucional e
  parceiro operador após a Preview do Harness.

## Fora do inventário ativo

- F5 (resumo de transição), F11 (colar imagem) e `pdf_transformar` estão declarados
  implementados e sem fase obrigatória pendente.
- Os Markdown em `pleiades-harness/docs/examples/` são exemplos/conteúdo de domínio;
  não foram interpretados como especificações de produto, exceto quando uma spec ativa
  os referencia como entrega.
- `ROADMAP.md` descreve a visão histórica ampla; itens acionáveis foram representados
  acima pelas especificações mais recentes, evitando duplicação.
