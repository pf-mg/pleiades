# Pacotes de domínio, edições e critérios para forks

**Status:** direção arquitetural aprovada para detalhamento futuro  
**Data:** 2026-07-12  
**Escopo:** `pleiades-harness` e futuras distribuições especializadas  
**Documentos relacionados:** `feature-f7-ferramentas.md`,
`feature-f12-importacao-de-clis.md`,
`feature-f9-exportacao-importacao-de-recursos.md`,
`feature-f10-registro-de-recursos.md`, `feature-f3-conhecimento-local-okf.md`

---

## 1. Decisão

O PLEIADES deve evoluir, inicialmente, como **um núcleo comum acrescido de pacotes de
domínio**, e não por meio de forks completos para cada área de atuação.

```text
PLEIADES Core
├── Pacote Gestão do Conhecimento (`pleiades-knowledge`)
└── Pacote Segurança e Inteligência Cibernética (`pleiades-cyber`)
```

Cada pacote reúne recursos especializados — ferramentas, skills, personas, prompts,
rotinas e políticas recomendadas — mantendo no Core a execução, a governança, a
auditoria, os modelos de sigilo, os gates e a interface comum.

Se uma área precisar de identidade, onboarding ou navegação próprios, pode ser criada uma
**edição fina** sobre o mesmo Core. Um fork completo somente se justifica diante de uma
divergência estrutural comprovada (§7).

## 2. Motivação

Forks prematuros multiplicariam:

- manutenção e correções de segurança;
- testes de regressão e builds homologados;
- migrações de contratos e persistência;
- evolução dos gates, sandbox e auditoria;
- compatibilidade de pacotes e modelos;
- esforço para levar melhorias de uma área às demais.

Os dois domínios iniciais compartilham grande parte da plataforma: projetos, conversas,
arquivos, análise de dados, conhecimento local, execução de ferramentas, inferência local
ou remota e políticas de segurança. A especialização está principalmente nos recursos e
nos fluxos instalados, não no harness que os executa.

## 3. Modelo em camadas

### 3.1 PLEIADES Core

Responsabilidades que permanecem comuns e não podem ser reimplementadas por pacotes:

- contratos, instalação e atualização de recursos;
- seleção de recursos por projeto, persona e conversa;
- rotas de inferência e tetos de sigilo;
- permission gates e confirmação de efeitos externos;
- cofre de credenciais;
- sandbox e limites de execução;
- auditoria, proveniência e política de retenção de payloads;
- UI de conversas, projetos, dados, conhecimento, atividades e gestão de pacotes;
- proteção contra prompt injection e conteúdo adversarial.

### 3.2 Pacote de domínio

Um pacote é uma coleção versionada e coerente de:

- ferramentas F7;
- skills;
- personas;
- prompts e templates;
- modelos de Rotinas F6;
- políticas e configurações recomendadas;
- requisitos de binários, modelos ou serviços;
- adaptadores de CLI F12 para capacidades já instaladas na máquina;
- documentação, exemplos e dados de demonstração.

O pacote não amplia permissões por si próprio. A política efetiva continua sendo a mais
restritiva entre Core, projeto, persona, recurso e decisão do usuário.

### 3.3 Edição fina

Uma edição, por exemplo **PLEIADES Conhecimento** ou **PLEIADES Cyber**, pode oferecer:

- branding e texto de onboarding específicos;
- pacote de domínio pré-instalado;
- personas e projetos iniciais adequados à área;
- ordem ou visibilidade diferente das views;
- documentação e canal de atualização próprios.

A edição continua compilada a partir do mesmo Core. Mudanças reutilizáveis retornam ao
Core ou ao pacote; não são mantidas como patches divergentes.

## 4. Pacote Gestão do Conhecimento

O `pleiades-knowledge` deve atuar em parceria com ferramentas de autoria, especialmente o
Obsidian, sem tentar substituí-las.

### Recursos candidatos

- skills de curadoria, síntese, taxonomia, citações, ontologias leves e atualização de
  conhecimento;
- personas como Curador de Conhecimento e Revisor de Base;
- ferramentas para validar links, frontmatter, aliases, tags, índices e páginas órfãs;
- ingestão de documentos e geração de páginas ou wikis companheiras;
- comparação e atualização incremental de páginas;
- busca e navegação que compreendam wikilinks do Obsidian;
- Rotinas para processar pastas de entrada ou revisar alterações;
- integração Git para apresentar e aprovar diffs.

### Relação com o Obsidian

O Obsidian permanece dono do vault e da experiência de edição. O PLEIADES funciona como
agente de leitura, organização, análise e proposição de mudanças.

Invariantes iniciais:

- preservar nomes, pastas, wikilinks, tags, aliases e frontmatter existente;
- ignorar `.obsidian/` e metadados de plugins salvo necessidade explícita;
- não renomear ou reestruturar o vault automaticamente;
- propor mudanças por diff, com aprovação antes da escrita;
- permitir wiki companheira quando não for adequado modificar o vault;
- respeitar o sigilo do projeto antes de usar modelos remotos.

Essas regras complementam o desenho de conhecimento local descrito em
`feature-f3-conhecimento-local-okf.md`.

## 5. Pacote Segurança e Inteligência Cibernética

