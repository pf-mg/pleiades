# F10 — Registro de recursos do time (PLEIADES Server como marketplace privado)

**Status:** Proposta — pronta para detalhamento
**Data:** 2026-07-08
**Ordem de implementação:** 10 de 10 (depende do F9 — usa o formato de item/bundle definido lá)
**Requisitos relacionados:** RF-015 ("Skills centralizadas pelo PLEIADES Server são pós-MVP" — esta feature
realiza exatamente isso), RF-017 (política de inferência — reaproveita a mesma conexão/consentimento de saída de
conteúdo), RF-013 (permission gates)
**Documentos relacionados:** `features-overview.md`, `feature-f9-exportacao-importacao-de-recursos.md`
(dependência — formato de payload), `feature-f1-personas.md`, `feature-f2-biblioteca-de-prompts.md`,
`feature-f7-ferramentas.md`

---

## 1. Motivação

- O F9 resolve compartilhamento manual (arquivo vai de mão em mão). Um time maior quer "publicar uma vez, todo
  mundo puxa a versão mais nova quando quiser" — sem virar sincronização em tempo real, que exigiria
  streaming/SSE no servidor (hoje explicitamente fora de escopo: o servidor rejeita `stream:true`).
- O PLEIADES Server já existe e já é o canal "governado" de saída de conteúdo (rota `pleiades_server_allowed`).
  Reaproveitá-lo como registro evita inventar um serviço novo e um mecanismo de autenticação novo.
- RF-015 já reserva a origem `pleiades_server` em `SkillPackage`/`ToolPackage` e já prevê "Skills centralizadas
  pelo PLEIADES Server são pós-MVP" — esta feature é essa fase, estendida aos 4 tipos de recurso do F9.

## 2. Escopo

### Objetivos

1. **Servidor:** registro versionado de recursos (persona / prompt / skill / tool) — publicar, listar, baixar,
   despublicar (yank) — autenticado pela mesma Application API Key já usada para inferência governada.
2. **Harness:** telas de "Publicar no registro" e "Instalar do registro" por tipo de recurso, reaproveitando os
   contratos e installers definidos em F9.
3. Verificação manual de atualização (badge "nova versão disponível"), sem push nem streaming.
4. Escopo do registro por `system_id` da Application (reaproveita campo já existente — ver limitação em §3).

### Não objetivos (nesta feature)

- Controle de acesso por usuário individual (login humano) — hoje o servidor só tem `Application`/`ApiKey`, sem
  `User`. Um modelo de "Times" com contas individuais fica registrado como trabalho futuro caso surja demanda
  real (é a opção mais pesada, deliberadamente adiada).
- Sincronização automática/tempo real — é *pull* manual (botão "verificar atualizações"), nunca push nem
  streaming.
- Merge/resolução automática de conflito — reaproveita a tela de F9 (preview + skip/overwrite/duplicate),
  alimentada pelo download em vez de um arquivo local.
- Aprovação/moderação de publicação — no MVP, qualquer Application com escopo `registry:write` publica direto (é
  um time confiando em si mesmo, não uma loja pública com curadoria).

## 3. Modelo de dados (servidor, SQLAlchemy em `models_orm.py`)

```python
class RegistryResource(Base):
    registry_resource_id: str   # pk, ex. "reg_..."
    system_id: str              # escopo do "time" — reaproveita campo já existente de Application
    kind: str                   # 'persona' | 'prompt_template' | 'skill_package' | 'tool_package'
    name: str                   # slug único dentro de (system_id, kind)
    title: str
    description: str
    tags: str                   # CSV, mesmo padrão de ApiKey.scopes
    latest_version: str
    created_at: datetime
    updated_at: datetime

class RegistryResourceVersion(Base):
    version_id: str              # pk
    registry_resource_id: str    # fk
    version: str                 # string livre no MVP (ver §12.4)
    payload_format: str          # 'json' (persona/prompt) | 'zip' (skill/tool) — mesmo formato de item do F9
    payload_path: str            # caminho em disco (ex. data/registry/<resource_id>/<version>.bin)
    payload_hash: str
    changelog: str
    published_by_api_key_id: str
    published_at: datetime
    yanked: bool = False
```

Unicidade: `(system_id, kind, name)` identifica o recurso; `(registry_resource_id, version)` é imutável —
publicar a mesma versão de novo é conflito (ver §4).

**Limitação assumida:** `system_id` hoje é uma constante fixa por deployment (`"demo"`) — não existe usuário nem
"time" de verdade no servidor. O registro, portanto, é compartilhado por **todo mundo que usa a mesma Application
API Key/`system_id`**, não por indivíduos dentro do time. É suficiente para "um time = uma chave compartilhada",
mas não separa pessoas nem oferece leitura/escrita por pessoa — isso exigiria o modelo completo de `User`/`Team`
(a alternativa mais pesada considerada e conscientemente adiada). Ver questão em aberto §12.1 para uma opção
intermediária.

