# F2 — Biblioteca de prompts com templates estruturados

**Status:** Fases 1+2 implementadas (verificado em auditoria de código, 2026-07-25): CRUD
de `PromptTemplate`, formulário gerado (`TemplateForm.tsx`), view `PromptsPanel.tsx`,
`markTemplateUsed`, "Salvar como template" da conversa e export/import JSON. **Fase 3**
(deep link `pleiades://`, §6) e **Fase 4** (assistente CAPTEI/CO-STAR, §7) pendentes.
**Data:** 2026-07-03 (detalhamento aprovado em 2026-07-03; status revisado em 2026-07-25)
**Ordem de implementação:** 1 de 7
**Requisitos relacionados:** RF-016 (templates de prompt), §12A (usabilidade)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`

---

## 1. Motivação

- **Aula 07 (Engenharia de Prompts):** frameworks (CAPTEI, CO-STAR), meta-prompting,
  "onde guardar seus prompts" (Galeria do Copilot, MSTY, Catálogo LeIA). Para o público
  corporativo, um prompt bom é **ativo institucional reutilizável** — hoje ele morre na
  conversa em que nasceu.
- **Padrão LeIA Hub:** casos de uso com campos `{{}}` preenchidos por formulário ou por
  parâmetros de URL (`?fld_pergunta_input=...`). É o mecanismo usado nas demonstrações
  em sala (Relatório de IPL, Minuta de ACT, classificação DCI) e comprovadamente o que
  mais engaja usuários não técnicos.
- **RF-016** já prevê templates reutilizáveis; esta feature o implementa e o expande com
  campos tipados.

## 2. Escopo

### Objetivos
1. CRUD de templates de prompt com placeholders `{{campo}}` e campos tipados.
2. Uso do template gera **formulário automático**; o prompt preenchido é inserido na
   composer (editável antes do envio — nunca envia automaticamente).
3. Ação "Salvar como template" a partir de qualquer mensagem do usuário já enviada.
4. Organização por área/tags com busca.
5. Exportação/importação em JSON para compartilhamento entre colegas.
6. Deep link `pleiades://template/<id>?campo=valor` (fase posterior).
7. Assistente de criação guiado por meta-prompting (CAPTEI/CO-STAR) (fase posterior).

### Não objetivos (nesta feature)
- Distribuição central de templates via PLEIADES Server (pós-MVP, junto com RF-015).
- Detecção automática de trechos variáveis ao salvar da conversa (começa com edição manual).
- Versionamento de templates (apenas `updated_at` no MVP; histórico via Git se o usuário
  exportar para pasta versionada).

## 3. Contratos (zod, em `packages/contracts`)

```ts
export const PromptFieldType = z.enum([
  'text',        // uma linha
  'multiline',   // textarea
  'date',        // date picker → ISO 8601
  'select',      // lista fechada (options)
  'workspace_file', // arquivo do projeto atual → vira menção @ (FileMention)
]);

export const PromptField = z.object({
  name: z.string(),            // identificador usado em {{name}} (slug: [a-z0-9_]+)
  label: z.string(),           // rótulo do formulário
  type: PromptFieldType,
  required: z.boolean().default(true),
  placeholder: z.string().optional(),
  default_value: z.string().optional(),
  options: z.array(z.string()).optional(), // apenas para select
  help: z.string().optional(),             // texto de apoio sob o campo
});

export const PromptTemplate = z.object({
  template_id: z.string(),
  title: z.string(),
  description: z.string().default(''),
  area: z.string().default(''),            // agrupador principal (estilo LeIA Hub)
  tags: z.array(z.string()).default([]),
  body: z.string(),                         // markdown com {{placeholders}}
  fields: z.array(PromptField).default([]),
  /** Vínculos opcionais — aplicados ao usar o template. */
  persona_id: z.string().nullable().default(null),   // sinergia com F1
  preferred_model: z.string().nullable().default(null),
  origin: z.enum(['local', 'imported']).default('local'),
  created_at: z.string(),
  updated_at: z.string(),
  usage_count: z.number().int().nonnegative().default(0),
});
```

**Regras de renderização:**
- Placeholders sem campo declarado são tratados como campo `text` implícito (tolerância
  para templates escritos à mão).
- Campos declarados sem placeholder no corpo geram aviso no editor (lint leve).
- Campo `workspace_file` produz uma `FileMention` real (reaproveita o fluxo de `@` do
  Composer, incluindo a confirmação de saída de conteúdo para destino não local).

## 4. API do cliente (`PleiadesClient`)

```ts
listPromptTemplates(): Promise<PromptTemplate[]>;
savePromptTemplate(tpl: Partial<PromptTemplate> & { title: string; body: string }): Promise<PromptTemplate>;
deletePromptTemplate(templateId: string): Promise<void>;
/** Incrementa usage_count; a renderização em si é feita no renderer. */
markTemplateUsed(templateId: string): Promise<void>;
exportPromptTemplates(templateIds: string[]): Promise<string>;   // JSON
importPromptTemplates(json: string): Promise<PromptTemplate[]>;  // valida com zod, origin='imported'
```

Persistência: nova seção `prompt_templates` em `~/.pleiades/store.json`
(`packages/project-store/src/json-store.ts`).

## 5. UI

1. **Nova view "Prompts" no Rail** (ícone de biblioteca), entre "Conversas" e "Modelos":
   - Grade/lista de cards com título, descrição, área, tags e contagem de uso.
   - Busca por texto e filtro por área/tag.
   - Botões: Novo, Editar, Duplicar, Exportar, Importar, Excluir.
