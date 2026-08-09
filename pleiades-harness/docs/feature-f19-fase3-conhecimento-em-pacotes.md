# F19 Fase 3 — Conhecimento dentro do pacote

**Status:** Implementado
**Data:** 2026-08-09
**Ordem de implementação:** depende da Fase 2 (wikis no nível do Workspace)
**Documentos relacionados:**
[`feature-f19-fase2-conhecimento-de-workspace.md`](feature-f19-fase2-conhecimento-de-workspace.md)
(o dono que esta fase passa a preencher automaticamente),
[`feature-f9-exportacao-importacao-de-recursos.md`](feature-f9-exportacao-importacao-de-recursos.md)
§3 e §7 (o formato de bundle e o gate de instalação),
[`feature-f3-conhecimento-local-okf.md`](feature-f3-conhecimento-local-okf.md) (o mecanismo de
wikis)

---

## 1. Motivação

A Fase 2 deu a uma wiki um segundo dono possível — o Workspace — e resolveu o problema de
manter a mesma pasta registrada em vinte projetos. Ficou faltando o passo anterior: **como
esse conhecimento chega à máquina**.

Até aqui, um pacote de recursos levava três coisas: assistentes, skills e ferramentas. Quem
recebia um pacote de investigação cibernética instalava as capacidades num clique e, em
seguida, tinha de instalar a wiki à mão — criar a pasta pela aba Workspaces, abrir no Finder,
copiar arquivos. O exemplo `cyber-investigation-full` documentava esse segundo procedimento em
um README à parte.

A separação não corresponde a nada real. Uma skill de triagem estática e o procedimento
operacional que diz quando aplicá-la são a mesma entrega. Regras, normativos e taxonomias são
tão parte da capacidade quanto o código que a executa — e um pacote que leva metade da entrega
deixa a outra metade dependendo de alguém lembrar.

## 2. Escopo

### Objetivos

1. Um pacote de recursos pode conter wikis OKF, ao lado de skills e ferramentas.
2. O import instala a wiki **no Workspace ativo**, registrada e pronta para uso.
3. O preview mostra o que entra (nome, páginas) antes de qualquer arquivo ser copiado.
4. O sumário de uma wiki de terceiro passa pelo mesmo gate de prompt injection dos manifestos.

### Não-objetivos

- **Wiki de projeto no pacote.** Conhecimento de um caso viaja no pacote de projeto (F17), que
  preserva os vínculos com o caso. O pacote de recursos é de ambiente.
- **Escolher o nível no import.** O pacote já é importado por Workspace; oferecer "instalar
  neste projeto" acrescentaria uma pergunta cuja resposta certa é sempre a mesma.
- **Atualização incremental de wiki.** Reimportar substitui ou duplica, como qualquer recurso.
  Merge de páginas é outro problema, e não tem uma resposta óbvia.

## 3. Decisões

### D1 — Sempre no nível do Workspace

O dono de uma wiki de pacote é o Workspace ativo, sem escolha do usuário. Três razões: o
pacote já é uma unidade de ambiente (a ativação de dependências gerenciadas é por Workspace);
conhecimento empacotado é, por construção, o que vale para todos os casos; e a alternativa
exigiria um projeto ativo no momento do import, que hoje não é pré-requisito.

### D2 — A pasta vem no manifesto, não no id

Skills e ferramentas recuperam a pasta do id (`sk_<pasta>`, `tool_<pasta>`). Uma wiki tem id
gerado (`kb_9f3a`), local à máquina que exportou e sem relação nenhuma com a pasta. Por isso o
item de manifesto traz `dir_name` explícito — além de `entry_file` e `doc_count`, que o preview
precisa exibir sem abrir a wiki.

### D3 — Um só caminho de registro

A instalação copia os arquivos e então chama `registerKnowledgeBundleSync` — a mesma função
que a aba Workspaces usa. Mesma validação de sumário OKF, mesma contagem de páginas, mesma
linha de auditoria. Um segundo caminho de registro seria um segundo lugar por onde uma wiki
sem sumário poderia entrar no catálogo do ambiente.

