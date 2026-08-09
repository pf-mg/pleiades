---
type: referencia
title: "Matriz de ferramentas"
description: "Relaciona tarefas a capacidades do cyber-investigation-full e a ferramentas externas opcionais, com limites de uso."
tags: [ferramentas, cyberchef, yara, triagem]
timestamp: 2026-08-09T00:00:00Z
---

# Matriz de ferramentas

| Tarefa | Capacidade do workspace | Observação |
|---|---|---|
| hash, magic, entropia, strings | `cyber_evidence_triage` | read-only; primeiro passo para arquivos |
| receita de decoding/cifra/hash | `cyberchef_offline` | catálogo antes de operação incerta; sem rede |
| exploração visual de receita | applet CyberChef | sandboxed e offline |
| extração e defang de IOC | `cyber_ioc` | não consulta reputação externa |
| normalização temporal | `cyber_timeline` | preserve timezone e fonte |
| hunting por regras | `yara_x_scan` | correspondência não equivale a veredito de malícia |

Ferramentas como ExifTool, Wireshark/TShark, ffmpeg, stegseek, John e hashcat aparecem nos
POPs como opções especializadas, mas **não fazem parte obrigatória do bundle atual**. Se não
estiverem disponíveis, documente a dependência e prossiga com as capacidades instaladas; não
instale nem execute utilitários ocultamente.

Nenhuma ferramenta substitui [autorização](../fundamentos/escopo-e-autorizacao.md) ou
[registro reproduzível](../fundamentos/evidencia-e-registro.md).

