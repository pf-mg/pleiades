# F9 — Exportação/importação unificada de recursos (assistentes, prompts, skills, ferramentas)

**Status:** Fases 1–4 implementadas em 2026-07-25. Notas de implementação e divergências
da proposta no §11.
**Data:** 2026-07-08 (implementação: 2026-07-25)
**Ordem de implementação:** 9 de 10 (após os itens 1–8; consome F1/F2/F7)
**Requisitos relacionados:** RF-015 (skills/ferramentas globais — origem `pleiades_server` já reservada), RF-016
(templates de prompt)
**Documentos relacionados:** `features-overview.md`, `feature-f1-personas.md`, `feature-f2-biblioteca-de-prompts.md`,
`feature-f7-ferramentas.md`, `feature-f10-registro-de-recursos.md` (consome o formato definido aqui)

---

## 1. Motivação

- Colaboração em time hoje só é servida parcialmente: **prompts (F2)** já têm export/import completo
  (`PROMPT_TEMPLATE_EXPORT_FORMAT`, `serializePromptTemplates`/`parsePromptTemplatesExport`, `origin='imported'`).
  **Personas (F1)** não têm — o próprio contrato marca isso como pendente ("Export/import JSON chega na fase 4").
  **Skills e ferramentas (F7)** só sabem *instalar de uma fonte* (pasta/Git/npm) — não existe "empacotar o que eu
  já configurei e mandar para o colega" como arquivo único.
- Caso de uso real: um perito monta um conjunto coerente para um tipo de caso — persona + prompts + skills +
  ferramentas (ex.: "kit de OCR e extração de entidades") — e quer entregar esse conjunto pronto, não 4 artefatos
  soltos com instruções de como juntar.
- É a **pré-condição do F10** (Registro de recursos): o registro publica/instala exatamente o payload que esta
  feature aprende a serializar. Sem F9, F10 reinventaria o formato de cada tipo de recurso do zero.

## 2. Escopo

### Objetivos

1. Completar export/import JSON para o tipo que ainda não tem (**Personas**), seguindo exatamente o padrão já
   validado por `PromptTemplate` (formato `{format, version, items[]}`, `origin='imported'` no import).
2. Formato de export para pacotes baseados em pasta (`SkillPackage`, `ToolPackage`): "exportar" = empacotar a
   pasta de instalação + manifesto num artefato portátil; "importar" = reusa `installSkillPackage`/
   `installToolPackage` (`kind: 'folder'`) após extrair.
3. Um **pacote de recursos (bundle)** que agrupa uma seleção mista dos 4 tipos num único arquivo, com manifesto
   descrevendo o conteúdo — cobre o caso de uso "kit pronto para o colega".
4. UI cross-cutting: seleção multi-tipo para exportar; import com preview e resolução de conflito (id/nome já
   existente localmente).
5. Preservar toda a governança já existente (gates de instalação de skill/tool, confirmação de import) — nada
   disso é contornado por estar "dentro de um bundle".

### Não objetivos (nesta feature)

- Sincronização automática/em tempo real (isso é o F10, e mesmo lá é *pull*, nunca push).
- Controle de acesso granular sobre quem pode importar o quê — o bundle é um arquivo; quem tem o arquivo importa.
  Controle de acesso autenticado é escopo do F10.
- Merge automático de personas/prompts com mesmo nome mas conteúdo diferente — o MVP resolve por escolha do
  usuário (pular / substituir / duplicar), não por merge de campos.
- Assinatura criptográfica de bundles — reaproveita o `signature_status: 'unsigned'` já usado por skills/tools
  (mesmo nível de confiança do piloto).

## 3. Contratos (zod, em `packages/contracts`)

