# Aba Recursos — consolidação de Skills + Tools e launcher de applets

**Status:** Implementada (verificado em auditoria de código, 2026-07-25):
`ContextPanel.tsx` expõe `type Tab = 'arquivos' | 'git' | 'dados' | 'recursos'`, com
`RecursosTab` compondo skills e ferramentas; o launcher de applets é o
`AppletGalleryOverlay` acionado a partir de `Conversation.tsx`. Critérios de aceite do §6
atendidos.
**Data:** 2026-07-13 (status revisado em 2026-07-25)
**Requisitos relacionados:** RF-007 (harness agêntico), RF-012 (ferramentas locais),
RF-013 (permission gates)
**Documentos relacionados:** `feature-f7-ferramentas.md`,
`feature-f13-applets-governados.md`, `feature-conhecimento-config-projeto.md`,
`features-overview.md`

---

## 1. Motivação

O painel de contexto (lado direito da interface principal) chegou a **seis abas** —
Arquivos, Git, Dados, Conhecimento, Skills e Tools — e a F13 pedia uma sétima
("Applets"). O painel é estreito por natureza; cada aba nova espreme os rótulos e dilui a
descobribilidade das demais.

Duas observações resolvem o aperto sem esconder nada:

1. **Skills e Tools são a mesma natureza de coisa.** Ambas são *configuração de
   capacidades* — mexe-se raramente, com a mesma mecânica de herança projeto → thread
   (§12A.5). O código já as trata como gêmeas (`ToolsTab` é documentado como "como
   SkillsTab"). Duas abas de primeira classe para isso é desperdício.
2. **Applet não é conteúdo de painel lateral.** Pela própria F13, o applet abre em tela
   cheia na área principal. Uma galeria de cards num painel de ~300 px é o pior lugar
   para ela. O lugar do applet no painel é o de *gestão* (o pacote, suas permissões,
   habilitação) — e isso é exatamente o que a aba consolidada oferece. A *abertura* do
   applet ganha um launcher próprio na área principal.

Junto com `feature-conhecimento-config-projeto.md` (que remove a aba Conhecimento), o
painel vai de seis abas para **quatro**: **Arquivos · Git · Dados · Recursos**.

## 2. Decisões estruturantes

1. **Uma aba "Recursos" substitui Skills e Tools.** Nenhuma funcionalidade é removida:
   as duas listas atuais viram **seções** dentro da mesma aba, preservando integralmente
   a lógica de herança/sobrescrita por thread e os toggles existentes.
2. **Applets aparecem em Recursos como gestão, não como launcher.** Pacotes com face
   applet (F13, "um pacote, duas faces") aparecem na seção de ferramentas com o selo
   `applet`, coerente com o §10 da F13 ("Skills & Ferramentas passa a mostrar o selo").
   Um pacote só-applet (sem `execution`) também lista ali — é habilitado/desabilitado
   como qualquer ferramenta.
3. **Launcher de applets fora do painel.** Um botão dedicado no topo da área principal,
   ao lado do título do projeto, abre a **galeria de applets** como overlay sobre a
   conversa (largura confortável). Clicar num card abre o applet em tela cheia, conforme
   F13 §10. Este launcher **substitui** a "aba Applets" prevista na F13 §4.4 e §10 — este
   documento emenda aqueles trechos.
4. **Racional conceitual:** ferramentas F7 são capacidades que o **processador de
   prompts** aciona durante o trabalho (headless); applets são as mesmas ferramentas com
   **face visual, acionadas interativamente pelo humano**. Gestão unificada (Recursos),
   ativação distinta (prompt vs. launcher).

## 3. Escopo

### Objetivos

1. Aba **Recursos** no painel de contexto, com seções "Skills e workflows" e
   "Ferramentas" (e, quando F13 chegar, selo/entrada de applets nas ferramentas).
2. Remoção das abas Skills e Tools (`Tab` passa de 6 para 5 valores; 4 após a remoção
   de Conhecimento, especificada à parte).
3. **Botão launcher de applets** na barra do projeto (ao lado do título), com ícone
   reconhecível (proposta: grade de quadrados, `LayoutGrid` da lucide) e rótulo
   acessível "Applets".
4. **Galeria de applets** em overlay: cards com ícone, título, descrição, selos de
   permissão e estado de habilitação — o conteúdo que a F13 §10 descrevia para a "aba
   Applets", relocado.
5. Emenda registrada na F13 (§4.4 e §10): onde se lê "aba Applets", leia-se "galeria de
   applets (launcher na barra do projeto)"; gestão na aba Recursos.

### Não objetivos

- Qualquer mudança na semântica de herança projeto/thread ou nos gates — só realocação
  de UI.
- Acesso a applets pelo composer (`/applet ...`) — desejável, mas fase posterior, depois
  que o launcher existir.
- O host/bridge da F13 em si — esta spec só define *onde* a F13 pluga na UI.

## 4. UI

### 4.1 Aba Recursos

- Título das seções com o mesmo `ctx-section-title eyebrow` das abas atuais:
  1. **Skills e workflows** — conteúdo atual da `SkillsTab`, inalterado;
  2. **Ferramentas** — conteúdo atual da `ToolsTab`, inalterado (incl. "mostrar
     nativas" e refresh).
- Um único botão de refresh no topo da aba recarrega ambos (`refreshSkills` +
  `refreshTools`).
- Rótulo da aba: **Recursos**; ícone proposto: `Package` (lucide). Tooltip: "Skills,
  workflows e ferramentas".
- Com F13: linhas de ferramenta com face applet ganham o selo `applet`; pacote
  só-applet lista com o mesmo selo e sem a indicação de schema/execução.

### 4.2 Launcher de applets (com F13)

- Botão na barra do projeto, à direita do título: ícone `LayoutGrid` + tooltip
  "Applets do projeto". Aparece apenas quando houver ≥ 1 pacote com face applet
  instalado (evita cromo morto antes da F13).
- Clique abre overlay modal centrado (mesma família visual dos modais existentes) com a
  galeria: cards conforme F13 §10 (ícone, título, descrição, selos, esmaecido +
  motivo quando desabilitado no projeto).
- Clicar num card habilitado → abre o applet na área principal com o chrome de
  confiança (F13 §10); a galeria fecha.
- `Esc` fecha; navegação por teclado entre cards.

## 5. Implementação (esboço)

Mudança contida no renderer; sem alteração de contratos ou backend.

1. `ContextPanel.tsx`: `type Tab` perde `'skills' | 'tools'` e ganha `'recursos'`;
   novo componente `RecursosTab` compõe `SkillsSection` e `ToolsSection` (extraídos dos
   atuais `SkillsTab`/`ToolsTab` com mudanças mínimas).
2. Migração de estado leve: se a aba persistida/ativa era `skills` ou `tools`, cair em
   `recursos`.
3. Barra do projeto (componente do cabeçalho da área principal): botão do launcher +
   `AppletGalleryOverlay` (novo componente; na ausência da F13, fica atrás de flag/
   condição "há applets instalados", ou seja, invisível).
4. Ajustes de CSS: nada estrutural; reutilizar `skill-row`, `card`, `tag`.

## 6. Critérios de aceite

- Painel de contexto exibe a aba **Recursos**; abas Skills e Tools não existem mais.
- Dentro de Recursos, toggles de skill/workflow/ferramenta funcionam exatamente como
  antes (herdado do projeto, sobrescrita por thread, desabilitado globalmente).
- Refresh único recarrega skills e ferramentas.
- Com ≥ 1 applet instalado (F13): botão launcher visível ao lado do título do projeto;
  abre a galeria; card habilitado abre o applet; card desabilitado esmaecido com motivo.
- Sem applets instalados: nenhum botão launcher no cabeçalho.
- `preview:web` (mock) continua funcional com a aba Recursos.

## 7. Estado final do painel

Com esta spec + `feature-conhecimento-config-projeto.md`:

| Antes (6) | Depois (4) |
|---|---|
| Arquivos · Git · Dados · Conhecimento · Skills · Tools | Arquivos · Git · Dados · Recursos |

Applets: launcher na barra do projeto (abertura) + aba Recursos (gestão).
Conhecimento: configuração do projeto (ver spec própria).
