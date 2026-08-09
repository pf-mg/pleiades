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

## Instalação

1. Crie ou ative um Workspace dedicado, por exemplo **Cyber Investigation**.
2. Abra **Skills & Ferramentas → Pacotes → Importar pacote**.
3. Escolha a pasta [`bundle`](bundle).
4. Confira no preview versões, licenças, plataforma, tamanho e downloads.
5. Clique em **Importar**. Esse clique autoriza os downloads exibidos.
6. Crie um projeto usando uma cópia de [`project-template`](project-template).

CyberChef e YARA-X não precisam estar instalados no sistema. O Harness usa seu próprio
runtime Node para as ferramentas JS e os artefatos verificados do Pack v2 para os demais.
Na primeira importação a máquina precisa de internet para baixar aproximadamente 82–84 MB,
conforme a plataforma. Depois disso o cache verificado é reutilizado, inclusive por outros
Workspaces; a ativação continua isolada por Workspace. Não são usados Homebrew, apt, pip,
npm global nem alterações no `PATH` do usuário.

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

O backend preferencial é a API Node oficial, quando o Pack ativa um runtime verificado em
`CYBERCHEF_NODE_ENTRY`. A distribuição npm 11.3.0 não é autocontida: sua árvore de produção
tem centenas de pacotes e requer ajustes de compatibilidade. Por isso o PLEIADES não executa
`npm install` ocultamente na máquina do usuário. O construtor e o verificador do artefato
único estão em [`../../../../scripts/cyberchef-runtime`](../../../../scripts/cyberchef-runtime);
até esse candidato verificado ser publicado numa release imutável e incorporado ao
`pack.json`, o fallback permanece o backend portátil padrão. A interface visual continua
sendo a distribuição oficial completa.