```ts
/** Espelha PromptTemplateExport — mesmo padrão para Personas. */
export const PERSONA_EXPORT_FORMAT = 'pleiades-personas';

export const PersonaExport = z.object({
  format: z.literal(PERSONA_EXPORT_FORMAT),
  version: z.literal(1),
  personas: z.array(Persona),
});
export type PersonaExport = z.infer<typeof PersonaExport>;

// serializePersonas(personas): string
// parsePersonasExport(json): Persona[]  — valida com zod; marca origin='imported'

export const ResourceBundleItemType = z.enum([
  'persona',
  'prompt_template',
  'skill_package',
  'tool_package',
]);
export type ResourceBundleItemType = z.infer<typeof ResourceBundleItemType>;

export const RESOURCE_BUNDLE_FORMAT = 'pleiades-resource-bundle';

export const ResourceBundleManifestItem = z.object({
  type: ResourceBundleItemType,
  id: z.string(),               // persona_id | template_id | skill_package_id | tool_package_id
  name: z.string(),              // rótulo legível para a tela de preview
  version: z.string().optional(), // apenas skill_package/tool_package
  content_hash: z.string(),
});
export type ResourceBundleManifestItem = z.infer<typeof ResourceBundleManifestItem>;

export const ResourceBundleManifest = z.object({
  format: z.literal(RESOURCE_BUNDLE_FORMAT),
  version: z.literal(1),
  generated_at: z.string(),
  /** Rótulo livre opcional (nome de quem gerou / time / propósito do kit). */
  generated_by: z.string().default(''),
  items: z.array(ResourceBundleManifestItem),
});
export type ResourceBundleManifest = z.infer<typeof ResourceBundleManifest>;

export const ResourceBundleConflictResolution = z.enum(['skip', 'overwrite', 'duplicate']);
export type ResourceBundleConflictResolution = z.infer<typeof ResourceBundleConflictResolution>;

export const ResourceBundleConflict = z.object({
  item: ResourceBundleManifestItem,
  local_match: z.enum(['none', 'same_id', 'same_name_different_content']),
});
export type ResourceBundleConflict = z.infer<typeof ResourceBundleConflict>;
```

**Layout físico do bundle** (pasta, ou zip na fase 2 — ver §6):

```
meu-kit/
├── bundle.json              # ResourceBundleManifest
├── personas.json            # PersonaExport (itens selecionados)
├── prompt_templates.json    # PromptTemplateExport (itens selecionados)
├── skills/
│   └── <skill_package_id>/  # cópia integral do install_path (mesmo formato aceito por SkillInstallSource kind='folder')
├── tools/
│   └── <tool_package_id>/   # idem, formato aceito por installToolPackage
└── knowledge/
    └── <pasta>/             # wiki OKF do Workspace (F19 Fase 3) — sumário na raiz
```

Ao selecionar uma persona, o export inclui automaticamente as skills e ferramentas que ela
referencia. Dependência ausente na origem bloqueia o export com erro acionável. O JSON simples de
personas fica restrito a personas sem dependências.

**Wikis.** Desde a F19 Fase 3 o pacote também leva wikis OKF **do Workspace** — conhecimento que
vale para todos os casos do ambiente (normativos, procedimentos, taxonomias) e que deve chegar
junto das capacidades que o consomem. O item de manifesto traz `dir_name`, `entry_file` e
`doc_count`: o id de uma wiki é gerado na máquina de origem e não diz nada sobre a pasta, e o
preview precisa mostrar quantas páginas entram antes de qualquer arquivo ser copiado. A instalação
copia a pasta para a raiz de conhecimento do Workspace ativo e registra pelo mesmo caminho de
`registerKnowledgeBundle` — mesma validação de sumário OKF, mesma contagem, mesma auditoria.
O sumário passa pelo gate de prompt injection (§7), pela mesma razão que o manifesto de uma skill:
é texto de terceiro que alcança o modelo.

Bases OKF **de projeto** continuam fora: persona com `knowledge_bundle_ids` de projeto deve viajar
por **Exportar projeto**, que leva os registros e, no modo completo, os arquivos. Bundles antigos ainda podem trazer referências pendentes; o import
preserva e mostra o aviso para correção manual.

## 4. API do cliente (`PleiadesClient`)

```ts
// Personas — paridade com o que já existe para PromptTemplate
exportPersonas(personaIds: string[]): Promise<string>;      // JSON, serialização client-side
importPersonas(json: string): Promise<Persona[]>;           // valida, origin='imported'

// Bundle multi-tipo
exportResourceBundle(
  selection: {
    persona_ids: string[];
    template_ids: string[];
    skill_package_ids: string[];
    tool_package_ids: string[];
    knowledge_bundle_ids: string[];   // wikis do Workspace ativo (F19 Fase 3)
  },
  destPath: string,
  label?: string,
): Promise<{ path: string; manifest: ResourceBundleManifest }>;

previewResourceBundle(path: string): Promise<{
  manifest: ResourceBundleManifest;
  conflicts: ResourceBundleConflict[];
}>;

importResourceBundle(
  path: string,
  resolutions: Record<string /* item id */, ResourceBundleConflictResolution>,
): Promise<{ imported: ResourceBundleManifestItem[]; errors: { item: ResourceBundleManifestItem; message: string }[] }>;
```

