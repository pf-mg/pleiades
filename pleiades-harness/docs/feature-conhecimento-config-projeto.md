# Conhecimento como configuração do projeto — remoção da aba do painel de contexto

**Status:** Implementada (verificado em auditoria de código, 2026-07-25): a
`KnowledgeSection` vive na configuração do projeto (`EditProjectModal.tsx`) e a aba
Conhecimento não existe mais no painel de contexto.
**Data:** 2026-07-13 (status revisado em 2026-07-25)
**Requisitos relacionados:** RF-013 (permission gates) — inalterado; feature de UI
**Documentos relacionados:** `feature-f3-conhecimento-local-okf.md`,
`feature-aba-recursos.md`, `features-overview.md`

---

## 1. Motivação

A aba **Conhecimento** do painel de contexto tem, na prática, uma única função:
**registrar/remover wikis OKF** do projeto (apontar uma pasta com `index.md`). Depois de
registrada, a wiki fica ativa automaticamente (F3, D1) e toda a interação com ela
acontece **pelo chat** — perguntas e respostas, com citações no bloco 📚 Fontes. O
usuário não volta à aba no dia a dia.

Ou seja: registrar uma wiki é uma **característica do projeto**, não da conversa. É
configuração — do mesmo tipo que nome, nível de sigilo e política de Git — e não
consulta lateral. Mantê-la como aba de primeira classe gasta espaço do painel (que está
indo de 6 para 4 abas, ver `feature-aba-recursos.md`) com algo que se usa uma vez por
projeto.

## 2. Decisões estruturantes

1. **A aba Conhecimento deixa de existir.** Nenhuma funcionalidade da F3 muda — apenas o
   lugar da gestão.
2. **A gestão de wikis vira uma seção das configurações do projeto**, presente nos dois
   modais:
   - **Editar projeto** (`EditProjectModal`) — lugar canônico: listar, registrar e
     remover wikis;
   - **Novo projeto** (`NewProjectModal`) — opcionalmente já registrar uma wiki na
     criação (campo simples; a validação/criação de esqueleto acontece após o projeto
     existir).
3. **Atalho contextual na aba Arquivos.** Pastas registradas como wiki exibem um
   indicador (ícone `BookOpen` discreto ao lado do nome), e o cabeçalho da aba Arquivos
   ganha uma ação "Wikis…" que abre o modal de edição do projeto direto na seção de
   conhecimento. Assim a descobribilidade não se perde com a saída da aba.
4. **Comportamento em conversa inalterado.** Registro → ativa automaticamente (D1);
   consulta via `index.md`; citações; aviso quando a resposta não está na base. Nada
   disso é tocado.

## 3. Escopo

### Objetivos

1. Seção **"Conhecimento (wikis)"** no `EditProjectModal`: lista de wikis registradas
   (nome, caminho, nº de páginas, status de validação, ações abrir/remover) + formulário
   de registro (pasta com sugestões de diretórios do workspace, nome opcional, fluxo
   "criar pasta com `index.md` se não existir") — funcionalmente idêntico ao conteúdo
   atual da `ConhecimentoTab`.
2. Campo opcional no `NewProjectModal`: "Pasta de wiki (opcional)" — se preenchido,
   registra a wiki logo após a criação do projeto (com `create_if_missing` quando a
   pasta não existir).
3. Aba Arquivos: indicador de wiki nas pastas registradas + ação "Wikis…" no cabeçalho
   abrindo o modal de edição na seção de conhecimento.
4. Remoção da aba Conhecimento do `ContextPanel` (`Tab` perde `'conhecimento'`).

### Não objetivos

- Mudanças no backend/contratos de `KnowledgeBundle`
  (`listKnowledgeBundles`/`registerKnowledgeBundle`/`removeKnowledgeBundle` permanecem).
- Validação OKF além da mínima existente (D6).
- Editor/visualizador de wiki — fora de escopo (a wiki é editada como arquivos comuns).

## 4. UI

### 4.1 EditProjectModal — seção "Conhecimento (wikis)"

- Entra após os campos atuais (título, sigilo, git, instruções), com o mesmo padrão de
  `label` + descrição curta: *"Pastas Markdown que o assistente consulta nas conversas
  deste projeto."*
- Cards compactos por wiki (reaproveitar `kb-card`): nome, caminho `mono`, páginas,
  data, tag de validação; ações de abrir a pasta e remover (com a confirmação atual
  "arquivos preservados").
- Formulário de registro igual ao atual (`kb-form`): input de pasta com `datalist` dos
  diretórios do workspace, nome opcional, botão "Registrar wiki", fluxo de confirmação
  para criar esqueleto quando a pasta não existe.
- As operações de wiki aplicam **imediatamente** (como hoje na aba), independentes do
  botão Salvar do modal — deixar isso visualmente claro (mesmo padrão de seções "ação
  imediata" caso já exista; senão, nota curta sob a seção).

### 4.2 NewProjectModal

- Campo único "Pasta de wiki (opcional)", placeholder `docs/wiki`. Sem lista de wikis
  (projeto ainda não existe). Registro ocorre após `createProject` retornar; erro de
  registro não desfaz a criação do projeto — exibe aviso não bloqueante.

### 4.3 Aba Arquivos

- Nó de diretório cujo `relative_path` coincide com a raiz de uma wiki registrada exibe
  `BookOpen` (12–13 px) com tooltip "Wiki do projeto: {nome}".
- Cabeçalho da aba (linha do caminho/refresh) ganha a ação "Wikis…" (ícone `BookOpen`)
  que abre `EditProjectModal` já rolado/focado na seção de conhecimento.

## 5. Implementação (esboço)

Contida no renderer; sem alteração de contratos ou backend.

1. Extrair de `ContextPanel.tsx` o miolo da `ConhecimentoTab` para um componente
   reutilizável `KnowledgeSection` (props: `project`, `files`), incluindo
   `collectDirPaths`.
2. `EditProjectModal.tsx`: renderizar `KnowledgeSection`; aceitar prop opcional
   `initialFocus: 'knowledge'` para o atalho da aba Arquivos.
3. `NewProjectModal.tsx`: campo opcional + chamada de registro pós-criação.
4. `ContextPanel.tsx`: remover `'conhecimento'` de `Tab` e da lista de abas; migrar aba
   persistida/ativa `conhecimento` → `arquivos`. `FilesTab`: indicador de wiki (precisa
   das bundles — carregar via `listKnowledgeBundles` no nível do painel ou hook leve) e
   ação "Wikis…".
5. Mock `shared/backend.ts`: nenhum método novo; garantir que `preview:web` abre o modal
   com a seção.

## 6. Critérios de aceite

- O painel de contexto não exibe mais a aba Conhecimento.
- Editar projeto → seção "Conhecimento (wikis)" lista, registra (incl. criação de
  esqueleto com `index.md`) e remove wikis, com os mesmos comportamentos e mensagens da
  aba atual.
- Criar projeto informando pasta de wiki → projeto nasce com a wiki registrada; erro no
  registro não impede a criação e é comunicado.
- Na aba Arquivos, pasta de wiki tem indicador com tooltip; ação "Wikis…" abre o modal
  na seção correta.
- Conversas continuam consultando wikis registradas exatamente como antes (D1, 📚
  Fontes, aviso de resposta fora da base).
- `preview:web` (mock) funcional.
