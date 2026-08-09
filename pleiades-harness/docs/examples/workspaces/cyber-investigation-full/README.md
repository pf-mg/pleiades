# Cyber Investigation Full

Workspace operacional de investigação cibernética para o PLEIADES Harness. Diferente do
protótipo `cyber-investigation`, este bundle usa **Pack v2**: dependências de terceiros são
mostradas no preview, baixadas somente após confirmação, verificadas por SHA-256, mantidas
em cache e ativadas apenas no Workspace corrente.

## O que entra

- assistente **Cyber Investigator Full**;
- CyberChef 11.3.0 offline, aberto como applet sandboxed e sem rede;
- API headless `cyberchef_offline` para o Pi executar receitas JSON comuns sem rede;
- YARA-X 1.19.0 oficial para macOS arm64/x64, Linux glibc arm64/x64 e Windows x64;
- triagem read-only com hashes, magic, entropia e strings;
- extração/defang/refang de IOCs;
- construção determinística de timeline a partir de JSONL/CSV/texto;
- workflows de intake, triagem estática, hunting YARA, IOCs e relatório.
- wiki OKF **Operações Cyber — CTF**, com 15 POPs, guias, casos sintéticos e roteiro de
  validação da F19 Fase 2 no nível do Workspace.

## Instalação

1. Crie ou ative um Workspace dedicado, por exemplo **Cyber Investigation**.
2. Abra **Skills & Ferramentas → Pacotes → Importar pacote**.
3. Escolha a pasta [`bundle`](bundle).
4. Confira no preview versões, licenças, plataforma, tamanho e downloads.
5. Clique em **Importar**. Esse clique autoriza os downloads exibidos. A wiki do ambiente
   entra junto, registrada no Workspace ativo.
6. Crie um projeto usando uma cópia de [`project-template`](project-template).

CyberChef e YARA-X não precisam estar instalados no sistema. O Pack inclui tanto a interface
visual oficial quanto o runtime Node headless verificado. Na primeira importação a máquina
precisa de internet para baixar aproximadamente 158–161 MB, conforme a plataforma. Depois
disso o cache verificado é reutilizado, inclusive por outros Workspaces; a ativação continua
isolada por Workspace. Não são usados Homebrew, apt, pip, npm global nem alterações no `PATH`
do usuário.

Em outra máquina, portanto, bastam esta versão do PLEIADES Harness e o bundle. As exceções
atuais são plataformas sem artefato declarado (Windows arm64 e Linux musl), que aparecem
como **não suportadas** no preview e bloqueiam o import antes de baixar qualquer coisa.

## Uso rápido

- “Faça intake e triagem de `evidence/amostra.bin`.”
- “Varra `evidence/amostra.bin` com as regras YARA padrão.”
- Pelo launcher de Applets, abra o CyberChef offline para exploração visual.
- “Decodifique `aHR0cHM6Ly9leGFtcGxlLmNvbQ==` com uma receita CyberChef reproduzível.”
- “Extraia e defangue os IOCs deste texto: …”
- “Normalize a timeline de `evidence/eventos.jsonl`.”
- “Segundo a base do ambiente, o que faço quando magic bytes e extensão divergem?”
- “Resolva o Caso A da wiki e cite as páginas usadas.”

## Base operacional de Workspace

A pasta [`bundle/knowledge/ctf-operacional`](bundle/knowledge/ctf-operacional) é uma LLM
Wiki/OKF para conhecimento que vale para todos os casos do ambiente. Ela viaja **dentro do
bundle** (F19 Fase 3) e é registrada no Workspace ativo durante o import, junto das skills e
ferramentas que a consomem — normativos e procedimentos chegam pela mesma porta que as
capacidades, sem uma segunda instalação manual.

Como todo texto de terceiro que alcança o modelo, o sumário da wiki passa pela checagem de
prompt injection antes de ser registrado, igual ao manifesto de uma skill.

O conteúdo foi derivado dos **padrões de investigação** presentes nas anotações do INTERPOL
DSC7 — camadas de encoding e cifra, metadados, esteganografia, arquivos protegidos, áudio,
logs, PCAP, web/OSINT e blockchain. Respostas, senhas, carteiras e flags reais não foram
copiadas. O [roteiro de validação](bundle/knowledge/ctf-operacional/testes/roteiro-validacao-f19.md)
permite conferir compartilhamento entre projetos, isolamento entre Workspaces, catálogo,
links, citações e disciplina contra invenção.

Teste rápido: crie dois projetos no mesmo Workspace e pergunte nos dois “qual é o
procedimento quando a extensão de um arquivo diverge dos magic bytes?”, exigindo citação
das fontes. A resposta deve ser a mesma, e vir da wiki.

## Segurança e limites

- evidências são lidas, nunca executadas;
- CyberChef roda numa origem local sandboxed; HTTP/HTTPS/WS/file são bloqueados pelo host;
- a API headless v2 aceita entrada inline de até 1 MiB e no máximo 12 etapas. O fallback
  portátil oferece 37 operações de codificação, compressão, hashes, XOR, HMAC, extração
  de IOCs e strings; um runtime Node oficial verificado amplia esse catálogo para a
  allowlist investigativa;
- `HTTP request` e `DNS over HTTPS` são bloqueadas mesmo quando o runtime oficial está
  presente, preservando `network_used: false`;
- hashes dos downloads estão fixados em [`bundle/pack.json`](bundle/pack.json);
- as regras YARA incluídas são um ponto de partida, não uma declaração de malícia;
- PCAP profundo (TShark/Zeek), capa/FLOSS e memória (Volatility) serão packs opcionais
  subsequentes: são maiores e têm matrizes de plataforma/licença próprias.

## CyberChef pelo Pi

A face headless recebe receitas no mesmo JSON exportado pela interface. Por exemplo:

```json
{
  "input": "aHR0cHM6Ly9leGFtcGxlLmNvbQ==",
  "recipe": [
    { "op": "From Base64", "args": [] }
  ]
}
```

A entrada vai sempre em `input`, nunca em `args`. O formato preferido de `recipe` é um
array JSON real. Por tolerância a clientes/modelos, a API também aceita esse array
serializado como texto e reconhece aliases usuais como `Base64 From`. Ela devolve ao
agente a receita canônica (`From Base64`) e até 65.536 caracteres da saída; resultados
maiores são marcados como truncados, sem serem confundidos com artefatos de tabela ou gráfico.

A saída inclui o conteúdo transformado, a receita efetivamente aplicada, tamanhos,
codificações, versões e `network_used: false`. Para descobrir capacidades sem adivinhá-las,
o Pi pode chamar `{"action":"catalog","query":"AES","limit":20}`. O catálogo retorna
somente operações realmente disponíveis e permitidas no backend ativo.

O backend do bundle é a API Node oficial ativada em `CYBERCHEF_NODE_ENTRY`. A distribuição
npm 11.3.0 não é autocontida: sua árvore de produção tem centenas de pacotes e requer ajustes
de compatibilidade. Por isso o PLEIADES não executa `npm install` ocultamente na máquina do
usuário. O construtor e o verificador estão em
[`../../../../scripts/cyberchef-runtime`](../../../../scripts/cyberchef-runtime), e o artefato
único publicado está fixado por URL, tamanho e SHA-256 no [`bundle/pack.json`](bundle/pack.json).
O fallback continua disponível somente para uso standalone da ferramenta fora do Pack. A
interface visual permanece a distribuição oficial completa.
