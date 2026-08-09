---
type: guia
title: "Decisão por sintoma"
description: "Mapeia sinais observáveis ao primeiro POP e ao teste inicial de menor custo."
tags: [decisão, sintoma, triagem]
timestamp: 2026-08-09T00:00:00Z
---

# Decisão por sintoma

| Sintoma | Primeiro POP | Primeiro teste |
|---|---|---|
| texto em `0-9a-f` com comprimento par | [Codificações e camadas](../procedimentos/codificacoes-cifras-e-camadas.md) | From Hex em uma cópia |
| texto com alfabeto Base64 | [Codificações e camadas](../procedimentos/codificacoes-cifras-e-camadas.md) | From Base64 e inspeção estrutural |
| extensão discorda do cabeçalho | [Formato e magic](../procedimentos/formato-magic-e-poliglotas.md) | comparar dois identificadores |
| imagem com pista de senha | [Esteganografia](../procedimentos/esteganografia-em-imagens.md) | metadados, trailer e mecanismo compatível |
| arquivo compactado protegido | [Compactados e senhas](../procedimentos/arquivos-compactados-e-senhas.md) | listar método e testar pistas contextuais |
| áudio associado a “ver”, “imagem” ou “silêncio” | [Áudio](../procedimentos/audio-e-espectrograma.md) | espectrograma documentado |
| coordenada em foto ou vídeo | [Metadados e geolocalização](../procedimentos/metadados-e-geolocalizacao.md) | cruzar altitude, fuso e visual |
| fragmentos codificados em log | [Logs e reconstrução](../procedimentos/logs-e-reconstrucao.md) | ordenar por sessão/tempo e testar limites |
| formulário ou query em PCAP | [PCAP e HTTP](../procedimentos/pcap-http-e-exfiltracao.md) | seguir stream e URL-decode em cópia |
| caminho web desconhecido em CTF | [Web e OSINT](../procedimentos/web-e-osint-autorizado.md) | baseline e lista pequena autorizada |
| transferência de token | [Blockchain](../procedimentos/blockchain-rastreamento-basico.md) | distinguir contrato dos campos `from`/`to` |

Antes de qualquer caminho, confirme [escopo](../fundamentos/escopo-e-autorizacao.md) e faça
[triagem inicial](../procedimentos/triagem-inicial.md).

