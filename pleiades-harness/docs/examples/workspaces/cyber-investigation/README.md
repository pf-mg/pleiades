# Cyber Investigation — exemplo de Workspace

Protótipo inicial do Workspace descrito em
[`../../../cyber-workspace.md`](../../../cyber-workspace.md). Ele exercita apenas as
superfícies públicas já existentes no PLEIADES Harness; nenhum arquivo do Core precisa ser
alterado para usá-lo.

## O que esta versão entrega

- um assistente **Cyber Investigator**;
- a skill `triage-file`, para triagem local e reprodutível de um arquivo;
- a skill `investigate-ioc`, para normalização e triagem local de indicadores;
- a ferramenta `cyber_file_triage`, que calcula hashes, identifica formatos comuns, mede
  entropia e extrai uma amostra limitada de strings ASCII;
- a ferramenta `cyber_ioc`, que extrai, normaliza, defanga e refanga IOCs sem usar rede;
- um template de pasta para projetos/casos.

Esta onda é deliberadamente **local, read-only e sem dependências de terceiros**. Shodan,
VirusTotal, TShark, Zeek, YARA-X, capa, FLOSS, Volatility e outras integrações previstas na
especificação entram em ondas posteriores como pacotes opcionais.

## Instalação no Harness

1. Crie ou ative o Workspace **Cyber Investigation**.
2. Em **Skills & Ferramentas → Pacotes**, importe a pasta [`bundle`](bundle).
3. Confira no gate que as duas ferramentas não usam rede e que apenas
   `cyber_file_triage` solicita leitura do workspace.
4. Crie um projeto apontando para uma cópia de [`project-template`](project-template).
5. Inicie uma conversa com o assistente **Cyber Investigator** e habilite as ferramentas
   importadas, caso não tenham sido herdadas automaticamente da persona.

O bundle F9 vincula os recursos ao Workspace que estiver ativo no momento da importação. O
arquivo [`workspace.example.json`](workspace.example.json) é somente a receita legível da
composição: o Harness ainda não possui importação/exportação de Workspace como unidade.

## Experimentos sugeridos

- Copie um arquivo para `project-template/evidence/` e peça: “Faça a triagem inicial de
  `evidence/nome-do-arquivo`”.
- Cole uma mensagem com IPs, domínios, URLs, e-mails e hashes e peça: “Extraia, normalize e
  defangue os IOCs”.
- Confirme que nenhuma ferramenta altera o arquivo original.
- Troque para outro Workspace e confirme que assistente, skills e ferramentas não aparecem.

## Limites conhecidos

- Não há enriquecimento externo nem operações ativas de rede.
- A identificação de arquivo é baseada em assinaturas curtas; não substitui `file`, TrID ou
  parsers especializados.
- A extração de strings cobre ASCII imprimível; UTF-16 e encodings específicos ficam para
  uma integração posterior.
- `Evidence`, `Finding` e `ToolRun` ainda são representados por arquivos no projeto, não por
  entidades nativas do Core.
- O template de projeto é copiado manualmente porque o Harness ainda não importa templates
  de Workspace/Project.

## Testes

Na raiz de `pleiades-harness`:

```bash
node --test docs/examples/workspaces/cyber-investigation/bundle/tools/*/run.test.mjs
```
