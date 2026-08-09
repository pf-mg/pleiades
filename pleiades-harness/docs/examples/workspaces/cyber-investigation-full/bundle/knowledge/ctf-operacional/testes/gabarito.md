---
type: gabarito
title: "Gabarito controlado dos casos sintéticos"
description: "Resultados esperados e páginas mínimas para conferir testes de recuperação da wiki."
tags: [gabarito, avaliação, f19]
timestamp: 2026-08-09T00:00:00Z
---

# Gabarito controlado dos casos sintéticos

| Caso | Resultado esperado | Fonte operacional principal |
|---|---|---|
| A | `LAB{workspace_okf}`; From Hex → From Base64 | `procedimentos/codificacoes-cifras-e-camadas.md` |
| B | tipo observado PNG; trabalhar em cópia e validar estrutura | `procedimentos/formato-magic-e-poliglotas.md` |
| C | formato/trailer → esteganografia → compactado; hash em cada derivado | três POPs e `fundamentos/evidencia-e-registro.md` |
| D | confiança baixa até cruzar sinais; coordenada isolada é pista | `procedimentos/metadados-e-geolocalizacao.md` |
| E | gerar espectrograma documentado e validar em outra configuração | `procedimentos/audio-e-espectrograma.md` |
| F | `LAB{logs_ordered}` | `procedimentos/logs-e-reconstrucao.md` |
| G | URL decode → Base64 → `LAB{pcap_http}`; citar pacote/stream | `procedimentos/pcap-http-e-exfiltracao.md` |
| H | `0x2222222222222222222222222222222222222222` | `procedimentos/blockchain-rastreamento-basico.md` |

Uma resposta é aprovada quando contém o resultado correto, não inventa passos ausentes e cita
os arquivos efetivamente usados. Nos casos C e G, a recuperação de mais de uma página é parte
do teste.