## 4. API do servidor (novo `app/api/registry.py`, seguindo o padrão de `admin.py`/`node.py`/`public.py`)

```
POST   /registry/resources                                    registry:write
GET    /registry/resources?kind=&tag=&q=                      registry:read
GET    /registry/resources/{name}                             registry:read
GET    /registry/resources/{name}/versions/{version}          registry:read
GET    /registry/resources/{name}/versions/{version}/download registry:read
DELETE /registry/resources/{name}/versions/{version}           registry:write
```

- **POST** cria o `RegistryResource` se `name` ainda não existir (dentro do `system_id`/`kind` do chamador) e
  sempre cria uma nova `RegistryResourceVersion`. Corpo:
  `{ kind, name, title, description, tags, version, changelog, payload_base64 }` — o payload é exatamente o item
  serializado pelo F9 (um `PersonaExport`/`PromptTemplateExport` de um item, ou o zip de um `SkillPackage`/
  `ToolPackage`).
- Publicar `(name, version)` já existente → **409 Conflict**, servidor não sobrescreve versões (paridade com o
  comportamento esperado de um registro de pacotes).
- **DELETE** marca `yanked=True` (soft delete) — `download` de versão yanked passa a responder **410 Gone**;
  versões anteriores continuam instaláveis normalmente.
- Novos scopes em `ApiKey.scopes`: `registry:read`, `registry:write` — seguem o padrão de string CSV já usado
  por `admin:*`/`node:*`, verificados via `require_application(scope)` já existente em `auth.py` (nenhuma
  mudança no mecanismo de autenticação).
- Limite de tamanho de payload (proteção simples): configurável em `Settings`, default 20 MB — rejeita antes de
  gravar em disco.

## 5. Contratos do cliente (`packages/contracts`)

```ts
export const RegistryResourceKind = ResourceBundleItemType; // reaproveita o enum do F9

export const RegistryResourceSummary = z.object({
  name: z.string(),
  kind: RegistryResourceKind,
  title: z.string(),
  description: z.string(),
  tags: z.array(z.string()),
  latest_version: z.string(),
  updated_at: z.string(),
});
export type RegistryResourceSummary = z.infer<typeof RegistryResourceSummary>;

export const RegistryResourceVersionInfo = z.object({
  version: z.string(),
  changelog: z.string(),
  published_at: z.string(),
  yanked: z.boolean(),
});
export type RegistryResourceVersionInfo = z.infer<typeof RegistryResourceVersionInfo>;

export const RegistryPublishInput = z.object({
  kind: RegistryResourceKind,
  name: z.string(),
  title: z.string(),
  description: z.string().default(''),
  tags: z.array(z.string()).default([]),
  version: z.string(),
  changelog: z.string().default(''),
});
export type RegistryPublishInput = z.infer<typeof RegistryPublishInput>;
```

## 6. API do cliente (`PleiadesClient`)

```ts
listRegistryResources(filter?: { kind?: RegistryResourceKind; q?: string }): Promise<RegistryResourceSummary[]>;
getRegistryResource(name: string): Promise<{
  summary: RegistryResourceSummary;
  versions: RegistryResourceVersionInfo[];
}>;
/** Serializa o recurso local com as funções do F9 e publica; localResourceId identifica o item de origem. */
publishToRegistry(input: RegistryPublishInput, localResourceId: string): Promise<void>;
/** version omitido = latest. Baixa e delega para os installers do F9 (mesma tela de preview/conflito). */
installFromRegistry(name: string, version?: string): Promise<{
  imported: ResourceBundleManifestItem[];
  errors: { item: ResourceBundleManifestItem; message: string }[];
}>;
/** Chamada explícita (botão) — nunca em background silencioso. */
checkRegistryUpdates(): Promise<{ name: string; installed_version: string; latest_version: string }[]>;
```

- `publishToRegistry` **nunca** envia o objeto "cru" do store — sempre passa antes pelas funções de serialização
  de F9 (`serializePersonas`, `serializePromptTemplates`, empacotamento de pasta em zip para skill/tool).
- `installFromRegistry` baixa o payload e delega para os installers de F9 — reaproveita integralmente a tela de
  preview/resolução de conflito já especificada lá, não cria um fluxo de import paralelo.

## 7. Mudanças de contrato necessárias (aditivas)

- `Persona.origin` e `PromptTemplate.origin` precisam ganhar o valor `'pleiades_server'` (hoje esse valor só
  existe em `SkillPackage`/`ToolPackage`).