Persistência/execução: `exportResourceBundle`/`importResourceBundle` reaproveitam integralmente os installers já
existentes (`installSkillPackage`, `installToolPackage`, `savePersona`, `savePromptTemplate`) — não é um caminho
de dados paralelo, é orquestração sobre o que já existe.

## 5. UI

1. **Personas:** view "Personas" ganha os mesmos botões Exportar/Importar que Prompts já tem (F2 §5), mesmo
   comportamento (seleção → export JSON; import valida e mostra origem).
2. **Exportar pacote de recursos…** (aba "Pacotes" em "Skills & Ferramentas"; a spec admitia Rail ou menu
   "Compartilhar", mas os botões no cabeçalho eram lidos como ação da lista visível): seletor com 4
   seções (Personas / Prompts / Skills / Ferramentas), checkboxes por item, campo livre "Rótulo do pacote"
   (→ `generated_by`), botão "Salvar como…".
3. **Importar pacote de recursos…**: escolher pasta/arquivo → tela de preview listando os itens do manifesto
   (ícone por tipo, nome, versão quando houver) com selo de conflito quando já existe algo com mesmo id/nome →
   usuário resolve cada conflito (pular / substituir / duplicar; ação "aplicar a todos" quando há muitos
   conflitos idênticos) → "Importar N itens" → progresso item a item → resumo final (sucesso/erros por item).
4. Skills/ferramentas dentro do bundle passam pelo **mesmo gate de instalação** já existente em F7 §4 (manifesto,
   selos de permissão, hash) antes de instalar — a tela de preview do bundle não substitui essa etapa, apenas a
   antecede.

## 6. Formato físico e empacotamento

- **Fase 1 (MVP):** pasta simples, sem zip — "Exportar pacote" grava uma pasta com a estrutura do §3; "Importar
  pacote" aponta para essa pasta. Zero dependência nova, mais fácil de depurar.
- **Fase 4:** `.zip` de fato (biblioteca leve, ex. `adm-zip`) — pasta é ruim para e-mail/Slack/drive corporativo.
  Import passa a aceitar pasta OU zip (detecção pela extensão).

## 7. Governança e segurança

- Skill/tool dentro de um bundle: **mesmo tratamento de F7 §4** (manifesto completo, selos de permissão, hash)
  exibido antes de instalar — nunca pula o gate por estar empacotado.
- Personas/prompts são texto puro: sem risco de execução, mas `system_prompt` pode conter instruções sensíveis —
  a importação nunca aplica automaticamente a nenhuma sessão, só disponibiliza para uso manual.
- `AuditEvent` agregado por bundle importado, além dos eventos por item já existentes (instalação de skill/tool,
  importação de persona/prompt).
- O bundle **nunca** carrega credenciais nem configuração de conexão (URLs de servidor, chaves de API) — só os 4
  tipos de recurso listados.

## 8. Plano de implementação (fases)

1. **Fase 1 — Personas:** `PersonaExport` + `serializePersonas`/`parsePersonasExport` + métodos de cliente +
   botões export/import na view de Personas. Fecha a paridade com F2 e é entregável isoladamente.
2. **Fase 2 — Bundle núcleo:** contratos do manifesto + export/import como pasta (sem zip) + reaproveitamento dos
   installers existentes para skill/tool + cálculo de conflitos.
3. **Fase 3 — UI cross-cutting:** tela de seleção multi-tipo para exportar; tela de preview/resolução de
   conflito para importar.
4. **Fase 4 — Empacotamento real (.zip)** + import por zip.

## 9. Critérios de aceite

- Exportar 1 persona + 2 prompts + 1 skill + 1 ferramenta num bundle; importar em outra máquina "limpa" → todos
  aparecem corretamente; skill/ferramenta passam pelo gate de instalação; prompts/personas ficam com
  `origin='imported'`.
- Importar bundle com um item de mesmo nome já existente localmente → tela de conflito aparece; "pular" preserva
  o local; "substituir" atualiza; "duplicar" cria novo id sem tocar no existente.
- Selecionar uma persona inclui automaticamente suas skills e ferramentas; dependência ausente
  na origem bloqueia a criação de um pacote incompleto.
- Persona ligada a wiki orienta o usuário a usar o pacote de projeto; o JSON simples não permite
  importar/exportar silenciosamente uma persona com dependências.