Consequência deliberada: **um pacote com wiki inválida falha naquele item**, com a mesma
mensagem que o usuário veria registrando a pasta à mão, e não deixa pasta órfã na raiz de
conhecimento.

### D4 — O sumário passa pelo gate

O sumário OKF é o arquivo que o agente lê primeiro para navegar a wiki. É por ele que uma
instrução hostil entraria no contexto sem o usuário ter aberto nada — exatamente o risco que a
F8 descreve para o manifesto de um pacote. Então ele é escaneado na instalação, com a mesma
política e as mesmas consequências (bloqueio desfaz a instalação daquela wiki; risco médio/alto
gera aviso auditado).

As páginas internas **não** são escaneadas aqui: uma wiki tem centenas delas, o custo seria
proibitivo na instalação, e cada página lida em um turno já passa pela checagem da F8 no ponto
de leitura — `knowledge_bundle` sempre foi uma fonte reconhecida lá.

## 4. Formato

```
meu-kit/
├── bundle.json
├── personas.json
├── skills/<pasta>/
├── tools/<pasta>/
└── knowledge/
    └── <pasta>/            # sumário OKF na raiz (index.md ou o informado)
```

Item de manifesto:

```json
{
  "type": "knowledge_bundle",
  "id": "kb_ctf_operacional_v1",
  "name": "Operações Cyber — CTF",
  "dir_name": "ctf-operacional",
  "entry_file": "index.md",
  "doc_count": 29,
  "content_hash": "808d218a…"
}
```

O `content_hash` é o mesmo `hashPackageDir` de skills e ferramentas, então o cálculo de
conflito (`same_id` / `same_name_different_content` / `none`) e as três resoluções (pular,
substituir, duplicar) valem sem nenhuma regra nova.

## 5. Onde ficou o código

| Peça | Arquivo |
| --- | --- |
| Tipo, rótulo e campos do item | `packages/contracts/src/index.ts` |
| Montagem e leitura do bundle | `packages/project-store/src/resource-bundle.ts` |
| Cópia + registro no Workspace | `apps/desktop/src/main/realBackend.ts` (`bundleStore`) |
| Gate do sumário | `apps/desktop/src/main/packageScan.ts` (`scanKnowledgeBundle`) |
| Seção "Wikis do ambiente" no export | `apps/desktop/src/renderer/components/ResourceBundle.tsx` |

O adaptador `bundleStore()` existe porque a raiz de conhecimento do Workspace é conhecida do
backend, não do `JsonStore`. Ele delega método a método em vez de herdar do store: os métodos
do `JsonStore` escrevem em `this.state`, e um objeto que apenas os herdasse passaria a ter
estado próprio — as gravações não chegariam ao store real.

## 6. Exemplo

O `cyber-investigation-full` deixou de ter a pasta `workspace-knowledge/` ao lado do bundle: a
wiki **Operações Cyber — CTF** (29 páginas) agora está em `bundle/knowledge/ctf-operacional` e
entra no mesmo clique de Importar. O README perdeu o passo 7 e o segundo procedimento de
instalação.

## 7. O que fica em aberto

- **Wiki de projeto no pacote de recursos.** Continua fora por decisão (§2), não por
  dificuldade. Se aparecer demanda, o caminho é o pacote de projeto, não este.
- **Reimportar como atualização.** Hoje substitui a pasta inteira. Uma wiki que o usuário
  editou localmente perde as edições ao ser substituída — o mesmo que acontece com uma skill,
  mas aqui o conteúdo é mais frequentemente editado à mão.
- **Cobertura do caminho de disco real.** Como na Fase 2, `realBackend.ts` importa Electron e
  não é instanciável no vitest: a cópia e o registro em disco só são exercitados com o app
  rodando. As decisões (pasta, nome, sumário, duplicação, gate) estão cobertas por teste.
