---
type: pop
title: "POP 12 — PCAP, HTTP e exfiltração"
description: "Localiza conexões e conteúdo suspeito em captura de rede por filtros, streams e decodificação controlada."
tags: [pcap, wireshark, tshark, http, exfiltração]
timestamp: 2026-08-09T00:00:00Z
---

# POP 12 — PCAP, HTTP e exfiltração

## Procedimento

1. Faça intake do PCAP e registre período, interfaces e contagem de pacotes.
2. Produza visão geral de protocolos, endpoints, conversas e resolução de nomes.
3. Aplique filtros progressivos: protocolo, host, método, status, tamanho e stream.
4. Reconstitua streams relevantes e preserve número de pacote/stream como referência.
5. Em HTTP claro, examine URI, query, headers, formulários e corpos; faça URL decoding apenas
   numa cópia do campo.
6. Exporte objetos de forma controlada e trate cada um como novo artefato.
7. Para conteúdo codificado, siga [codificações e camadas](codificacoes-cifras-e-camadas.md).
8. Diferencie credencial exposta, comando, upload e resposta; proximidade temporal não prova causalidade.

## Segurança

Não reproduza requisições observadas contra os hosts. Não use credenciais encontradas. Faça
análise passiva da captura e masque segredos no relatório quando apropriado.

## Saída

Informe filtro, pacote/stream, endpoints, campo observado, transformação e conclusão. Uma
conclusão de exfiltração requer origem, destino, conteúdo ou padrão e relação temporal coerente.

