# Cyber Investigation Full

Workspace operacional de investigação cibernética para o PLEIADES Harness. Diferente do
protótipo `cyber-investigation`, este bundle usa **Pack v2**: dependências de terceiros são
mostradas no preview, baixadas somente após confirmação, verificadas por SHA-256, mantidas
em cache e ativadas apenas no Workspace corrente.

## O que entra

- assistente **Cyber Investigator Full**;
- CyberChef 11.3.0 offline, aberto como applet sandboxed e sem rede;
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
- “Abra o CyberChef offline para eu explorar este payload.”
- “Extraia e defangue os IOCs deste texto: …”
- “Normalize a timeline de `evidence/eventos.jsonl`.”

## Segurança e limites

- evidências são lidas, nunca executadas;
- CyberChef roda numa origem local sandboxed; HTTP/HTTPS/WS/file são bloqueados pelo host;
- hashes dos downloads estão fixados em [`bundle/pack.json`](bundle/pack.json);
- as regras YARA incluídas são um ponto de partida, não uma declaração de malícia;
- PCAP profundo (TShark/Zeek), capa/FLOSS e memória (Volatility) serão packs opcionais
  subsequentes: são maiores e têm matrizes de plataforma/licença próprias.