- `preview:web` (mock) simula export/import de Personas e Prompts sem Electron; skills/tools (pasta real) podem
  ficar restritos ao app Electron, documentar a limitação no mock.

## 10. Questões em aberto — resolvidas na implementação (2026-07-25)

1. **Bundle único com manifesto único** — confirmado como proposto. Não há zip-por-tipo.
2. **"Aplicar a todos" entregue junto**, e não adiado: aparece quando há mais de um conflito. O custo foi
   marginal e o fluxo de um kit grande fica impraticável sem ele.
3. **Fase 1 (Personas) já havia sido entregue antes**, separada do resto — como a questão sugeria.

## 11. Notas de implementação (2026-07-25)

### Onde ficou o quê

- **Contratos** (`packages/contracts/src/index.ts`): `ResourceBundleManifest` e afins conforme o §3, mais
  `personaContentHash`/`promptTemplateContentHash` — o hash de conteúdo ignora metadados locais (datas,
  `origin`, `usage_count`), senão todo item pareceria divergente do outro lado.
- **Artefato** (`packages/project-store/src/resource-bundle.ts`): monta e lê o bundle; layout do §3 respeitado.
- **Orquestração do import** ficou **no mesmo módulo**, atrás da interface `BundleResourceStore`, e não no
  `realBackend`. Motivo: no `realBackend` ela não seria testável (o arquivo puxa Electron). O `realBackend`
  ficou só com a cola e o `AuditEvent`.
- **Installers**: `installSkillPackageFromDir`/`installToolPackageFromDir` no `JsonStore` — irmãos dos
  `installSkillPackage`/`installToolPackage` existentes, diferindo apenas por receberem o nome de destino
  explícito (que a resolução de conflito precisa) e a opção `overwrite`. A validação do `tool.json` em staging
  continua acontecendo **antes** de a instalação anterior cair.

### Divergências da proposta

1. **Zip sem dependência nova.** A proposta sugeria `adm-zip`; foi implementado um writer/reader mínimo sobre
   `node:zlib` (`packages/project-store/src/zip.ts`, com testes de round-trip e de interoperabilidade com o
   `unzip` do SO). Motivo: o caminho de instalação de pacotes governados é o pior lugar para acrescentar código
   de terceiros, e a validação anti zip-slip fica sob nosso controle. Não há suporte a zip64 nem a cifra —
   um pacote que estoure os limites é recusado com mensagem acionável.
2. **`overwrite` atualiza persona/template no lugar**, preservando o id local (e, portanto, `origin`). Trocar o
   id para poder marcar `origin='imported'` quebraria silenciosamente as referências que apontam para ele
   (`PromptTemplate.persona_id`). O critério de aceite do §9 — `origin='imported'` — vale no caso que ele
   descreve: importar numa máquina limpa, onde não há conflito.
3. **`duplicate` sufixa o nome** com "(importado)" para persona/template e a pasta com `-2`, `-3`… para
   skill/ferramenta.
4. **Ponto de entrada na página "Skills & Ferramentas"**, não no Rail. A proposta admitia "Rail ou menu
   Compartilhar"; um ícone de navegação permanente para uma ação ocasional pareceu caro. Se a descobribilidade
   se mostrar ruim no uso real, mover para o Rail é trivial.
5. **Personas de sistema não são exportáveis** (são semeadas em toda instalação — exportá-las só geraria
   conflito garantido) **nem substituíveis** no import.
6. **Escolher pasta e escolher .zip são dois botões separados** no import: Windows e Linux não aceitam um
   diálogo nativo que seja de arquivo e de pasta ao mesmo tempo.
7. **`preview:web`**: a tela de seleção é real e navegável (lê os recursos do mock); só gravar/ler o arquivo é
   que exige o desktop, com faixa de aviso explicando — conforme o §9.

### Cobertura de teste

`packages/project-store/src/zip.test.ts` (16), `resource-bundle.test.ts` (19) e `resource-bundle.e2e.test.ts`
(4). O e2e exercita a pilha real — `JsonStore` com os installers da F7 → bundle em disco → `JsonStore` de uma
máquina limpa → import — isolando cada "máquina" por `$HOME` temporário, e cobre os critérios de aceite do §9:
round-trip dos 4 tipos, as três resoluções de conflito, persona com referência ausente e pacote quebrado que
falha sozinho sem derrubar o resto.