O `pleiades-cyber` deve reunir capacidades de segurança da informação, inteligência
cibernética, resposta a incidentes e combate ao crime cibernético.

### Recursos candidatos

- extração, validação, normalização e correlação de IOCs;
- leitura de IPs, domínios, URLs, hashes, e-mails, logs, EML e cabeçalhos;
- análise local de PCAPs e artefatos de endpoint;
- construção e consulta de timelines;
- conversão e intercâmbio STIX/TAXII;
- conectores governados para MISP e fontes OSINT aprovadas;
- análise DuckDB de grandes conjuntos de logs;
- skills de triagem, resposta a incidentes, inteligência e perícia computacional;
- personas separadas para inteligência, resposta a incidentes e exame pericial;
- relatórios estruturados com indicadores, evidências e proveniência.

### Responsabilidades que pertencem ao Core

O pacote cyber não deve implementar suas próprias proteções. As seguintes capacidades
precisam existir ou evoluir no PLEIADES Core:

- sandbox forte para arquivos e binários potencialmente maliciosos;
- isolamento de rede por ferramenta e destino;
- distinção entre loopback, rede institucional e internet;
- allowlists de hosts, portas, protocolos e operações;
- limites de CPU, memória, disco, tempo e tamanho de saída;
- assinatura, hash, origem e atualização segura de pacotes;
- aprovação por efeito: consulta, download, varredura, envio ou alteração;
- preservação de hash e cadeia de proveniência dos arquivos analisados;
- defesa contra conteúdo adversarial e prompt injection em logs, documentos e páginas.

O conhecimento e as integrações específicas pertencem ao pacote; os controles que
protegem todas as áreas pertencem ao Core.

## 6. Contrato proposto: `DomainPack`

F9 define os formatos exportáveis de recursos e F10 cuida de sua distribuição. Um
`DomainPack` acrescenta composição, compatibilidade, instalação coordenada e política.

Manifesto ilustrativo:

```jsonc
{
  "format": "pleiades-domain-pack",
  "version": 1,
  "id": "pleiades-cyber",
  "title": "PLEIADES Cyber",
  "package_version": "1.0.0",
  "requires_core": ">=0.8.0",
  "resources": {
    "personas": [],
    "skills": [],
    "tools": [],
    "prompts": [],
    "routines": []
  },
  "recommended_policies": [],
  "requirements": [],
  "signature": {}
}
```

Requisitos do instalador:

1. Exibir origem, assinatura, versão e compatibilidade com o Core.
2. Apresentar a soma das permissões e efeitos solicitados pelos recursos.
3. Diagnosticar binários, modelos, serviços e credenciais antes de habilitar recursos.
4. Instalar de forma transacional: falha não deixa metade do pacote ativa.
5. Permitir habilitação por projeto e instalação parcial quando as dependências forem
   opcionais.
6. Atualizar recursos preservando configurações e indicando mudanças de permissão.
7. Remover o pacote sem apagar vaults, documentos, evidências ou outros dados do usuário.
8. Registrar instalação, atualização, habilitação e remoção na auditoria.

## 7. Quando um fork completo se justifica

Um fork só deve ser considerado quando uma edição fina e os mecanismos de extensão do
Core forem insuficientes. Indicadores objetivos:

- ciclo de homologação e atualização necessariamente independente;
- distribuição restrita para ambientes segregados ou classificados;
- plataforma operacional incompatível com a distribuição principal;
- requisitos de segurança ou certificação conflitantes com o produto geral;
- modelo de dados ou experiência de usuário profundamente diferente;
- necessidade de remover capacidades do binário, e não apenas ocultá-las ou bloqueá-las;
- licenciamento ou dependências incompatíveis;
- equipe, orçamento e governança capazes de manter o fork permanentemente.

Antes de autorizar o fork, deve-se demonstrar por que não bastam, nesta ordem:

1. configuração de projeto/política;
2. pacote de domínio;
3. extensão pontual do Core;
4. edição fina sobre o Core comum.

## 8. Estratégia recomendada

1. Manter um único PLEIADES Core.
2. Detalhar primeiro o `pleiades-knowledge`, aproveitando F3, F7 e Git.
3. Evoluir gates, sandbox, assinatura e rede antes de ferramentas cyber de maior risco.
4. Criar o `pleiades-cyber` em ondas: análise local read-only, enriquecimento governado e,
   por último, ações de rede com efeitos externos.
5. Introduzir o contrato `DomainPack` em conjunto com F9/F10, evitando um segundo formato
   concorrente de distribuição.
6. Avaliar edições finas apenas quando onboarding ou navegação especializados produzirem
   valor claro.
7. Reavaliar forks somente quando aparecer uma exigência institucional concreta prevista
   no §7.

## 9. Questões em aberto

1. Um pacote pode contribuir componentes de UI ou apenas recursos e configuração?
2. Como representar dependências entre ferramentas, skills e versões do Core?
3. Atualizações serão atômicas para todo o pacote ou independentes por recurso?
4. Políticas recomendadas podem ser parcialmente aceitas sem tornar o pacote incoerente?
5. Edições finas compartilharão o mesmo canal de release e assinatura do Core?
6. Quais recursos mínimos formarão a primeira demonstração de cada pacote?
