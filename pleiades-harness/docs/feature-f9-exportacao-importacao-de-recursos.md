# F9 — Exportação/importação unificada de recursos (assistentes, prompts, skills, ferramentas)

**Status:** Proposta — pronta para detalhamento
**Data:** 2026-07-08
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
└── tools/
    └── <tool_package_id>/   # idem, formato aceito por installToolPackage
```

Nota sobre referências pendentes: `Persona.enabled_skill_ids`/`enabled_tool_ids` são ids locais. Ao importar uma
persona cujo id referenciado não existe na máquina de destino, o import **não bloqueia nem remove a referência**
— fica visível na UI como aviso ("N ferramentas referenciadas não encontradas") para o usuário instalar depois ou
desmarcar manualmente.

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
2. **Exportar pacote de recursos…** (ação nova, acessível do Rail ou de um menu "Compartilhar"): seletor com 4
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
- Persona importada referenciando `tool_id` inexistente localmente → importa mesmo assim, com aviso visível na
  UI (não bloqueia o import).
- `preview:web` (mock) simula export/import de Personas e Prompts sem Electron; skills/tools (pasta real) podem
  ficar restritos ao app Electron, documentar a limitação no mock.

## 10. Questões em aberto (para a sessão de detalhamento)

1. Bundle único misturando os 4 tipos vs. 4 exports separados feitos de uma vez (um zip por tipo dentro de um
   zip externo)? Esta proposta assume manifesto único — confirmar preferência.
2. Resolução de conflito por item é o default; vale já entregar "aplicar a todos" na Fase 3 ou só se houver
   demanda?
3. Vale entregar a Fase 1 (Personas) isolada e adiantada, já que fecha uma lacuna hoje documentada como "fase 4"
   do F1 e não depende do resto do bundle?
