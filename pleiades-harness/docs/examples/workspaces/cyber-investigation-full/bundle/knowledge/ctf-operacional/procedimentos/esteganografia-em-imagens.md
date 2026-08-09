---
type: pop
title: "POP 08 — Esteganografia em imagens"
description: "Investiga metadados, dados anexados, canais, planos de bits e contêineres steghide antes de ataques controlados a senha."
tags: [esteganografia, imagem, steghide, lsb, stegseek]
timestamp: 2026-08-09T00:00:00Z
---

# POP 08 — Esteganografia em imagens

## Ordem recomendada

1. Verifique formato real, integridade e metadados.
2. Inspecione strings, trailers e arquivos anexados.
3. Examine canais, alpha, contraste, paleta e planos de bits.
4. Teste mecanismos compatíveis com o formato: por exemplo, steghide em JPEG/BMP ou LSB em PNG/BMP.
5. Use pistas do enunciado e metadados como candidatas a senha.
6. Ataque de dicionário só em artefato CTF autorizado, com lista e parâmetros registrados.
7. Trate o extraído como novo artefato: hash, identificação de tipo e nova triagem.

## Evitar

- Executar payload extraído.
- Concluir que não há esteganografia porque uma única ferramenta falhou.
- Usar wordlists enormes antes de testar pistas específicas.
- Confundir artefatos de compressão JPEG com mensagem intencional.

Se o extraído for arquivo compactado, siga [arquivos compactados e senhas](arquivos-compactados-e-senhas.md).

