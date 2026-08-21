---
type: "Reference"
title: "`SKILL.md` — pacote de skill"
description: "Formato, descoberta, instalação e ativação das skills usadas pelo Pi embutido no PLEIADES Desktop."
tags: ["reference", "skills", "skill-md", "pi", "pacotes"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "reference"
audiencia: "autor-de-recursos, contribuidor"
---

# `SKILL.md` — pacote de skill

Uma skill é um diretório cujo arquivo obrigatório `SKILL.md` combina metadados YAML e
instruções Markdown. Ela orienta o agente; não é, por si só, uma ferramenta executável nem
concede permissões adicionais.

## Estrutura

```text
minha-skill/
├── SKILL.md              # obrigatório
├── scripts/              # opcional
├── references/           # opcional
└── assets/               # opcional
```

Arquivos auxiliares têm formato livre. Referências dentro de `SKILL.md` usam caminhos
relativos ao diretório da skill.

## Frontmatter

```yaml
---
name: minha-skill
description: O que faz e em quais pedidos deve ser usada.
version: 1.0.0
---
```

| Campo | Regra |
|---|---|
| `name` | Obrigatório pelo padrão Agent Skills. De 1 a 64 caracteres: letras minúsculas, números e hífens, sem hífen nas pontas ou duplicado. |
| `description` | Obrigatório. Até 1.024 caracteres. Determina quando o agente considera a skill relevante; sem descrição o Pi não a carrega. |
| `version` | Opcional no padrão, mas lido pelo harness para exibição. Na ausência, aparece `0.0.0`. |
| `license` | Opcional; aceito pelo Pi. |
| `compatibility` | Opcional; requisitos de ambiente, até 500 caracteres. |
| `metadata` | Opcional; mapa livre. |
| `allowed-tools` | Opcional e experimental no Pi. Não substitui as políticas e gates do harness. |
| `disable-model-invocation` | Opcional. Quando verdadeiro, a skill não é anunciada ao modelo e depende de invocação explícita compatível com o Pi. |

O leitor de catálogo do harness extrai `name`, `description` e `version`; o Pi embutido
interpreta o restante segundo o padrão Agent Skills. Campos desconhecidos são ignorados.

## Instalação e armazenamento

A página **Skills & Ferramentas → Skills** aceita três origens:

| Origem | Materialização |
|---|---|
| Pasta local | copia o diretório selecionado |
| Repositório Git | executa clone raso para o diretório gerenciado |
| Pacote npm | obtém o tarball e extrai seu conteúdo |

O destino gerenciado é `~/.pleiades/pi-home/agent/skills/<pasta>/`. Skills já existentes em
`~/.agents/skills/` não entram automaticamente: **Importar da máquina…** copia apenas a
selecionada para o diretório isolado. Isso impede que o Pi embutido herde capacidades da
máquina sem uma decisão explícita.

Na instalação, o harness examina todo o `SKILL.md` em busca de sinais de prompt injection.
O pacote aparece no catálogo com origem, versão, estado global e status de assinatura.

### Origem Git com subpasta

Um repositório pode hospedar várias skills — o padrão comum é `.pi/skills/<nome>` ou
`skills/<nome>`. Clonar a raiz nesse caso instala um pacote sem `SKILL.md` no topo, e o
catálogo passa a ler o `package.json` da raiz, que descreve outro artefato. Duas formas
apontam para a pasta certa:

| Forma | Exemplo |
|---|---|
| URL de clone com `#subpasta` | `https://github.com/org/repo.git#.pi/skills/minha-skill` |
| URL da pasta no GitHub/GitLab | `https://github.com/org/repo/tree/main/skills/minha-skill` |

Só a subpasta vira o pacote, e o nome instalado é o do último segmento — não o do
repositório. Na URL de navegação, o ref também é respeitado: `…/tree/v2.1.0/skills/x`
instala aquela tag. Uma URL de arquivo (`/blob/…`) é recusada com a indicação de informar a
pasta. Um branch com barra (`feature/x`) é indistinguível do caminho nessa forma; use
`#subpasta` nesses casos.

Nem todo repositório expõe uma pasta pronta. Quando o `SKILL.md` e a pasta `references/`
moram em lugares diferentes na origem, nenhuma subpasta serve: monte o diretório
localmente e instale por **Pasta local**, ou use o instalador do próprio projeto quando
ele gravar em `~/.agents/skills/` — daí vale **Importar da máquina…**.

### Atualização

O card de cada skill tem **Atualizar**, entre "abrir pasta" e "remover". A instalação grava
a origem concreta, então o botão reinstala por cima sem perguntar nada; instalações
anteriores a esse registro pedem a origem uma vez, e ela fica gravada.

Garantias da reinstalação:

- a pasta **não muda de nome**, mesmo quando a origem sugere outro — o id `sk_<pasta>` é o
  que personas e conversas referenciam;
- o conteúdo novo é materializado e validado antes da troca, com o mesmo exame de prompt
  injection da instalação. Origem quebrada ou rejeitada deixa a versão atual intacta;
- o estado (habilitada/desabilitada) e a data de instalação são preservados;
- conteúdo idêntico é reportado como "já estava atualizada", sem alarde de sucesso falso.

A pasta instalada é **substituída**: edições feitas nela por fora se perdem. Skills com
canal próprio de atualização (um CLI que reescreve o pacote) continuam respondendo a esse
canal — as duas vias competem pela mesma pasta, então escolha uma.

## Descoberta e ativação

1. O catálogo mostra as skills instaladas e globalmente habilitadas.
2. A aba **Recursos** da conversa seleciona as skills ativas naquela thread. Uma conversa
   de projeto pode começar com defaults do projeto; uma persona pode acrescentar suas
   skills associadas.
3. Quando há skills selecionadas, o harness passa um `--skill <diretório>` para cada uma e usa `--no-skills` para limitar a descoberta ao conjunto explícito.
4. O Pi anuncia ao modelo apenas nome e descrição. Quando a tarefa combina, o agente usa
   `read` para carregar o `SKILL.md` completo — *progressive disclosure*.

Em conversas de projeto, o turno sempre passa pelo Pi. Em conversas avulsas, skills
funcionam quando a rota também pode ser executada pelo Pi. Modelos servidos diretamente por
LM Studio ou por um provedor OpenAI-compat configurado não ganham skills; a resposta segue
sem a capacidade, em degradação explícita do caminho agêntico.

> **Limitação conhecida:** em conversa avulsa, nenhuma seleção resulta em `--no-skills`.
> No caminho de projeto atual, esse corte só é acrescentado quando há ao menos uma skill
> explícita. Portanto, com zero skills selecionadas, o Pi ainda pode descobrir outros
> pacotes presentes no diretório isolado. Até o runtime aplicar `--no-skills` em todos os
> turnos, toggles de thread não devem ser tratados como fronteira de segurança; remover o
> pacote do diretório gerenciado é o corte efetivo.

## Relação com ferramentas

| Skill | Ferramenta F7 |
|---|---|
| Instruções e fluxo de trabalho em `SKILL.md` | Operação executável descrita por `tool.json` |
| Carregada sob demanda pelo modelo | Exposta como function calling |
| Não concede acesso adicional | Declara filesystem, rede e binários; o harness aplica gates |
| Pode orientar o uso de ferramentas já disponíveis | É executada pelo harness com argumentos validados |

Uma skill pode trazer scripts auxiliares, mas a presença do script não autoriza sua
execução. O agente continua limitado às ferramentas e permissões disponíveis no turno.

## Fontes de implementação

- `packages/project-store/src/json-store.ts`
- `apps/desktop/src/main/piHarness.ts`
- `apps/desktop/src/main/packageScan.ts`
- `apps/desktop/src/renderer/components/Panels.tsx`
- `apps/desktop/src/renderer/components/ContextPanel.tsx`
- `docs/feature-aba-recursos.md`
- `docs/estudo-skills-tools-conversas-avulsas.md`

---

↑ [Referência — formatos de pacote](index.md)