2. **Editor de template:** título/descrição/área/tags, corpo em textarea monoespaçada com
   realce de `{{placeholders}}`, tabela de campos (adicionar/reordenar/remover), pré-via
   do formulário gerado.
3. **Uso na conversa:**
   - Botão "Usar template" na composer (e atalho `/` — abre picker com busca).
   - Modal de formulário gerado a partir dos `fields`; ao confirmar, o corpo preenchido é
     **inserido na composer** (com menções `@` reais quando houver campo `workspace_file`).
   - Se o template tem `persona_id`/`preferred_model`, a sessão sugere aplicar (nunca troca
     silenciosamente — mostra chip "Aplicar persona X / modelo Y?").
4. **Salvar da conversa:** ação no menu de contexto de mensagens do usuário
   ("Salvar como template") → abre o editor pré-preenchido com o texto da mensagem.

## 6. Deep link (fase 3)

- Registrar protocolo `pleiades://` no Electron (`app.setAsDefaultProtocolClient`), com
  tratamento de `open-url` (macOS) e `second-instance` (Windows).
- Rota: `pleiades://template/<template_id>?campo=valor&...` → abre o app, seleciona a view
  de Prompts e mostra o **formulário preenchido** com os parâmetros.
- **Segurança:** deep link **nunca envia mensagem automaticamente** e nunca seleciona
  modelo/rota de inferência por URL. Apenas pré-preenche o formulário; o envio continua
  manual e sujeito às confirmações normais. Parâmetros desconhecidos são ignorados.
- Reproduz o mecanismo dos links de demonstração do LeIA Hub — útil para intranets,
  documentação interna e material de treinamento.

## 7. Assistente de criação com IA (fase 4)

- Botão "Criar com IA" no editor: inicia uma mini-conversa guiada (usando o modelo
  selecionado, respeitando a rota de inferência ativa) que percorre um framework:
  - **CAPTEI** (Comando, Ambiente, Padrões, Título, Estilo, Intenção) ou
  - **CO-STAR** (Contexto, Objetivo, eStilo, Tom, Audiência, Resposta).
- A saída do assistente é um rascunho de `PromptTemplate` (corpo + campos sugeridos) que
  o usuário revisa no editor antes de salvar.
- Implementação: o próprio fluxo é um prompt de sistema fixo do harness (mantido em
  recurso interno, não editável pelo usuário no MVP).

## 8. Governança e segurança

- Templates são texto — não executam nada. O risco está no **uso**: o envio segue todas
  as regras existentes (rota de inferência, confirmação de conteúdo não local, gates).
- Importação valida com zod e marca `origin='imported'`; UI exibe origem no card.
- `AuditEvent` para: criação, importação, exclusão e uso de template.

## 9. Plano de implementação (fases)

1. **Fase 1 — núcleo:** contratos + `json-store` + CRUD + view Prompts + formulário de uso
   + inserção na composer. *(Cadeia completa de camadas, incluindo mock para `preview:web`.)*
2. **Fase 2 — fluxo de captura e troca:** "Salvar como template" da conversa +
   exportar/importar JSON.
3. **Fase 3 — deep link** `pleiades://` com pré-preenchimento.
4. **Fase 4 — assistente CAPTEI/CO-STAR** por meta-prompting.

## 10. Critérios de aceite

- Criar template com 3 campos tipados, usá-lo e enviar → prompt correto na conversa,
  menção `@` real quando houver campo de arquivo.
- Template usado em projeto `local_strict` com campo `workspace_file` → nenhuma
  confirmação extra (destino local); com rota não local → confirmação padrão aparece.
- Exportar 2 templates, importar em outra máquina → funcionam sem ajustes.
- `preview:web` (mock) exibe e usa templates sem Electron.
- Deep link abre formulário preenchido e **não** envia nada automaticamente.

## 11. Decisões de detalhamento (2026-07-03)

Questões do detalhamento resolvidas com o usuário:

1. **UI: view própria no Rail** ("Prompts", entre Conversas e Modelos). O picker na
   composer permanece como ponto de uso; gerenciamento acontece na view.
2. **Escopo: templates globais com campo `area`** (estilo LeIA Hub). Sem `project_id`
   no contrato do MVP; vínculo por projeto só se surgir demanda real (migração simples).
3. **Placeholder: `{{campo}}`** (padrão Mustache/Jinja, igual ao gerador de ACT).
4. **Primeira entrega: Fases 1+2 juntas** (núcleo CRUD + formulário de uso + salvar da
   conversa + export/import JSON) — fecha o ciclo criar → usar → compartilhar.
   Fases 3 (deep link) e 4 (assistente CAPTEI/CO-STAR) ficam para entregas seguintes.

Pontos menores decididos por default (revisáveis):

5. **Picker na composer:** botão "Usar template" sempre visível; digitar `/` como
   primeiro caractere da composer vazia abre o picker (verificar na implementação que
   não colide com o autocomplete de `@`; se colidir, fica só o botão nesta entrega).
6. **Limite de corpo: nenhum.** Aviso de tamanho fica a cargo do medidor de contexto (F5).
7. **Campo `workspace_file` em sessão sem projeto:** o template aparece no picker com o
   selo "requer projeto" e o formulário bloqueia o envio até a sessão ter um projeto
   anexado (mensagem acionável, sem fallback silencioso para texto livre).