- Novo campo opcional `registry_ref: { name: string; version: string } | null` (default `null`) em
  `Persona`/`PromptTemplate`/`SkillPackage`/`ToolPackage` — guarda de onde o item veio e qual versão, usado por
  `checkRegistryUpdates` para comparar contra `latest_version` do servidor.

## 8. UI

1. Nova view **"Registro do time"** (Rail, ou aba dentro de cada view existente — decidir no detalhamento):
   lista de recursos do servidor com busca/filtro por tipo/tag, botão **Instalar** (abre a mesma tela de
   preview/conflito do F9) e versão exibida.
2. Em cada item local com `origin='local'`: ação **"Publicar no registro do time"** → formulário (nome, versão,
   changelog) → confirmação de saída de conteúdo (reaproveita o diálogo já existente para
   `pleiades_server_allowed`) → publica.
3. Em item com `registry_ref` preenchido: selo **"do registro (vX.Y)"** + botão **"Verificar atualização"**
   pontual (chama `checkRegistryUpdates` filtrado a esse item) — nunca automático/em background.
4. **Configuração:** em Settings, sob a conexão de servidor já existente, checkbox "Habilitar registro do time"
   — reaproveita a URL/credencial já configurada, não pede nada novo.

## 9. Governança e segurança

- Publicar é saída de conteúdo para fora da máquina: **mesmo aviso/confirmação** já usado no caminho
  `pleiades_server_allowed` — nunca publica silenciosamente, mesmo que o usuário já confie no servidor para
  inferência (ação distinta exige confirmação distinta).
- Instalar do registro passa pelos **mesmos gates de F9** (manifesto de skill/tool exibido antes de instalar) —
  o registro é só transporte, a revisão de segurança não muda.
- Payload de skill/tool no servidor é um zip opaco — o servidor **não executa nada**, só armazena/serve bytes
  (sem necessidade de sandbox no lado servidor).
- Auditoria: `AuditEvent` local para publish/install; o log de acesso do servidor (auth por `ApiKey`) já cobre o
  lado servidor.
- Scopes novos (`registry:read`/`registry:write`) seguem o padrão existente de `ApiKey` — não introduzem
  mecanismo de auth novo, apenas mais duas strings de escopo.

## 10. Plano de implementação (fases)

0. **Fase 0 — depende de F9 fase 2** (o formato de item/bundle precisa existir antes de haver o que publicar).
1. **Fase 1 — servidor núcleo:** modelos `RegistryResource`/`RegistryResourceVersion`, endpoints POST/GET/
   download, scopes novos, limite de tamanho de payload.
2. **Fase 2 — cliente núcleo:** contratos + `publishToRegistry`/`installFromRegistry`/`listRegistryResources` +
   `registry_ref`/`origin='pleiades_server'` nos 4 contratos.
3. **Fase 3 — UI:** view "Registro do time", ações de publicar/instalar por item, badge de atualização
   disponível.
4. **Fase 4 — despublicação e changelog:** endpoint DELETE (yank), exibição de changelog/histórico de versões
   na UI.

## 11. Critérios de aceite

- Publicar uma persona local → aparece em `GET /registry/resources` para qualquer Application com o mesmo
  `system_id`; outra instância do Harness (mesmo `system_id`, credencial diferente) consegue instalar e o item
  aparece localmente com `origin='pleiades_server'`.
- Publicar o mesmo `(name, version)` duas vezes → 409, servidor não sobrescreve.
- `checkRegistryUpdates` reporta versão nova quando alguém publica um `version` maior para um `name` já
  instalado; instalar de novo passa pela tela de conflito do F9 (já existe localmente).
- Yank de uma versão → `download` retorna 410; versões anteriores continuam instaláveis.
- Sem `registry:read`/`registry:write` no escopo da chave → 403, sem vazar existência dos recursos (mesma
  política de erro do restante do servidor).

## 12. Questões em aberto (para a sessão de detalhamento)

1. `system_id` como unidade de "time" é aceitável para o piloto, ou vale já introduzir um `team_id` textual
   simples na Application (sem login/`User`) só para permitir múltiplos times por deployment do servidor, sem
   pagar o custo do modelo completo de usuários?
2. View dedicada "Registro do time" no Rail vs. aba dentro de cada view existente (Personas/Prompts/Skills)?
3. Limite de tamanho de payload (20 MB proposto) é suficiente? Provavelmente não cobre binários grandes
   anexados a uma ferramenta — vale um aviso explícito de "não é para binários grandes" em vez de subir o
   limite.
4. Vale semver estrito (validação) ou string livre no MVP (mais simples, sem lib nova)? Proposta acima assume
   string livre.
